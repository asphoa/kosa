"""Item 6 (000_Claude/80_reports/260807c/d): quotation identifier - find the
source locus of a half-remembered or variantly-transmitted Sanskrit quotation,
a different job from topical semantic search (/search), which returns
paraphrases rather than sources. Live query (not precomputed, unlike items 2's
parallels panel) because the input is user-supplied at request time.

Retrieval strategy:
1. Normalise the query (app.quote_norm) to a diacritic-collapsed search key -
   the SAME transform scripts/build_quote_index.py applied to the whole
   corpus when building the quote_fts trigram index in data/lemma_index.sqlite.
2. Character-trigram exact-phrase substring match first (fast, high-precision
   for verbatim-but-different-script/diacritic quotes - see the worked
   "dharmakSetre kurukSetre" example in the build script's test run, which
   correctly found both the Mahabharata original and a Puranic citation).
3. If that returns few hits (query is corrupted/partial/reordered, not just
   re-scripted), fall back to a sliding-window match: split the query into
   overlapping word-chunks, phrase-match each chunk, and score candidate
   sentences by how many chunks hit them - tolerates one corrupted pada, a
   missing word, or local reordering while the rest of the verse still
   anchors the match.
4. Fuse with the existing dense semantic endpoint via reciprocal rank fusion,
   lexical-heavy (see FUSION below), since dense-alone returns paraphrases
   (wrong for source-finding) and lexical-alone breaks on real sandhi/
   orthographic variation the collapse doesn't fully catch. The dense backend
   (~/dcs_search) returns results keyed by DCS's OWN sent_id field, a
   different id space from this index's row_id (=line index in
   dcs_corpus.jsonl) - bridged via the dcs_sent_id_map table
   scripts/build_lemma_index.py now builds, so both result sets land in one
   ranked list rather than two side-by-side ones.
"""
import json
import os
import sqlite3
import urllib.parse
import urllib.request

from flask import Blueprint, jsonify, render_template, request

from . import quote_norm
from .auth import login_required
from .views_search import BACKEND as SEARCH_BACKEND

bp = Blueprint("quoteid", __name__)

LEMMA_DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")

RRF_K = 60                     # standard reciprocal-rank-fusion constant (same value the
                                # DCS backend itself uses internally, see search_service.py)
LEXICAL_RRF_MULT = 0.7         # lexical weighted more than dense in the fused score - see
                                # module docstring; tune against tests/gold/quote_queries.json
DENSE_RRF_MULT = 0.3
CHUNK_WORDS = 5                # sliding-window size for the corrupted-query fallback
MIN_QUERY_CHARS = 6            # below this, trigram matching is too noisy to be useful


def _conn():
    conn = sqlite3.connect(LEMMA_DB)
    conn.row_factory = sqlite3.Row
    return conn


def _phrase_match(conn, phrase, limit):
    if len(phrase) < 3:
        return {}
    rows = conn.execute(
        "SELECT rowid AS sentence_id, bm25(quote_fts) AS score FROM quote_fts "
        "WHERE search_key MATCH ? ORDER BY score LIMIT ?",
        ('"' + phrase.replace('"', '') + '"', limit),
    ).fetchall()
    # bm25() is more-negative-is-better in FTS5's convention; flip sign so
    # "higher score = better match" holds consistently for our own fusion math.
    return {r["sentence_id"]: -r["score"] for r in rows}


def lexical_candidates(conn, key: str, limit: int = 30) -> dict:
    """sentence_id -> lexical score (higher = better). Tries the full query as
    one phrase first; if that's thin, falls back to sliding-window chunks so a
    partially-corrupted or reordered query still anchors on its intact parts."""
    full = _phrase_match(conn, key, limit=limit)
    if len(full) >= max(3, limit // 3):
        return full

    words = key.split()
    if len(words) < 4:
        return full  # too short to usefully sub-chunk

    # Try progressively smaller windows (CHUNK_WORDS, then down to 3) rather
    # than one fixed size: a single corrupted/missing word can sit inside
    # EVERY window at one fixed size if the query is short relative to that
    # size (e.g. a 5-word query with one bad word in the middle - every
    # 4-word window still contains it, only 3-word windows can dodge it).
    # Caught by this item's own verification pass on exactly that case.
    chunk_hits = {}  # sentence_id -> number of distinct (chunk, size) matches
    chunk_best_score = {}
    for size in sorted({min(CHUNK_WORDS, len(words) - 1), 3}, reverse=True):
        if size < 3:
            continue
        for i in range(0, len(words) - size + 1):
            chunk = " ".join(words[i:i + size])
            hits = _phrase_match(conn, chunk, limit=10)
            for sid, score in hits.items():
                chunk_hits[sid] = chunk_hits.get(sid, 0) + 1
                chunk_best_score[sid] = max(chunk_best_score.get(sid, 0), score)
    # score: more chunk-matches dominates, best single-chunk score breaks ties
    merged = dict(full)
    for sid, n_chunks in chunk_hits.items():
        merged[sid] = max(merged.get(sid, 0), n_chunks * 10 + chunk_best_score[sid])
    return merged


def _bridge_sent_ids(conn, dcs_sent_ids):
    """DCS sent_id string(s), possibly comma-joined for a passage spanning
    multiple sentences -> lemma_index row_ids. Returns a dict for a batch of
    dcs_sent_id strings to a list of row_ids (usually 0 or 1 each)."""
    all_ids = set()
    for s in dcs_sent_ids:
        all_ids.update(p.strip() for p in s.split(",") if p.strip())
    if not all_ids:
        return {}
    placeholders = ",".join("?" * len(all_ids))
    rows = conn.execute(
        f"SELECT dcs_sent_id, sentence_id FROM dcs_sent_id_map WHERE dcs_sent_id IN ({placeholders})",
        list(all_ids),
    ).fetchall()
    out = {}
    for dcs_id, row_id in rows:
        out.setdefault(dcs_id, []).append(row_id)
    return out


def dense_candidates(conn, raw_query: str, limit: int = 30) -> dict:
    """row_id -> dense rank score (RRF-style, higher = better), via the same
    DCS search backend /search uses (a real HTTP call to the same running
    process, not a shortcut around it - search_service.py is a separate
    FastAPI process, not importable in-process here). Bridged from DCS's own
    sent_id space to this index's row_id space via dcs_sent_id_map."""
    params = urllib.parse.urlencode({"q": raw_query[:500], "limit": limit, "filter": "default"})
    try:
        with urllib.request.urlopen(f"{SEARCH_BACKEND}/api/search?{params}", timeout=60) as r:
            data = json.load(r)
    except Exception:
        return {}
    results = data.get("results", [])
    bridge = _bridge_sent_ids(conn, [row.get("sent_ids") or "" for row in results])
    out = {}
    for rank, row in enumerate(results):
        for dcs_id in (row.get("sent_ids") or "").split(","):
            dcs_id = dcs_id.strip()
            for row_id in bridge.get(dcs_id, []):
                out[row_id] = max(out.get(row_id, 0.0), 1.0 / (RRF_K + rank + 1))
    return out


def quote_search(raw_query: str, limit: int = 10):
    key = quote_norm.normalize_query(raw_query)
    if len(key) < MIN_QUERY_CHARS:
        return {"error": "query too short after normalisation", "results": []}

    conn = _conn()
    lex_raw = lexical_candidates(conn, key, limit=limit * 3)
    # lexical_candidates() scores aren't rank-normalised the same way as RRF
    # (bm25 magnitude, or chunk-count*10+bm25 for the fallback path) - convert
    # to a rank-based RRF contribution so lexical and dense are comparable.
    lex_ranked = sorted(lex_raw.items(), key=lambda x: -x[1])
    lex_rrf = {sid: 1.0 / (RRF_K + rank + 1) for rank, (sid, _score) in enumerate(lex_ranked)}

    dense_rrf = dense_candidates(conn, raw_query, limit=limit * 2)

    fused = {}
    for sid, s in lex_rrf.items():
        fused[sid] = fused.get(sid, 0.0) + LEXICAL_RRF_MULT * s
    for sid, s in dense_rrf.items():
        fused[sid] = fused.get(sid, 0.0) + DENSE_RRF_MULT * s

    results = []
    for sid, score in sorted(fused.items(), key=lambda x: -x[1])[:limit]:
        stat = conn.execute(
            "SELECT text, work, chapter, reader_i FROM sentence_stats WHERE sentence_id=?", (sid,)
        ).fetchone()
        if stat is None:
            continue
        results.append({
            "sentence_id": sid, "score": round(score, 5),
            "in_lexical": sid in lex_rrf, "in_dense": sid in dense_rrf,
            "text": stat["text"], "work": stat["work"], "chapter": stat["chapter"],
            "reader_i": stat["reader_i"],
        })
    conn.close()
    return {"query": raw_query, "search_key": key, "results": results}


@bp.route("/quote-id")
@login_required
def page():
    return render_template("quote_id.html")


@bp.route("/api/quote-search", methods=["POST"])
@login_required
def api_quote_search():
    payload = request.get_json(silent=True) or {}
    q = (payload.get("q") or "").strip()
    if not q or len(q) > 1000:
        return jsonify({"error": "query missing or too long", "results": []}), 400
    try:
        limit = min(max(int(payload.get("limit", 10)), 1), 20)
    except (TypeError, ValueError):
        limit = 10
    return jsonify(quote_search(q, limit=limit))
