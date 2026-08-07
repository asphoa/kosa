"""Item 6 (000_Claude/80_reports/260807c/d): text normalisation for the
quotation-identifier. A user pastes a half-remembered or variantly-transmitted
verse in whatever script/transliteration they have at hand (Devanagari,
Harvard-Kyoto, or IAST typed without diacritics because they don't remember
them, or don't have an easy way to type them) - this module collapses all of
those, and the corpus text itself, onto one consistent "search key" so
character-trigram matching (scripts/build_quote_index.py, views_quoteid.py)
isn't defeated by superficial script/diacritic differences.

The search key deliberately loses information (diacritics collapsed to base
Latin letters, e.g. s/ś/ṣ all become "s") - this is a feature for THIS use
case, not a bug: a user hunting a quote often doesn't remember or can't type
the diacritics correctly, and śānti vs santi colliding in the search key is
exactly the kind of forgiveness this mode needs, unlike topical semantic
search or the word-usage/refs lookups elsewhere in the app, which all keep
exact IAST because collapsing there would reintroduce the homonymy risk the
panel flagged. Do not reuse collapse_to_search_key() outside this one mode.
"""
import re
import unicodedata

from aksharamukha import transliterate

_DEVANAGARI_RANGE = re.compile(r"[ऀ-ॿ]")
_IAST_DIACRITICS = re.compile(r"[āīūṛṝḷḹṃḥṅñṭḍṇśṣ]", re.IGNORECASE)
# Harvard-Kyoto marks retroflexes/sibilants with capitals amid otherwise
# lowercase text (kRSNa, zaGkara) - a lowercase-only or Title-Case pasted
# string never looks like this, so a mid-word capital letter is a fair signal.
_HK_MIDWORD_CAPITAL = re.compile(r"[a-z][A-Z]")


def detect_script(text: str) -> str:
    """Best-effort guess: 'Devanagari', 'IAST', or 'HK'. Not exhaustive (no
    Bengali/Tamil/etc. detection - out of scope for this mode, see module
    docstring) but covers the three input types the plan calls out."""
    if _DEVANAGARI_RANGE.search(text):
        return "Devanagari"
    if _IAST_DIACRITICS.search(text):
        return "IAST"
    if _HK_MIDWORD_CAPITAL.search(text):
        return "HK"
    return "IAST"  # default: treat plain-ASCII input as (possibly diacritic-less) IAST


def to_iast(text: str, src_script: str = None) -> str:
    """Convert to IAST via aksharamukha if not already IAST-ish; a detection
    or conversion failure falls back to the original text unchanged (fail
    open - this feeds a fuzzy search, not a correctness-critical path)."""
    src = src_script or detect_script(text)
    if src == "IAST":
        return text
    try:
        return transliterate.process(src, "IAST", text)
    except Exception:
        return text


_DANDA = re.compile(r"[।॥]")
_AVAGRAHA = re.compile(r"['ऽ’]")
_VERSE_NUM = re.compile(r"\d+([.,]\d+)*")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_WS = re.compile(r"\s+")

# ā->a, ī->i, ū->u, ṛ/ṝ->r, ḷ/ḹ->l, ṃ->m, ḥ->h, ṅ->n, ñ->n, ṭ->t, ḍ->d,
# ṇ->n, ś/ṣ->s - deliberately lossy, see module docstring.
_COLLAPSE = str.maketrans({
    "ā": "a", "ī": "i", "ū": "u", "ṛ": "r", "ṝ": "r", "ḷ": "l", "ḹ": "l",
    "ṃ": "m", "ḥ": "h", "ṅ": "n", "ñ": "n", "ṭ": "t", "ḍ": "d", "ṇ": "n",
    "ś": "s", "ṣ": "s",
})


def collapse_to_search_key(text: str) -> str:
    """NFC-normalise, strip daṇḍa/avagraha/verse numbers/punctuation, collapse
    IAST diacritics to base Latin, lowercase, collapse whitespace. Applied
    identically to corpus text (at index-build time) and to a user's query (at
    search time) - the two sides must run through EXACTLY this function or
    matching silently degrades; there is no second implementation anywhere."""
    t = unicodedata.normalize("NFC", text)
    t = _DANDA.sub(" ", t)
    t = _AVAGRAHA.sub("", t)
    t = _VERSE_NUM.sub(" ", t)
    t = t.translate(_COLLAPSE)
    t = _PUNCT.sub(" ", t)
    t = t.lower()
    t = _WS.sub(" ", t).strip()
    return t


def normalize_query(raw: str) -> str:
    """Full pipeline for a user-pasted query: detect script -> IAST -> search key.

    ⚠ Known gap, not fixed here: ASCII digraph romanisation (ITRANS-style "sh"
    for ṣ/ś, "ch" for c/ch, etc.) is detected as plain IAST (no diacritics ->
    default branch) and NOT digraph-collapsed, so it won't collide in the
    search key with the same word written in proper diacritic IAST or
    converted from Devanagari/HK. Trigram matching is still partially
    tolerant (most of a longer phrase still overlaps), so this degrades
    precision rather than breaking the mode outright. Not fixed here because
    digraph substitution is genuinely ambiguous without more context ("sh"
    can be a real s+h sequence, not just ṣ) and a wrong blind substitution
    risks introducing false matches with no evaluation data to catch it -
    see tests/gold/quote_queries.json's recall numbers before attempting a
    fix, and add ITRANS-input cases to that gold set first if this turns out
    to matter in practice."""
    iast = to_iast(raw)
    return collapse_to_search_key(iast)
