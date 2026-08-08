"""Item 2 (000_Claude/80_reports/260807c/d, recalibrated 260808): serves the
precomputed "similar passages" panel in the Reader (renamed from "parallel
passages" - see the 260808 note below on why). Raw neighbour candidates come
from data/parallels.sqlite (scripts/build_parallels.py, offline batch job);
this endpoint does the CHEAP per-request filtering that script's docstring
deferred here on purpose - formulaic-filler downranking and near-duplicate
dedup only need to run over the ~50 rows for one query, not all ~15M
candidate pairs computed at build time.

260808 recalibration (000_Claude/80_reports/260808a-mitra-e-similarity-
calibration.md): the first build shipped with an unvalidated 0.82 cosine
threshold baked into the BUILD script, giving only 25.5% sentence coverage
and missing a known genuine cross-work parallel (0.569 raw score). Two
changes: (1) the threshold now lives HERE, at serve time, as
COSINE_THRESHOLD below - the build script writes all top-50 raw scores
unfiltered, so recalibrating is a code edit, not a multi-hour recompute;
(2) this panel is deliberately NOT the tool for verbatim quotation/near-
duplicate detection - that job belongs to item 6's lexical trigram matcher
(app/views_quoteid.py), which already found the test case this panel
missed. This panel answers a different, honest question: "what else reads
as thematically similar", not "what did this quote". Renamed in the UI
(static/reader/read.html) to match.

Open to all logged-in users (Fable's Q4 decision, 260807d): DCS content is
CC BY 4.0, a role gate here would encode taste not licensing, and would cut
against the direction of the refs PD-book opening (same session, same day).
Beginner-facing noise is a UI concern (panel collapsed by default), not an
access-control one - see templates/read.html's integration.
"""
import os
import sqlite3

from flask import Blueprint, jsonify, request

from . import quote_norm
from .auth import login_required

bp = Blueprint("parallels", __name__)

PARALLELS_DB = os.path.join(os.path.dirname(__file__), "..", "data", "parallels.sqlite")
LEMMA_DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")

# A pair is downranked (not dropped - see FORMULAIC_SCORE_MULT) when this
# fraction or more of the SHARED lemmas between query and neighbour sit in
# the commonest frequency band (9 of 0-9, see scripts/build_lemma_index.py) -
# a proxy for "this match is mostly formulaic filler" (ity uktvā, evam uktah)
# rather than a real parallel, reusing app.readability's band data instead of
# building a separate token-trigram document-frequency pipeline (see
# scripts/build_parallels.py's docstring for the full reasoning).
FORMULAIC_SHARE_THRESHOLD = 0.8
FORMULAIC_MIN_SHARED = 2          # below this shared-lemma count the ratio is too noisy to judge
FORMULAIC_SCORE_MULT = 0.4        # downrank, don't hard-drop - a formulaic phrase can still anchor a real parallel
MAX_RESULTS = 8
MIN_NEIGHBOR_TOKENS = 4    # below this, a match is near-meaningless regardless of score - e.g.
                           # a bare "iti" scoring 1.0 against another bare "iti" (found live-testing
                           # this recalibration, 260808). ~8% of DCS sentences are <=3 tokens.

# 260808 recalibration - replaces the old build-time 0.82. Set just above the
# measured random-pair noise ceiling (p99=0.486, p99.9=0.567) and at the low
# edge of the measured thematic-neighbour band (0.60-0.63), both from
# data/parallels.sqlite's own score distribution - not an imported number
# (see 000_Claude/80_reports/260808a-mitra-e-similarity-calibration.md).
# The one known genuine parallel used to catch the old 0.82's failure (the
# Skandapurana/Bhagavadgita pair, 0.569) sits BELOW this cutoff - that is
# expected, not a regression: that pair is a near-verbatim quotation, which
# this panel deliberately no longer targets (see module docstring). It is
# correctly surfaced instead by item 6's lexical matcher.
COSINE_THRESHOLD = 0.60


def _lemma_conn():
    conn = sqlite3.connect(LEMMA_DB)
    conn.row_factory = sqlite3.Row
    return conn


def _sentence_lemma_bands(conn, sentence_id):
    rows = conn.execute("SELECT lemma FROM occurrences WHERE sentence_id=?", (sentence_id,)).fetchall()
    lemmas = {r["lemma"] for r in rows}
    if not lemmas:
        return lemmas, {}
    placeholders = ",".join("?" * len(lemmas))
    bands = dict(conn.execute(
        f"SELECT lemma, band FROM lemma_freq WHERE lemma IN ({placeholders})", list(lemmas)
    ).fetchall())
    return lemmas, bands


def get_parallels(sentence_id: int, limit: int = MAX_RESULTS):
    if not os.path.exists(PARALLELS_DB):
        return {"error": "parallels index not built yet", "results": []}

    pconn = sqlite3.connect(PARALLELS_DB)
    pconn.row_factory = sqlite3.Row
    rows = pconn.execute(
        "SELECT neighbor_id, score FROM neighbors WHERE sentence_id=? AND score>=? ORDER BY rank",
        (sentence_id, COSINE_THRESHOLD)
    ).fetchall()
    pconn.close()
    if not rows:
        return {"sentence_id": sentence_id, "results": []}

    lconn = _lemma_conn()
    query_lemmas, _ = _sentence_lemma_bands(lconn, sentence_id)

    scored = []      # all candidates surviving the threshold, before near-dup dedup
    seen_keys = {}  # search_key -> best-scoring result kept so far (near-dup dedup)
    for r in rows:
        nid, score = r["neighbor_id"], r["score"]
        stat = lconn.execute(
            "SELECT text, work, chapter, reader_i, token_count FROM sentence_stats WHERE sentence_id=?", (nid,)
        ).fetchone()
        if stat is None or stat["token_count"] < MIN_NEIGHBOR_TOKENS:
            continue

        neighbor_lemmas, neighbor_bands = _sentence_lemma_bands(lconn, nid)
        shared = query_lemmas & neighbor_lemmas
        adj_score = score
        if len(shared) >= FORMULAIC_MIN_SHARED:
            commonest = sum(1 for l in shared if neighbor_bands.get(l, 0) >= 9)
            if commonest / len(shared) >= FORMULAIC_SHARE_THRESHOLD:
                adj_score = score * FORMULAIC_SCORE_MULT

        # near-duplicate dedup: same normalised search key (item 6's
        # collapse_to_search_key, reused here rather than a separate
        # cosine+edit-distance union-find pass) -> keep only the best-scoring
        key = quote_norm.collapse_to_search_key(stat["text"])
        if key in seen_keys and seen_keys[key]["adj_score"] >= adj_score:
            continue
        entry = {
            "sentence_id": nid, "text": stat["text"], "work": stat["work"],
            "chapter": stat["chapter"], "reader_i": stat["reader_i"],
            "score": round(score, 4), "adj_score": round(adj_score, 4),
            "formulaic": adj_score < score,
        }
        seen_keys[key] = entry
        scored.append(entry)

    lconn.close()
    # dedup may have left stale lower-score entries in `scored` alongside a
    # later better one for the same key - filter to exactly what seen_keys kept
    kept_ids = {e["sentence_id"] for e in seen_keys.values()}
    final = [e for e in scored if e["sentence_id"] in kept_ids]
    final.sort(key=lambda e: -e["adj_score"])
    return {"sentence_id": sentence_id, "results": final[:limit]}


def _resolve_sentence_id(request):
    """sentence_id directly, or (work, reader_i) - the Reader's own addressing
    scheme (see static/reader/read.html's TID/popWord.vi) - resolved via the
    idx_sentence_work_reader index. Returns None if neither resolves."""
    raw = request.args.get("sentence_id")
    if raw is not None:
        try:
            return int(raw)
        except ValueError:
            return None
    work = request.args.get("work")
    reader_i = request.args.get("reader_i")
    if work is None or reader_i is None:
        return None
    try:
        reader_i = int(reader_i)
    except ValueError:
        return None
    conn = _lemma_conn()
    row = conn.execute(
        "SELECT sentence_id FROM sentence_stats WHERE work=? AND reader_i=?", (work, reader_i)
    ).fetchone()
    conn.close()
    return row["sentence_id"] if row else None


@bp.route("/api/parallels")
@login_required
def api_parallels():
    sentence_id = _resolve_sentence_id(request)
    if sentence_id is None:
        return jsonify({"error": "sentence_id, or work+reader_i, required", "results": []}), 400
    try:
        limit = min(max(int(request.args.get("limit", MAX_RESULTS)), 1), 20)
    except ValueError:
        limit = MAX_RESULTS
    return jsonify(get_parallels(sentence_id, limit=limit))
