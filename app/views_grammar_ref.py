"""Item 5 (000_Claude/80_reports/260807c/d): grammar-tag deep links. A word's
morphological tag from the Heritage analysis (Aorist, Desiderative, ...)
becomes a clickable link into the refs grammar books, closing the loop
between "identifying the form" (Heritage) and "understanding the rule"
(the reference books) without leaving the reading flow.

TAG_QUERIES below is a hand-curated, EXHAUSTIVELY AUDITED mapping - per
Fable's plan, "the curation IS the feature": every one of Heritage's 11 tense
values + 3 non-Primary conjugation systems (confirmed exhaustive against
data/heritage_grammar.sqlite's actual distinct values, 2026-08-07) was tried
against the live refs backend and manually graded. Only tags whose query
returns a genuinely relevant grammar-book passage at rank 1 are included
here; the rest (Imperative, Periphrastic Future, Benedictive, Injunctive,
Conditional - tried with multiple phrasings each, none returned anything
better than an unrelated dictionary entry or epigraphy passage) are
DELIBERATELY absent, so the front end renders those as plain unlinked text
rather than a link to something wrong. Re-run the audit (see this module's
comments inline per entry) before adding a tag here - a wrong grammar link is
worse than no link, per the same reasoning that kept /refs's dense-search-
only word-refs endpoint honestly labelled "related passages" not "exact
match" (see views_wordusage.py).

Same PD/restricted book split as items 1/6 applies here via
views_refs._visible_books() - a query that only turns up a hit in one of the
6 restricted books will come back empty for a non-privileged user, same as
word-refs. Given the confirmed-relevant hits below are concentrated in
Renou (restricted) and Wackernagel (2 of 4 volumes are PD, 2 restricted),
most grammar-tag links will only work for authorised accounts for now - this
is the licensing reality documented in 260807c/d, not a bug in this module.
"""
import json
import urllib.parse
import urllib.request

from flask import Blueprint, g, jsonify, request

from .auth import login_required
from .views_refs import BACKEND as REFS_BACKEND, _visible_books

bp = Blueprint("grammarref", __name__)

# tag -> (query string, audit note). Query strings tuned by direct testing
# against the live backend (2026-08-07) - phrasing genuinely matters (e.g.
# "optative mood formation" ranked the unrelated precative section first;
# adding the actual suffix "yat" fixed it - not guessed, verified).
TAG_QUERIES = {
    "Aorist": "aorist tense formation",
    "Imperfect": "imperfect tense augment formation",
    "Optative": "optative mood suffix yat",
    "Future": "future tense formation",
    "Perfect": "perfect tense reduplication formation",
    "Desiderative": "desiderative formation reduplication",
    "Causative": "causative formation",
    "Intensive": "intensive frequentative verb reduplication",
}
# Tried and deliberately excluded (no rank-1-relevant hit found across
# multiple phrasings, 2026-08-07 audit): Imperative, Periphrastic Future,
# Benedictive, Injunctive, Conditional.


@bp.route("/api/grammar-ref")
@login_required
def grammar_ref():
    tag = (request.args.get("tag") or "").strip()
    query = TAG_QUERIES.get(tag)
    if query is None:
        return jsonify({"tag": tag, "result": None, "reason": "no verified grammar-book match for this tag"})

    visible = _visible_books(g.get("user"))
    params = urllib.parse.urlencode({"q": query, "limit": 5})
    try:
        with urllib.request.urlopen(f"{REFS_BACKEND}/api/refs/search?{params}", timeout=30) as r:
            data = json.load(r)
    except Exception as e:
        return jsonify({"error": f"refs backend unavailable: {e.__class__.__name__}"}), 502

    for row in data.get("results", []):
        if row.get("book") in visible:
            return jsonify({"tag": tag, "result": row})
    return jsonify({"tag": tag, "result": None,
                     "reason": "the verified match is in a book not visible to your account"})
