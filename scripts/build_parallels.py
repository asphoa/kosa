#!/usr/bin/env python3
"""Item 2 (000_Claude/80_reports/260807c/d): precomputed parallel-passages
panel - offline batch job. For every DCS sentence, find its top-K nearest
neighbours by embedding cosine similarity (intertextuality/quotation-tracing
for scholars), write to data/parallels.sqlite. Served via a thin, cheap
per-request endpoint (app/views_parallels.py) rather than a live per-request
ANN query - this is exactly the "precompute wins" design the panel/Fable
settled on (000_Claude/80_reports/260807d, item 2's design tension writeup).

Simplifications vs. Fable's original spec, noted honestly (not silently):
- Formulaic-verse penalty and near-duplicate grouping are NOT done here at
  build time. Fable's plan called for a token-trigram document-frequency
  penalty and cosine+edit-distance union-find grouping computed over all ~15M
  candidate pairs (754726 sentences x top-20) - expensive, and this session's
  time budget went to correctness of the core retrieval instead. Both checks
  are deferred to SERVE time in app/views_parallels.py, where they only need
  to run over the ~20 rows actually being returned for one query, not all 15M
  candidate pairs - reusing app.readability's lemma_freq bands for the
  formulaic check (shared high-frequency lemmas = likely filler, not a real
  parallel) and app.quote_norm's search-key collapse for near-duplicate
  detection, rather than building two new n-gram/edit-distance pipelines from
  scratch. This is architecturally sound (cheap at serve time, exact same end
  result for what users see) but means this script's raw output table is NOT
  yet filtered - do not read data/parallels.sqlite directly and assume it is
  ready to display; always go through the serving endpoint.

Compute: chunked cosine similarity via PyTorch on MPS (Apple GPU) - this
needs a numpy+torch-capable Python outside kosa-site's own venv (which stays
ML-dependency-free, same reasoning as build_lemma_index.py) AND a sandbox
bypass (Metal device access is blocked inside the sandbox, see project
CLAUDE.md item 3). Brute-force over all 754,726 x 754,726 pairs is the
correct approach here (not an approximation) since it's a one-time build
against vectors already fully loaded in memory - no need for the production
LanceDB IVF_PQ index's approximate search, which exists for online p99
query latency, a constraint that doesn't apply to an overnight batch job.

Usage (from a torch-capable venv, sandbox-bypassed):
  /Users/asphodelus/Claude/.venv-wenet/bin/python scripts/build_parallels.py [--limit N]
"""
import argparse
import os
import sqlite3
import time

import numpy as np
import torch

VECS_PATH = "/Volumes/Zeit/Claude/dcs_embeddings/dcs_vecs_all_v3.npy"
OUT_DB = os.path.join(os.path.dirname(__file__), "..", "data", "parallels.sqlite")

TOP_K = 50   # raised from 20 (260808 recalibration) - the known-genuine test
             # pair ranked 41st/26th under the old k=20 lists, so a serve-time
             # threshold could never recover it; k=50 gives headroom. Storage
             # cost only (bounded 50 rows/sentence), not compute cost.
BATCH_SIZE = 1000

# 260808: this script NO LONGER filters by threshold at write time. The first
# run shipped with COSINE_THRESHOLD=0.82 baked in here, discarding anything
# below it during the ~3.7h MPS computation - which meant the discovery that
# 0.82 was wrong (only 25.5% sentence coverage; a known genuine cross-work
# parallel, Skandapurana echoing the Bhagavadgita's opening line, scored only
# 0.569 raw cosine) required re-running the ENTIRE job just to try a different
# number. That 0.82 was also never empirically validated before the first
# full run - it was carried over from the design doc as a plausible-sounding
# figure, not measured (see 000_Claude/80_reports/260807e's honest writeup).
#
# Fix: write ALL top-K raw scores now, unfiltered. The cosine cutoff moves to
# app/views_parallels.py (COSINE_THRESHOLD there), where changing it costs a
# code edit, not a multi-hour recompute. See
# 000_Claude/80_reports/260808a-mitra-e-similarity-calibration.md for the
# measured score geometry this threshold is now based on (random pairs mean
# 0.319/p99 0.486/p99.9 0.567; thematic neighbours 0.60-0.63) and for why a
# single fixed number here would just repeat 0.82's mistake if the corpus or
# model ever changes.


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="only process the first N query rows (smoke test)")
    args = ap.parse_args()

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    print(f"device: {device}", flush=True)

    t0 = time.time()
    print("loading vectors ...", flush=True)
    vecs_np = np.load(VECS_PATH)  # (754726, 3584) float16, already L2-normalised at embed time
    n = vecs_np.shape[0]
    print(f"  {n:,} x {vecs_np.shape[1]} in {time.time()-t0:.0f}s", flush=True)

    # MPSGraph refuses any single tensor with > INT_MAX (2^31-1) elements.
    # The full corpus transposed (3584 x 754726 ~= 2.7B elements) alone blows
    # that limit, independent of query batch size - discovered by direct
    # testing (RuntimeError: "tensor dims larger than INT_MAX"), not assumed.
    # Fix: chunk the CORPUS (key) side too, not just the query side, and
    # accumulate a running top-(K+1) across corpus chunks per query batch.
    CORPUS_CHUNK = 150_000  # 150_000 x 3584 ~= 537M elements, safely under the limit
    corpus_chunks = [torch.from_numpy(vecs_np[i:i + CORPUS_CHUNK]).to(device)
                      for i in range(0, n, CORPUS_CHUNK)]
    chunk_offsets = list(range(0, n, CORPUS_CHUNK))
    n_queries = args.limit or n

    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)
    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    conn = sqlite3.connect(OUT_DB)
    conn.execute("CREATE TABLE neighbors (sentence_id INTEGER, neighbor_id INTEGER, score REAL, rank INTEGER)")

    # ⚠ Do NOT pre-load the query set onto the MPS device as one resident
    # tensor when n_queries is large: even though each batch is later sliced
    # small, MPSGraph's INT_MAX check apparently keys off the PARENT tensor's
    # total element count for a strided view, not the view's own size - a
    # 754726x3584 resident q_all triggered the exact same "tensor dims larger
    # than INT_MAX" error on the very first batch, despite each individual
    # batch being tiny (discovered running the actual full job, not assumed).
    # Fix: keep the query source on CPU (numpy) and move only each small
    # batch to device right before use.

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
