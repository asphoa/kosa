#!/usr/bin/env python3
"""P0-a shared plumbing: build data/lemma_index.sqlite from DCS raw CoNLL-U.

Produces token-level (lemma, POS, morphology, character span) occurrences per
sentence, keyed by the SAME row_id space as the already-built DCS LanceDB
vector tables (~/dcs_search/lancedb on ovh-rise1, sentences.count_rows() ==
754726). Serves kosa-site RAG-expansion items 1 (word-click popup corpus tab),
3 (FSRS context sentences), 4 (graded-reader bridge) — see
000_Claude/80_reports/260807c and 260807d for the design this implements.

Why row_id alignment is load-bearing, and how this script protects it:
the live search service (app/views_search.py -> ~/dcs_search/search_service.py)
already has 754726 sentence embeddings committed to LanceDB, addressed purely
by integer row_id (= line index in dcs_corpus.jsonl at build time). This script
must NOT re-derive row_id from its own directory glob order (glob() order is
not guaranteed stable, and even if it happened to be stable historically,
trusting that would be exactly the kind of "worked by luck" bug the panel
warned about for sandhi/tokenisation mismatches). Instead it builds a
sent_id -> row_id lookup directly from the frozen dcs_corpus.jsonl (which IS
the file the vectors were built from) and re-parses the raw .conllu files
purely to recover the token-level fields that extraction script dropped
(UPOS, FEATS, Unsandhied) - re-globbing them in any order is safe because every
sentence found is placed by its sent_id, never by processing order.

CoNLL-U column layout confirmed by direct inspection of a sample file
(2026-08-07): ID FORM LEMMA UPOS XPOS(_) FEATS HEAD(_) DEPREL(_) DEPS(_) MISC,
with MISC containing LemmaId=|OccId=|Unsandhied=[|Punctuation=|IsMantra=].
Multi-word range lines ("1-2\tFUSEDFORM\t_\t_\t_\t_\t_\t_\t_\t_") mark sandhi
fusion across multiple underlying LemmaId tokens; all sub-tokens under a range
share that range's surface span (the fusion is real - a form like
"gacchaty eva" genuinely has no narrower reconstructible boundary for
"gacchati" alone). `# text =` is confirmed (by direct comparison on multiple
sentences) to equal the space-joined FORMs (range-fused where present, else
per-token), which is what makes left-to-right span reconstruction reliable.

Usage: python3 scripts/build_lemma_index.py [--limit N] [--verify-sample N]
⚠ Run with a numpy-capable Python (e.g. system python3), NOT kosa-site's own
.venv - that venv deliberately stays numpy-free (this is a build-time-only
script, its output is a plain SQLite file with no runtime dependency on numpy).
Runtime: full 754726-sentence corpus, ~50s on M5 (I/O bound over 15,900 small
.conllu files under CONLLU_ROOT).
"""
import argparse
import glob
import json
import os
import pickle
import random
import re
import sqlite3
import sys
import time

import numpy as np

CONLLU_ROOT = "/Volumes/Zeit/Claude/corpora/sanskrit/dcs-oliverhellwig/dcs/data/conllu/files"
FROZEN_JSONL = "/Volumes/Zeit/Claude/dcs_embeddings/dcs_corpus.jsonl"
BM25_PKL = "/Volumes/Zeit/Claude/dcs_embeddings/lemma_bm25.pkl"
OUT_DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")

# Frequency bands for the readability gate (P0-b): decile of lemma document
# frequency, band 0 = rarest 10%, band 9 = commonest 10%. Computed once here
# so P0-b never has to touch lemma_bm25.pkl itself.
N_BANDS = 10


def load_row_id_map(path):
    """sent_id (str, as it appears in CoNLL-U '# sent_id =') -> list of row_id
    (int, = line index in dcs_corpus.jsonl = row_id in the live LanceDB
    tables). A list, not a single int: 449/754726 sent_id values are NOT
    unique in the frozen jsonl (confirmed by direct scan, 2026-08-07) - the
    same sent_id appears at multiple row_ids (looks like repeated ritual/
    mantra content re-embedded per occurrence context, not a bug in this
    script). Every row_id sharing a sent_id gets the same extracted token
    data below - we cannot distinguish which physical repetition is which
    from the conllu alone, and duplicating is safer than silently dropping
    the extra row_ids' lemma coverage.
    Also returns work/chapter/text per row_id, reused for sentence_stats so we
    don't have to re-derive it from the raw conllu (the jsonl's `text` field
    is already the ground truth the vectors were embedded from)."""
    sent_id_to_rows = {}
    row_meta = {}  # row_id -> (text, work, chapter)
    with open(path, encoding="utf-8") as f:
        for row_id, line in enumerate(f):
            obj = json.loads(line)
            sid = obj["sent_id"]
            sent_id_to_rows.setdefault(sid, []).append(row_id)
            row_meta[row_id] = (obj["text"], obj.get("work"), obj.get("chapter"))
    return sent_id_to_rows, row_meta


def load_lemma_df_bands(path, n_bands=N_BANDS):
    """lemma -> frequency band (0=rarest .. n_bands-1=commonest), derived from
    lemma_bm25.pkl's document frequency (len(postings)) per lemma."""
    with open(path, "rb") as f:
        bm = pickle.load(f)
    dfs = [(lemma, len(postings)) for lemma, postings in bm["inverted"].items()]
    dfs.sort(key=lambda x: x[1])  # rarest first
    n = len(dfs)
    band = {}
    for i, (lemma, _df) in enumerate(dfs):
        band[lemma] = min(n_bands - 1, (i * n_bands) // n)
    return band


_MISC_KV = re.compile(r"(\w+)=([^|]*)")


def parse_misc(misc):
    return dict(_MISC_KV.findall(misc)) if misc and misc != "_" else {}


def parse_sentences(fp):
    """Yield (sent_id, text, tokens) per sentence in one .conllu file.
    tokens: ordered list of dicts {lemma, upos, feats, unsandhied, span_form,
    is_range_start} - one entry per REAL token (range lines themselves are not
    yielded as tokens; their surface form is attached to each sub-token they
    cover via span_form, so span reconstruction walks span_form left to right
    with contiguous runs of identical span_form collapsed into one span)."""
    sent_id = surface = None
    pending_form = None   # fused surface form of the currently-open range, or None
    pending_left = 0      # how many more sub-tokens still belong to that range
    tokens = []
    with open(fp, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("# text ="):
                surface = line.split("=", 1)[1].strip()
            elif line.startswith("# sent_id ="):
                sent_id = line.split("=", 1)[1].strip()
            elif line.strip() == "":
                if sent_id and surface:
                    yield sent_id, surface, tokens
                sent_id = surface = None
                tokens = []
                pending_form, pending_left = None, 0
            elif "\t" in line:
                c = line.rstrip("\n").split("\t")
                if len(c) < 10:
                    continue
                tid = c[0]
                if "-" in tid:
                    start, end = tid.split("-")
                    pending_form = c[1]
                    pending_left = int(end) - int(start) + 1
                    continue
                # this sub-token belongs to the currently-open range, if any
                span_form = pending_form if pending_left > 0 else c[1]
                if pending_left > 0:
                    pending_left -= 1
                    if pending_left == 0:
                        pending_form = None
                lemma = c[2]
                if not lemma or lemma == "_":
                    continue
                misc = parse_misc(c[9])
                tokens.append({
                    "lemma": lemma, "upos": c[3], "feats": c[5],
                    "unsandhied": misc.get("Unsandhied", ""),
                    "span_form": span_form,
                })
        if sent_id and surface:
            yield sent_id, surface, tokens


def reconstruct_spans(text, tokens):
    """Walk `text` left to right assigning (char_start, char_end) to each
    token by its span_form (consecutive tokens sharing the same span_form,
    from a fused range, get the SAME span - the underlying surface really is
    that one fused unit, not independently addressable). Returns list aligned
    1:1 with `tokens`; entries are None where alignment failed (honest gap,
    not a guessed offset) - downstream code must tolerate None spans."""
    spans = [None] * len(tokens)
    cursor = 0
    i = 0
    while i < len(tokens):
        form = tokens[i]["span_form"]
        # collapse a run of sub-tokens sharing the same fused span_form
        j = i
        while j + 1 < len(tokens) and tokens[j + 1]["span_form"] == form and form is not None:
            j += 1
        idx = text.find(form, cursor)
        if idx == -1:
            # try a looser search from the start (avagraha/apostrophe edge cases)
            idx = text.find(form)
        if idx != -1:
            end = idx + len(form)
            for k in range(i, j + 1):
                spans[k] = (idx, end)
            cursor = end
        i = j + 1
    return spans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="only process first N conllu files (smoke test)")
    ap.add_argument("--verify-sample", type=int, default=200, help="spot-check N random sentences' reconstructed spans against dcs_corpus.jsonl text")
    args = ap.parse_args()

    t0 = time.time()
    print("Loading row_id map from frozen dcs_corpus.jsonl ...", flush=True)
    sent_id_to_rows, row_meta = load_row_id_map(FROZEN_JSONL)
    n_dup_sent_ids = sum(1 for v in sent_id_to_rows.values() if len(v) > 1)
    print(f"  {len(row_meta):,} sentences known ({n_dup_sent_ids:,} sent_ids map to >1 row_id)", flush=True)

    print("Loading lemma frequency bands from lemma_bm25.pkl ...", flush=True)
    freq_band = load_lemma_df_bands(BM25_PKL)
    print(f"  {len(freq_band):,} lemmas banded", flush=True)

    row2reader_path = os.path.join(os.path.dirname(FROZEN_JSONL), "row2reader.npy")
    row2reader = np.load(row2reader_path)
    print(f"  row2reader loaded, {len(row2reader):,} entries", flush=True)

    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)
    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    conn = sqlite3.connect(OUT_DB)
    conn.execute("""CREATE TABLE occurrences (
        lemma TEXT NOT NULL, pos TEXT NOT NULL, morph TEXT,
        sentence_id INTEGER NOT NULL, token_index INTEGER NOT NULL,
        char_start INTEGER, char_end INTEGER
    )""")
    conn.execute("""CREATE TABLE sentence_stats (
        sentence_id INTEGER PRIMARY KEY, token_count INTEGER NOT NULL,
        text TEXT NOT NULL, work TEXT, chapter TEXT, min_freq_band INTEGER,
        reader_i INTEGER
    )""")
    # Per-lemma frequency band, persisted so app/readability.py can do a cheap
    # per-token lookup at request time without needing lemma_bm25.pkl (which
    # only exists on the build machine, not shipped to the server).
    conn.execute("CREATE TABLE lemma_freq (lemma TEXT PRIMARY KEY, band INTEGER NOT NULL)")
    conn.executemany("INSERT INTO lemma_freq VALUES (?,?)", freq_band.items())
    conn.commit()

    files = glob.glob(CONLLU_ROOT + "/**/*.conllu", recursive=True)
    if args.limit:
        files = files[:args.limit]
    print(f"{len(files):,} .conllu files to scan", flush=True)

    occ_buf = []
    stat_buf = []
    seen_rows = set()
    unmatched_sent_ids = 0
    mismatched_text = 0
    n_files = 0
    for fp in files:
        n_files += 1
        if n_files % 5000 == 0:
            print(f"  {n_files:,}/{len(files):,} files, {len(seen_rows):,} sentences matched, "
                  f"elapsed {time.time()-t0:.0f}s", flush=True)
        for sent_id, surface, tokens in parse_sentences(fp):
            row_ids = sent_id_to_rows.get(sent_id)
            if not row_ids:
                unmatched_sent_ids += 1
                continue
            new_rows = [r for r in row_ids if r not in seen_rows]
            if not new_rows:
                continue  # some sent_ids can appear in more than one file fragment; keep first pass's data
            bands = [freq_band.get(t["lemma"]) for t in tokens]
            bands = [b for b in bands if b is not None]
            min_band = min(bands) if bands else None
            for row_id in new_rows:
                seen_rows.add(row_id)
                frozen_text, work, chapter = row_meta[row_id]
                row_surface = surface
                if frozen_text != surface:
                    mismatched_text += 1
                    row_surface = frozen_text  # trust the frozen jsonl text (what the vectors were embedded on)
                spans = reconstruct_spans(row_surface, tokens)
                for ti, (tok, sp) in enumerate(zip(tokens, spans)):
                    occ_buf.append((tok["lemma"], tok["upos"], tok["feats"], row_id, ti,
                                     sp[0] if sp else None, sp[1] if sp else None))
                ri = int(row2reader[row_id]) if row_id < len(row2reader) else -1
                stat_buf.append((row_id, len(tokens), row_surface, work, chapter, min_band,
                                  ri if ri >= 0 else None))
        if len(occ_buf) > 200_000:
            conn.executemany("INSERT INTO occurrences VALUES (?,?,?,?,?,?,?)", occ_buf)
            conn.executemany("INSERT INTO sentence_stats VALUES (?,?,?,?,?,?,?)", stat_buf)
            conn.commit()
            occ_buf.clear()
            stat_buf.clear()

    if occ_buf:
        conn.executemany("INSERT INTO occurrences VALUES (?,?,?,?,?,?,?)", occ_buf)
        conn.executemany("INSERT INTO sentence_stats VALUES (?,?,?,?,?,?,?)", stat_buf)
        conn.commit()

    print("Building indices ...", flush=True)
    conn.execute("CREATE INDEX idx_occ_lemma_pos ON occurrences(lemma, pos)")
    conn.execute("CREATE INDEX idx_occ_sentence ON occurrences(sentence_id)")
    conn.commit()

    # dcs_sent_id -> row_id bridge: DCS's own search backend (~/dcs_search)
    # returns results keyed by ITS sent_id field (the original DCS database
    # id, e.g. "714553"), a completely different id space from this script's
    # row_id (= line index in dcs_corpus.jsonl). views_quoteid.py needs to
    # translate between them to fuse dense-search hits with this index's
    # lexical hits into one ranked list. Cheap to build since we already have
    # sent_id_to_rows in memory from load_row_id_map() above.
    print("Building dcs_sent_id -> row_id bridge table ...", flush=True)
    conn.execute("CREATE TABLE dcs_sent_id_map (dcs_sent_id TEXT, sentence_id INTEGER)")
    bridge_rows = [(sid, rid) for sid, rids in sent_id_to_rows.items() for rid in rids]
    conn.executemany("INSERT INTO dcs_sent_id_map VALUES (?,?)", bridge_rows)
    conn.execute("CREATE INDEX idx_dcs_sent_id ON dcs_sent_id_map(dcs_sent_id)")
    # reverse lookup for item 2's UI: reader (work, reader_i) -> sentence_id,
    # used when a user is reading a specific position and wants parallels for
    # THAT sentence (views_parallels.py's work/reader_i query params).
    conn.execute("CREATE INDEX idx_sentence_work_reader ON sentence_stats(work, reader_i)")
    conn.commit()

    missing_rows = set(row_meta) - seen_rows
    print(f"\nDone in {time.time()-t0:.0f}s.")
    print(f"  sentences matched:      {len(seen_rows):,} / {len(row_meta):,}")
    print(f"  missing row_ids:        {len(missing_rows):,} (no matching sent_id found in re-scan)")
    print(f"  sent_ids with no row:   {unmatched_sent_ids:,} (conllu sentences not in the frozen jsonl - expected: filtered/empty ones)")
    print(f"  frozen-text mismatches: {mismatched_text:,} (used frozen jsonl text as ground truth for these)")

    if missing_rows and len(missing_rows) < 50:
        print("  missing row_ids sample:", sorted(missing_rows)[:20])

    # ---- span-reconstruction self-check ----
    print(f"\nSpot-checking {args.verify_sample} random sentences' span reconstruction ...")
    sample_rows = random.sample(sorted(seen_rows), min(args.verify_sample, len(seen_rows)))
    bad = 0
    for row_id in sample_rows:
        cur = conn.execute("SELECT text FROM sentence_stats WHERE sentence_id=?", (row_id,))
        text = cur.fetchone()[0]
        cur = conn.execute("SELECT char_start, char_end FROM occurrences WHERE sentence_id=? ORDER BY token_index", (row_id,))
        rows = cur.fetchall()
        if any(s is None for s, _ in rows):
            bad += 1
            continue
        # spans should be non-decreasing and within bounds; consecutive tokens
        # sharing the exact same (start, end) are expected (sub-tokens of one
        # fused/range surface form) and are NOT a violation.
        prev_span = None
        ok = True
        for s, e in rows:
            if e > len(text) or s < 0:
                ok = False
                break
            if prev_span is not None and (s, e) != prev_span and s < prev_span[1]:
                ok = False
                break
            prev_span = (s, e)
        if not ok:
            bad += 1
    print(f"  {len(sample_rows) - bad}/{len(sample_rows)} sampled sentences: all token spans present, in-order, in-bounds")
    if bad:
        print(f"  ⚠ {bad} sampled sentences had a missing or out-of-order span (expected for some avagraha/edge "
              f"cases; downstream code must treat char_start/char_end as nullable, never assume presence)")

    conn.close()
    print(f"\nWrote {OUT_DB}")


if __name__ == "__main__":
    main()
