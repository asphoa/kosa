#!/usr/bin/env python3
"""Item 6 (000_Claude/80_reports/260807c/d): build a character-trigram FTS5
index for the quotation-identifier, from the already-built
data/lemma_index.sqlite's sentence_stats table (no need to re-touch the raw
CoNLL-U corpus - all this needs is sentence text, already extracted).

Adds a `quote_fts` virtual table INTO lemma_index.sqlite itself (not a
separate file) so app/views_quoteid.py can join FTS hits straight back to
sentence_stats by rowid=sentence_id without an ATTACH. Uses SQLite's native
FTS5 trigram tokenizer (requires SQLite >= 3.34; confirmed available,
2026-08-07: system sqlite3 module reports 3.53.4).

Each row's indexed text is app.quote_norm.collapse_to_search_key() applied to
the sentence text - the SAME function views_quoteid.py must run on a user's
query, or matching silently degrades (see that module's docstring).

Usage: run from kosa-site root with the project venv (needs the app package
importable, unlike build_lemma_index.py which deliberately avoids kosa-site's
venv - this one's fine to run either way since it only needs sqlite3 + the
app.quote_norm module, no numpy):
  .venv/bin/python scripts/build_quote_index.py
"""
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import quote_norm  # noqa: E402

DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")


def main():
    t0 = time.time()
    conn = sqlite3.connect(DB)
    conn.execute("DROP TABLE IF EXISTS quote_fts")
    conn.execute("CREATE VIRTUAL TABLE quote_fts USING fts5(search_key, content='', tokenize='trigram')")

    total = conn.execute("SELECT COUNT(*) FROM sentence_stats").fetchone()[0]
    print(f"{total:,} sentences to index", flush=True)

    cur = conn.execute("SELECT sentence_id, text FROM sentence_stats")
    buf = []
    n = 0
    empty_keys = 0
    while True:
        rows = cur.fetchmany(50_000)
        if not rows:
            break
        for sid, text in rows:
            key = quote_norm.collapse_to_search_key(text)
            if not key:
                empty_keys += 1
                continue
            buf.append((sid, key))
        conn.executemany("INSERT INTO quote_fts(rowid, search_key) VALUES (?, ?)", buf)
        conn.commit()
        n += len(buf)
        buf.clear()
        print(f"  {n:,}/{total:,} indexed, elapsed {time.time()-t0:.0f}s", flush=True)

    print(f"Done in {time.time()-t0:.0f}s. Indexed {n:,} sentences, {empty_keys:,} had an empty search key (skipped).")
    conn.close()


if __name__ == "__main__":
    main()
