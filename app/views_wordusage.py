"""Item 1 (kosa RAG-expansion plan, 000_Claude/80_reports/260807c/d): two new
endpoints feeding tabs on the word-click analyze popup, alongside the existing
`/api/analyze` dictionary lookup.

`/api/word-usage`: real corpus usage sentences for a resolved lemma, from
data/lemma_index.sqlite (built by scripts/build_lemma_index.py). Exact
lemma-match, never surface-string search - this is the load-bearing
homonymy-safety property the panel and Fable both flagged (short stems like
`mā`/`vā`/`kṛ` collapse wildly different senses under naive string search;
DCS's own lemmatisation already disambiguates them, so matching on the
Heritage-resolved lemma inherits that disambiguation for free). Open to any
logged-in user - DCS content is CC BY 4.0, no licensing gate needed (matches
Fable's Q4 reasoning for the parallels panel, same underlying content).

`/api/word-refs`: reference-book (grammar/etymology) entries for a lemma, via
the refs backend (127.0.0.1:8801). Reuses views_refs._visible_books() so the
same PD/restricted book split applies here - ordinary users only ever see
content from the 4 public-domain books, exactly as on the /refs page itself.
⚠ Known limitation, not silently glossed over: the refs backend only exposes
dense (BGE-M3) search, no lexical/BM25-only mode, so this is dense search on
the bare lemma string, not the "lexical primary" design Fable's plan called
for at word granularity - that would need a change to refs_search_service.py
itself (a separate service, outside this repo). Results are therefore labelled
"related passages" in the API response, not asserted as exact matches; a true
lexical layer for /refs is follow-up work, not done in this pass.
"""
import json
import sqlite3
import urllib.parse
import urllib.request
import os

from flask import Blueprint, g, jsonify, request

from .auth import login_required
from .views_refs import BACKEND as REFS_BACKEND, _visible_books

bp = Blueprint("wordusage", __name__)

LEMMA_DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")

# Heritage's declension/conjugation engine tags results "noun"/"verb" (app/sanskrit.py
# _decl_analyses/_conj_analyses); DCS's CoNLL-U UPOS tagset is finer (NOUN/PRON/ADJ/
# VERB/...). This is a soft preference, not a hard filter - see module docstring
# for why exact-lemma-match already delivers the safety property that matters.
_POS_HINT = {"noun": {"NOUN", "PRON", "ADJ"}, "verb": {"VERB"}}

MAX_PER_WORK = 2   # diversity cap: don't let one long work dominate the result list
CANDIDATE_POOL = 500  # how many raw occurrence rows to pull before diversity-sampling


def _lemma_conn():
    conn = sqlite3.connect(LEMMA_DB)
    conn.row_factory = sqlite3.Row
    return conn


def _sample_usage(lemma, pos_hint, limit):
    conn = _lemma_conn()
    # token_count band excludes degenerate single/two-word fragments (glosses,
    # vocatives, terse sūtra-style entries - real DCS content, but useless as
    # "here's the word used in context" examples) at the short end, and very
    # long kāvya/śāstra sentences at the long end; prefer shorter within the
    # band as a simplicity tiebreak, not because shorter = better per se.
    rows = conn.execute(
        """SELECT o.char_start, o.char_end, o.pos,
                  s.sentence_id, s.text, s.work, s.chapter, s.reader_i, s.token_count
           FROM occurrences o JOIN sentence_stats s ON s.sentence_id = o.sentence_id
           WHERE o.lemma = ? AND s.token_count BETWEEN 3 AND 20
           ORDER BY s.token_count ASC
           LIMIT ?""",
        (lemma, CANDIDATE_POOL),
    ).fetchall()
    if not rows:
        # fall back to the full range rather than showing nothing - a short
        # gloss-like fragment is still better than zero examples
        rows = conn.execute(
            """SELECT o.char_start, o.char_end, o.pos,
                      s.sentence_id, s.text, s.work, s.chapter, s.reader_i, s.token_count
               FROM occurrences o JOIN sentence_stats s ON s.sentence_id = o.sentence_id
               WHERE o.lemma = ?
               ORDER BY s.token_count ASC
               LIMIT ?""",
            (lemma, CANDIDATE_POOL),
        ).fetchall()
    conn.close()
    if not rows:
        return []

    pos_set = _POS_HINT.get(pos_hint or "")
    if pos_set:
        filtered = [r for r in rows if r["pos"] in pos_set]
        if filtered:
            rows = filtered

    seen_work = {}
    out = []
    for r in rows:
        w = r["work"] or "?"
        if seen_work.get(w, 0) >= MAX_PER_WORK:
            continue
        seen_work[w] = seen_work.get(w, 0) + 1
        out.append({
            "text": r["text"], "work": r["work"], "chapter": r["chapter"],
            "char_start": r["char_start"], "char_end": r["char_end"],
            "reader_i": r["reader_i"],
        })
        if len(out) >= limit:
            break
    return out


@bp.route("/api/word-usage")
@login_required
def word_usage():
    lemma = (request.args.get("lemma") or "").strip()
    if not lemma or len(lemma) > 60:
        return jsonify({"lemma": lemma, "results": []})
    pos_hint = (request.args.get("pos") or "").strip().lower()
    try:
        limit = min(max(int(request.args.get("limit", 5)), 1), 10)
    except ValueError:
        limit = 5
    return jsonify({"lemma": lemma, "results": _sample_usage(lemma, pos_hint, limit)})


@bp.route("/api/word-refs")
@login_required
def word_refs():
    lemma = (request.args.get("lemma") or "").strip()
    if not lemma or len(lemma) > 60:
        return jsonify({"lemma": lemma, "results": []})
    try:
        limit = min(max(int(request.args.get("limit", 5)), 1), 10)
    except ValueError:
        limit = 5

    visible = _visible_books(g.get("user"))
    params = urllib.parse.urlencode({"q": lemma, "limit": min(limit * 3, 50)})
    try:
        with urllib.request.urlopen(f"{REFS_BACKEND}/api/refs/search?{params}", timeout=30) as r:
            data = json.load(r)
    except Exception as e:
        return jsonify({"error": f"refs backend unavailable: {e.__class__.__name__}"}), 502

    # always filter against the caller's visible-book set; for a privileged
    # user _visible_books() returns all 10 books, so this is then a no-op.
    results = [row for row in data.get("results", []) if row.get("book") in visible][:limit]
    return jsonify({"lemma": lemma, "results": results,
                     "note": "related passages, dense search - not asserted exact matches"})
