"""P0-b shared plumbing: readability/difficulty gate for RAG-sourced example
sentences shown to a specific user (serves items 3 [FSRS context sentences]
and 4 [graded-reader -> corpus bridge]). See 000_Claude/80_reports/260807c
and 260807d for the design this implements, and Fable's second-pass decisions
(same reports) for the thresholds below.

Design decisions baked in here (Fable, 260807):
- known_lemmas() parses the srs_data blob server-side directly (Q2) rather
  than requiring a new client-sending contract - srs-core.js and this app
  ship together (same repo, same deploy), so the "independent schema drift"
  risk that would justify a client-sending contract barely applies here.
  Defensive/fail-open: any parsing problem returns an empty set rather than
  raising - the gate then serves no corpus context, never wrong context.
- Thresholds (Q3) are config constants, not hardcoded inline, because the
  plan's own gate-audit verification step exists specifically to recalibrate
  them against real usage data - don't scatter magic numbers through call
  sites that would then need to be found and changed together.
"""
import json
import os
import sqlite3

from . import db

LEMMA_DB = os.path.join(os.path.dirname(__file__), "..", "data", "lemma_index.sqlite")

# --- tunable thresholds (recalibrate after the gate audit; see report) ---
MIN_KNOWN_COVERAGE = 0.80      # fraction of non-target sentence tokens whose lemma must be "known"
MAX_SENTENCE_TOKENS = 12       # hard cap on sentence length (post-lemmatisation token count)
MIN_GUESSABLE_FREQ_BAND = 6    # unknown non-target tokens must be in this frequency band or commoner
                                # (bands are 0=rarest..9=commonest, built in scripts/build_lemma_index.py)
MIN_CARD_REPS_FOR_KNOWN = 2    # an FSRS card must have survived this many reps to count its lemma as "known"


def _lemma_conn():
    conn = sqlite3.connect(LEMMA_DB)
    conn.row_factory = sqlite3.Row
    return conn


def known_lemmas(user_id) -> set:
    """Best-effort set of lemmas this user 'knows', derived from their FSRS
    card data (srs_data table, one opaque JSON blob per user, owned by the
    client-side static/reader/srs-core.js). Fail-open on any parsing surprise
    - unrecognised shape or missing data returns an empty set, never raises."""
    try:
        conn = db.get_db()
        row = conn.execute("SELECT data FROM srs_data WHERE user_id = ?", (user_id,)).fetchone()
        conn.close()
        if not row or not row["data"]:
            return set()
        blob = json.loads(row["data"])
        cards = blob.get("cards")
        if not isinstance(cards, dict):
            return set()
        return {
            lemma for lemma, card in cards.items()
            if isinstance(card, dict) and (card.get("reps") or 0) >= MIN_CARD_REPS_FOR_KNOWN
        }
    except Exception:
        return set()


def score(sentence_id: int, known: set, target_lemma: str = None, conn=None):
    """Evaluate whether a DCS sentence (by lemma_index row_id) is appropriate
    to show a learner with the given known-lemma set, as an example sentence
    for target_lemma (excluded from the coverage requirement - it is the word
    being taught, not assumed already known).

    conn: optional existing sqlite3 connection to reuse (e.g. a caller
    iterating many candidate sentence_ids for one lemma should open one
    connection and pass it in - opening a fresh connection per call is real
    overhead in that hot-loop use, see views_wordusage.example_sentence()).
    When not passed, opens and closes its own connection as before.

    Returns (passed: bool, reasons: list[str]) - reasons is always populated
    with the checks performed, even on pass (useful for the gate-audit script
    and for production pass-rate logging per the plan's verification step)."""
    own_conn = conn is None
    if own_conn:
        conn = _lemma_conn()
    stat = conn.execute(
        "SELECT token_count, text FROM sentence_stats WHERE sentence_id = ?", (sentence_id,)
    ).fetchone()
    if stat is None:
        if own_conn:
            conn.close()
        return False, ["sentence_id not found in lemma index"]

    occ_rows = conn.execute(
        "SELECT lemma FROM occurrences WHERE sentence_id = ? ORDER BY token_index", (sentence_id,)
    ).fetchall()
    lemmas = [r["lemma"] for r in occ_rows]
    non_target = [l for l in lemmas if l != target_lemma]

    reasons = []
    passed = True

    token_count = stat["token_count"]
    if token_count > MAX_SENTENCE_TOKENS:
        passed = False
        reasons.append(f"too long: {token_count} tokens > cap {MAX_SENTENCE_TOKENS}")
    else:
        reasons.append(f"length ok: {token_count} tokens")

    if non_target:
        known_count = sum(1 for l in non_target if l in known)
        coverage = known_count / len(non_target)
        if coverage < MIN_KNOWN_COVERAGE:
            passed = False
            reasons.append(f"known-coverage {coverage:.0%} < {MIN_KNOWN_COVERAGE:.0%} "
                            f"({known_count}/{len(non_target)} non-target lemmas known)")
        else:
            reasons.append(f"known-coverage ok: {coverage:.0%}")

        unknown = [l for l in non_target if l not in known]
        if unknown:
            placeholders = ",".join("?" * len(unknown))
            bands = dict(conn.execute(
                f"SELECT lemma, band FROM lemma_freq WHERE lemma IN ({placeholders})", unknown
            ).fetchall())
            unguessable = [l for l in unknown if bands.get(l, 0) < MIN_GUESSABLE_FREQ_BAND]
            if unguessable:
                passed = False
                reasons.append(f"{len(unguessable)} unknown lemma(s) below guessable frequency "
                                f"band {MIN_GUESSABLE_FREQ_BAND}: {sorted(set(unguessable))[:5]}")
            else:
                reasons.append("all unknown non-target lemmas are high-frequency/guessable")
    else:
        reasons.append("sentence has no non-target lemmas to check (trivially passes coverage)")

    if own_conn:
        conn.close()
    return passed, reasons


def gate_pass_rate_sample(target_lemma: str, known: set, limit: int = 50):
    """Convenience for the plan's gate-audit verification step: run score()
    over up to `limit` candidate sentences containing target_lemma and report
    the pass rate. Not used at request time - a manual/offline calibration
    tool. See 000_Claude/80_reports/260807d, item 3's verification mechanism."""
    conn = _lemma_conn()
    candidate_ids = [r["sentence_id"] for r in conn.execute(
        "SELECT DISTINCT sentence_id FROM occurrences WHERE lemma = ? LIMIT ?",
        (target_lemma, limit),
    ).fetchall()]
    conn.close()
    results = [score(sid, known, target_lemma=target_lemma) for sid in candidate_ids]
    passed = sum(1 for p, _ in results if p)
    return {
        "target_lemma": target_lemma, "candidates": len(results), "passed": passed,
        "pass_rate": (passed / len(results)) if results else None,
    }
