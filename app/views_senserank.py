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

260811: embedding calls run CONCURRENTLY (ThreadPoolExecutor), not
sequentially. Found via live production testing: 1 context + up to ~9 sense
calls run one after another could take 20-30s+ under real traffic (waitress
runs only 4 worker threads total, shared with the whole site - a slow
sequential request here starves everything else too). Firing all calls in
parallel bounds worst-case wall time to roughly one call's timeout instead
of N calls' worth, and stops this endpoint from monopolising a worker
thread for the sum of several round-trips.
"""
import json
import math
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, g, jsonify, request

from . import sanskrit
from .auth import login_required
from .views_main import _blocked_dicts

bp = Blueprint("senserank", __name__)

LLAMA_URL = "http://127.0.0.1:8090"
MAX_SENSE_CHARS = 400   # keep per-sense embedding calls cheap; a gloss's opening matters most for sense identity
MAX_CONCURRENT_EMBEDS = 10   # context + up to 9 senses in flight at once; bounds thread/connection fan-out
_TAG_STRIP = re.compile(r"<[^>]+>")


def _embed(text: str):
    body = json.dumps({"content": text}).encode()
    req = urllib.request.Request(f"{LLAMA_URL}/embedding", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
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
        sense_texts = [_strip_html(gl.get("html", ""))[:MAX_SENSE_CHARS] for gl in glosses]
        # index 0 = reading context; indices 1..N = each gloss's sense text (empty string -> skip, score 0)
        jobs = [context[:500]] + sense_texts
        with ThreadPoolExecutor(max_workers=min(MAX_CONCURRENT_EMBEDS, len(jobs))) as pool:
            vecs = list(pool.map(lambda t: _embed(t) if t else None, jobs))
        ctx_vec = vecs[0]
        for gl, sense_text, vec in zip(glosses, sense_texts, vecs[1:]):
            gl["_score"] = _cosine(ctx_vec, vec) if sense_text and vec else 0.0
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
