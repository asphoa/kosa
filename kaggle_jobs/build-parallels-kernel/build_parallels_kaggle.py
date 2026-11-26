#!/usr/bin/env python3
"""Kaggle-adapted port of kosa-site's scripts/build_parallels.py (item 2,
000_Claude/80_reports/260807c/d, recalibrated 260808a). Same algorithm,
same output schema - only the device selection and the input/output paths
differ from the local MPS version, to minimise new-bug risk when moving
platforms (000_Claude/80_reports/260808a's sibling entry, ported 260811
after the local MPS run's ETA turned out to be ~10h, not the ~3.7h a
literal reading of "k=50 only costs storage" implied).

Ported to Kaggle (CUDA T4) because: the local run's per-batch top-k
re-sort cost scales with k, and k was raised 20->50 for the same
recalibration - that additional compute time, not just storage, is what
made the local ETA balloon. A T4 has no INT_MAX-style tensor-size quirk
(that limit is MPS/Metal-specific, see the local script's docstring), so
this port keeps the exact same chunking algorithm rather than removing it
- it is correctness-neutral on CUDA and reusing known-working logic beats
rewriting under time pressure.

Kaggle dataset mount path is NOT the textbook /kaggle/input/<name>/ (see
reference_kaggle_free_gpu memory, verified 2026-06-16) - locate the vectors
file by glob rather than a hardcoded path.
"""
import argparse
import glob
import os
import sqlite3
import time

import numpy as np
import torch

VECS_FILENAME = "dcs_vecs_all_v3.npy"
OUT_DB = "/kaggle/working/parallels.sqlite"

TOP_K = 50
BATCH_SIZE = 1000


def find_vecs_path():
    candidates = glob.glob(f"/kaggle/input/**/{VECS_FILENAME}", recursive=True)
    if not candidates:
        raise FileNotFoundError(
            f"{VECS_FILENAME} not found under /kaggle/input - datasets mounted: "
            f"{os.listdir('/kaggle/input') if os.path.isdir('/kaggle/input') else 'NO /kaggle/input DIR'}"
        )
    return candidates[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="only process the first N query rows (smoke test)")
    args = ap.parse_args()

    if torch.cuda.is_available():
        device = "cuda"
    elif torch.backends.mps.is_available():
        device = "mps"
    else:
        device = "cpu"
    print(f"device: {device}", flush=True)
    if device == "cuda":
        print(f"  GPU: {torch.cuda.get_device_name(0)}, "
              f"{torch.cuda.get_device_properties(0).total_memory / 1e9:.1f}GB", flush=True)

    vecs_path = find_vecs_path()
    print(f"vectors file: {vecs_path}", flush=True)

    t0 = time.time()
    print("loading vectors ...", flush=True)
    vecs_np = np.load(vecs_path)  # (754726, 3584) float16, already L2-normalised at embed time
    n = vecs_np.shape[0]
    print(f"  {n:,} x {vecs_np.shape[1]} in {time.time()-t0:.0f}s", flush=True)

    # Same chunking as the local MPS script: originally required there to
    # dodge MPSGraph's INT_MAX element-count limit, kept here unchanged since
    # it's correctness-neutral on CUDA and this is a straight port, not a
    # rewrite - see module docstring.
    CORPUS_CHUNK = 150_000
    corpus_chunks = [torch.from_numpy(vecs_np[i:i + CORPUS_CHUNK]).to(device)
                      for i in range(0, n, CORPUS_CHUNK)]
    chunk_offsets = list(range(0, n, CORPUS_CHUNK))
    n_queries = args.limit or n

    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)
    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    conn = sqlite3.connect(OUT_DB)
    conn.execute("CREATE TABLE neighbors (sentence_id INTEGER, neighbor_id INTEGER, score REAL, rank INTEGER)")

    buf = []
    t1 = time.time()
    for start in range(0, n_queries, BATCH_SIZE):
        end = min(start + BATCH_SIZE, n_queries)
        q = torch.from_numpy(vecs_np[start:end]).to(device)   # (b, 3584), tiny - safe to move fresh each batch
        best_scores = None   # (b, running_topk) accumulated across corpus chunks
        best_idx = None
        for chunk, offset in zip(corpus_chunks, chunk_offsets):
            sims = (q @ chunk.T).float()            # (b, chunk_len)
            k = min(TOP_K + 1, sims.shape[1])
            cv, ci = torch.topk(sims, k, dim=1)
            ci = ci + offset
            if best_scores is None:
                best_scores, best_idx = cv, ci
            else:
                best_scores = torch.cat([best_scores, cv], dim=1)
                best_idx = torch.cat([best_idx, ci], dim=1)
                k2 = min(TOP_K + 1, best_scores.shape[1])
                best_scores, sel = torch.topk(best_scores, k2, dim=1)
                best_idx = torch.gather(best_idx, 1, sel)
        topv = best_scores.cpu().numpy()
        topi = best_idx.cpu().numpy()
        for local_i in range(end - start):
            sid = start + local_i
            rank = 0
            for score, nid in zip(topv[local_i], topi[local_i]):
                nid = int(nid)
                if nid == sid:
                    continue
                buf.append((sid, nid, float(score), rank))
                rank += 1
                if rank >= TOP_K:
                    break  # self-match (if present) consumed one extra slot from the k+1 fetch
        if len(buf) > 500_000:
            conn.executemany("INSERT INTO neighbors VALUES (?,?,?,?)", buf)
            conn.commit()
            buf.clear()
        if start % 50_000 < BATCH_SIZE:
            elapsed = time.time() - t1
            rate = (start + BATCH_SIZE) / elapsed if elapsed > 0 else 0
            eta = (n_queries - start) / rate if rate > 0 else float("nan")
            print(f"  {start:,}/{n_queries:,} queries, {elapsed:.0f}s elapsed, "
                  f"~{rate:.0f} rows/s, ETA {eta:.0f}s", flush=True)

    if buf:
        conn.executemany("INSERT INTO neighbors VALUES (?,?,?,?)", buf)
        conn.commit()

    print("building index ...", flush=True)
    conn.execute("CREATE INDEX idx_neighbors_sentence ON neighbors(sentence_id)")
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM neighbors").fetchone()[0]
    conn.close()
    print(f"\nDone in {time.time()-t0:.0f}s. {total:,} neighbour edges written (top-{TOP_K} per sentence, "
          f"unfiltered - cosine cutoff applied at serve time in app/views_parallels.py). "
          f"Query rows processed: {n_queries:,}.")


if __name__ == "__main__":
    main()
