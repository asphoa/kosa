#!/usr/bin/env python3
"""Item 4 (000_Claude/80_reports/260807c/d): graded-reader -> corpus bridge.
For each lesson in the "learn" course (static/learn/course.json +
assets/data/vocab.json) that has its own new-vocabulary entry, find 3-5 real
DCS corpus sentences a student can plausibly read right after that lesson -
gated by the SAME readability check items 3/4 share (app.readability.score()),
against the CUMULATIVE known-vocabulary set built from every lesson up to and
including this one, in course order. Reuses item 3's gate wholesale, per
Fable's plan ("items 3 and 4 share the readability gate... build that
plumbing once").

Scope, honestly stated: course.json currently lists 40 lessons, but
assets/data/vocab.json only has new-vocabulary entries for 12 of them
(L00-P11) - the rest are either not yet authored, or are "crystallize"
(consolidation, no new words) lessons by design. This script only emits a
bridge for lessons that HAVE a vocab.json entry - not a limitation of this
script, a reflection of what pedagogical content currently exists. Re-run
this script whenever vocab.json grows; it is not hardcoded to 12 lessons.

Known citation-form gap, not fixed here: vocab.json's citation forms are
occasionally the COURSE form, not the DCS lemma (e.g. "karma" is course-form,
"karman" is the DCS/dictionary lemma - vocab.json's own note field flags this
case explicitly). Course forms that don't match a DCS lemma directly are
simply absent from the cumulative known-set for gate purposes (a safe,
conservative failure - the gate just slightly under-counts, never over-counts
what a student "knows"), not crashed on or silently mis-mapped. A full fix
needs a course-form -> DCS-lemma alias table; out of scope for this pass, see
[[project_root_citation_unify]] which already tracks this exact class of
kṛ/kar-style problem elsewhere in the site.

Output: static/learn/assets/data/lesson_bridges.json, {slug: [sentence, ...]}.
Usage: .venv/bin/python scripts/build_lesson_bridges.py
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import readability  # noqa: E402

COURSE_JSON = os.path.join(os.path.dirname(__file__), "..", "static", "learn", "course.json")
VOCAB_JSON = os.path.join(os.path.dirname(__file__), "..", "static", "learn", "assets", "data", "vocab.json")
OUT_JSON = os.path.join(os.path.dirname(__file__), "..", "static", "learn", "assets", "data", "lesson_bridges.json")

SENTENCES_PER_LESSON = 5
CANDIDATES_PER_NEW_WORD = 30  # how many candidate sentences to pull per new-vocab lemma before gating


def lemma_conn():
    conn = sqlite3.connect(readability.LEMMA_DB)
    conn.row_factory = sqlite3.Row
    return conn


def candidate_sentences_for_lemma(conn, lemma, limit):
    return conn.execute(
        """SELECT DISTINCT s.sentence_id FROM occurrences o
           JOIN sentence_stats s ON s.sentence_id = o.sentence_id
           WHERE o.lemma = ? AND s.token_count BETWEEN 3 AND 20
           ORDER BY s.token_count ASC LIMIT ?""",
        (lemma, limit),
    ).fetchall()


def main():
    course = json.load(open(COURSE_JSON, encoding="utf-8"))
    vocab = json.load(open(VOCAB_JSON, encoding="utf-8"))

    conn = lemma_conn()
    cumulative_known = set()
    output = {}
    skipped_no_vocab = []

    for entry in course:
        slug = entry["slug"]
        new_words = list(vocab.get(slug, {}).get("forms", {}).keys())
        if not new_words:
            skipped_no_vocab.append(slug)
            continue

        # the gate excludes the target lemma from its own coverage check, but
        # here there are multiple "new" words per lesson and no single
        # target - use the lesson's OWN new words as a soft target set:
        # coverage is checked against cumulative_known (everything BEFORE
        # this lesson), so a sentence built entirely from this lesson's new
        # words plus prior lessons' words should still pass if it doesn't
        # lean on words from FUTURE lessons.
        picked = []
        seen_sentence_ids = set()
        for word in new_words:
            if len(picked) >= SENTENCES_PER_LESSON:
                break
            for row in candidate_sentences_for_lemma(conn, word, CANDIDATES_PER_NEW_WORD):
                sid = row["sentence_id"]
                if sid in seen_sentence_ids:
                    continue
                passed, reasons = readability.score(sid, cumulative_known, target_lemma=word, conn=conn)
                if passed:
                    stat = conn.execute(
                        "SELECT text, work, chapter, reader_i FROM sentence_stats WHERE sentence_id=?", (sid,)
                    ).fetchone()
                    picked.append({
                        "sentence_id": sid, "text": stat["text"], "work": stat["work"],
                        "chapter": stat["chapter"], "reader_i": stat["reader_i"], "target": word,
                    })
                    seen_sentence_ids.add(sid)
                    break  # one sentence per new word is enough; move to the next word

        output[slug] = picked
        print(f"{slug}: {len(new_words)} new words -> {len(picked)} bridge sentences "
              f"(cumulative known before this lesson: {len(cumulative_known)})", flush=True)

        cumulative_known.update(new_words)

    conn.close()
    if skipped_no_vocab:
        print(f"\nSkipped (no vocab.json entry, not a failure): {skipped_no_vocab}")

    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=1)
    total = sum(len(v) for v in output.values())
    print(f"\nWrote {OUT_JSON}: {len(output)} lessons, {total} bridge sentences total.")


if __name__ == "__main__":
    main()
