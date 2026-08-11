"""Item 7 (000_Claude/80_reports/260807c/d) - context-aware sense ranking for
polysemous dictionary entries. Rank which of a lemma's several dictionary
senses to show first by embedding similarity between the sentence currently
being read and each candidate sense's text.

⚠ Built on explicit owner override, 2026-08-07: Fable's own panel recommended
DEFERRING this item, with a specific trigger condition ("revisit only after
items 1+3 run a month with stable lemma plumbing, and only if reader
analytics show polysemous-headword lookups are common") that has not been
met - items 1+3 shipped in this same session, not run for a month. The
owner explicitly asked for this to be built now anyway. This module does not
resolve Fable's underlying concern, it implements against it: "a wrongly-
ranked first sense is worse than the current neutral ordering - it asserts
an interpretation." Ship this feature framed as a ranking HINT (see the
front-end's presentation), not an authoritative reordering, and revisit
after real usage data exists.

Deliberately simpler than Fable's original design, and NOT the "new offline
embedding pipeline over pre-embedded dictionary senses" Fable's plan called
for (their stated main cost driver: "requires embedding dictionary senses -
new pipeline, own QA burden"). Instead this embeds live, per-request: one
query (the reading context) plus a handful of candidate sense texts
(typically well under 10 per lemma), reusing the already-running MITRA-E
llama-server (127.0.0.1:8090 on ovh-rise1, the SAME encoder the DCS search
backend already uses - see ~/dcs_search/search_service.py's encode_query()
for the identical embedding-endpoint call pattern this module's embed()
mirrors). No new model, no new vector store, no offline job - the price is
per-request embedding latency (a handful of short MITRA-E calls) instead of
a cached lookup, which is fine for an explicit on-demand action, not
something auto-triggered on every popup open.

Works for any lemma with 2+ distinct dictionary entries, not a hardcoded
pilot list - Fable's "pilot on ~20 famous polysemes before generalising"
advice is followed at the VERIFICATION level this session (artha, dharma,
guna, rasa - see this feature's commit message for results), not by
restricting the feature's reach in code to those four words.
"""
import json
import math
import re
import urllib.request

from flask import Blueprint, g, jsonify, request

from . import sanskrit
from .auth import login_required
from .views_main import _blocked_dicts

bp = Blueprint("senserank", __name__)

LLAMA_URL = "http://127.0.0.1:8090"
MAX_SENSE_CHARS = 400   # keep per-sense embedding calls cheap; a gloss's opening matters most for sense identity
_TAG_STRIP = re.compile(r"<[^>]+>")

# 260811: live production testing found this endpoint can hang 20-150s+ under
# real conditions - not a bug in this module's own logic, but a genuine,
# previously-undiscovered latency cliff in the CPU-only MITRA-E backend for
# longer inputs specifically: a 1-token embed took ~1s, but a single ~130-
# character gloss text alone took 30s in isolation (no concurrency, no
# backlog, freshly-restarted service - confirmed by direct testing against
# the raw /embedding endpoint). A same-session attempt to fix this by firing
# the embedding calls concurrently made things WORSE (the backend appears to
# serialise/queue concurrent requests rather than truly parallelising them,
# and repeated concurrent bursts left it in a degraded state requiring a
# service restart) - reverted, do not retry that approach without first
# understanding why longer inputs are disproportionately slow.
# Root cause NOT fixed here - only contained: a short per-call timeout means
# this feature fails open FAST (a quick "ranking unavailable" instead of a
# multi-minute hang) rather than papering over a latency problem this
# request-per-embed design was never validated against at realistic gloss
# lengths. A real fix needs either the offline pre-embedded-senses pipeline
# Fable's original design called for, or profiling why the backend's
# per-token cost apparently isn't linear.
EMBED_TIMEOUT = 5


def _embed(text: str):
    body = json.dumps({"content": text}).encode()
    req = urllib.request.Request(f"{LLAMA_URL}/embedding", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=EMBED_TIMEOUT) as r:
        out = json.load(r)
    emb = out[0]["embedding"] if isinstance(out, list) else out["embedding"]
    if isinstance(emb[0], list):  # some llama-server versions nest one extra level
        emb = emb[0]
    norm = math.sqrt(sum(x * x for x in emb))
    return [x / norm for x in emb] if norm > 0 else emb


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b))  # both already L2-normalised


def _strip_html(html: str) -> str:
    return _TAG_STRIP.sub(" ", html or "").strip()


@bp.route("/api/sense-rank")
@login_required
def sense_rank():
    lemma = (request.args.get("lemma") or "").strip()
    context = (request.args.get("context") or "").strip()
    if not lemma or len(lemma) > 60:
        return jsonify({"lemma": lemma, "ranked": None, "reason": "lemma required"})
    if not context:
        return jsonify({"lemma": lemma, "ranked": None, "reason": "no reading context provided"})

    conn = sanskrit._ro(sanskrit.config.DICT_SQLITE) if hasattr(sanskrit, "_ro") else None
    if conn is None:
        return jsonify({"lemma": lemma, "ranked": None, "reason": "internal: dict connection unavailable"}), 500

    glosses = sanskrit._glosses([lemma], conn, lang=getattr(g, "lang", "en"),
                                 sel=None, blocked=_blocked_dicts())
    conn.close()
    if len(glosses) < 2:
        return jsonify({"lemma": lemma, "ranked": glosses, "note": "fewer than 2 senses - nothing to rank"})

    try:
        ctx_vec = _embed(context[:500])
        for gl in glosses:
            sense_text = _strip_html(gl.get("html", ""))[:MAX_SENSE_CHARS]
            gl["_score"] = _cosine(ctx_vec, _embed(sense_text)) if sense_text else 0.0
    except Exception as e:
        # fail open to the ORIGINAL neutral order, not a broken response -
        # per this module's own docstring, a wrong ranking is worse than no
        # ranking, and an embedding-backend hiccup is exactly that case
        return jsonify({"lemma": lemma, "ranked": glosses,
                         "reason": f"ranking unavailable ({e.__class__.__name__}), showing default order"})

    glosses.sort(key=lambda x: -x["_score"])
    for gl in glosses:
        gl["score"] = round(gl.pop("_score"), 4)
    return jsonify({"lemma": lemma, "ranked": glosses,
                     "note": "ranked by similarity to reading context - a hint, not an authoritative ordering"})
