#!/usr/bin/env python3
"""
Build per-text chapter index files (data/<Text>.chapters.json) from the DCS
conllu corpus, and annotate catalog.json with "nch" (chapter count) for texts
that got a file.

Chapter index file format (one per qualifying text):
  [{"l": "<chapter label>", "s": <0-based start index>, "n": <sentence count>}, ...]

A file is emitted ONLY for texts with >= 2 chapters that pass verification
against the flat data/<Text>.json sentence array:
  (a) sum of chapter "n" == len(flat array)
  (b) for every chapter, the "# text =" of its first qualifying sentence
      equals flat_array[s]["t"] exactly.

Source of truth for sentence qualification and file ordering: the same filter
used by /Volumes/Zeit/Claude/corpora/build_corpus.py (function build()):
  - blocks are separated by blank lines (\\n\\s*\\n)
  - a block counts as one sentence iff it has a "# text = ..." line AND at
    least one non-comment line with > 5 tab-separated columns
  - files are walked via sorted(glob.glob(textdir + "/*.conllu")) (never
    *.conllu_parsed)

Special cases (no DCS directory):
  - Bhagavadgītā: derived from static/reader/gita_reader.json ("ch" field),
    verified against data/Bhagavadgītā.json length.
  - Nala: derived from static/reader's sibling project
    /Users/asphodelus/Claude/sanskrit-nala-reader/data/nala_reader.json
    ("ch" field), verified against data/Nala.json length. Labelled
    "MBh, 3, <ch>".

This script does not modify any <Text>.json sentence files.
"""

import glob
import json
import os
import re
import sys
import unicodedata

READER_DIR = "/Users/asphodelus/Claude/corpus-site/static/reader"
DATA_DIR = os.path.join(READER_DIR, "data")
CATALOG_PATH = os.path.join(DATA_DIR, "catalog.json")
DCS_FILES = "/Volumes/Zeit/Claude/corpora/sanskrit/dcs-oliverhellwig/dcs/data/conllu/files"
GITA_READER_PATH = os.path.join(READER_DIR, "gita_reader.json")
NALA_READER_PATH = "/Users/asphodelus/Claude/sanskrit-nala-reader/data/nala_reader.json"

BLOCK_SPLIT_RE = re.compile(r"\n\s*\n")


def count_and_index_sentences(conllu_text):
    """
    Parse one .conllu file's raw text. Return a list of qualifying sentences,
    each as the exact string from its "# text = ..." line (stripped).
    Mirrors build_corpus.py's build() filter exactly.
    """
    out = []
    for b in BLOCK_SPLIT_RE.split(conllu_text.strip()):
        txt = None
        has_word = False
        for l in b.splitlines():
            if l.startswith("# text ="):
                txt = l.split("=", 1)[1].strip()
            elif l and not l.startswith("#"):
                c = l.split("\t")
                if len(c) > 5:
                    has_word = True
        if txt and has_word:
            out.append(txt)
    return out


def find_dcs_dir(text_id):
    """Locate the DCS directory for a catalog text id, trying NFC/NFD variants."""
    direct = os.path.join(DCS_FILES, text_id)
    if os.path.isdir(direct):
        return direct
    nfc = unicodedata.normalize("NFC", text_id)
    nfd = unicodedata.normalize("NFD", text_id)
    for cand in (nfc, nfd):
        p = os.path.join(DCS_FILES, cand)
        if os.path.isdir(p):
            return p
    # last resort: scan directory listing and compare normalized forms
    try:
        entries = os.listdir(DCS_FILES)
    except OSError:
        return None
    for e in entries:
        if unicodedata.normalize("NFC", e) == nfc or unicodedata.normalize("NFD", e) == nfd:
            return os.path.join(DCS_FILES, e)
    return None


def build_chapters_from_dcs(text_dir):
    """
    Walk sorted *.conllu files, read chapter label + qualifying sentence
    "# text=" strings per file, merge consecutive files sharing an identical
    label. Return list of dicts: {"l", "s"(placeholder int count-so-far via
    caller), "n", "_first_text"(internal, stripped before emission)}.
    Actually returns (chapters, flat_texts) where chapters entries carry
    "_first_text" for verification and flat_texts is the full ordered list
    of "# text=" strings (== the flat sentence array order).
    """
    files = sorted(glob.glob(os.path.join(text_dir, "*.conllu")))
    chapters = []  # list of {"l":..., "_texts": [list of qualifying text strings]}
    for f in files:
        try:
            content = open(f, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError) as e:
            raise RuntimeError(f"read error on {f}: {e}")
        label = None
        for l in content.splitlines():
            if l.startswith("## chapter:"):
                label = l.split(":", 1)[1].strip()
                break
            if l and not l.startswith("#"):
                break
        if label is None:
            raise RuntimeError(f"no '## chapter:' header found in {f}")
        texts = count_and_index_sentences(content)
        if chapters and chapters[-1]["l"] == label:
            chapters[-1]["_texts"].extend(texts)
        else:
            chapters.append({"l": label, "_texts": texts})

    flat_texts = []
    out = []
    for ch in chapters:
        if not ch["_texts"]:
            # Empty stub chapter (e.g. a DCS conllu file with a '## chapter:'
            # header but zero qualifying sentence blocks). Dropping rather
            # than emitting an n=0 entry avoids a chapter-index card whose
            # "s" points at an unrelated later chapter's first sentence.
            continue
        s = len(flat_texts)
        n = len(ch["_texts"])
        first_text = ch["_texts"][0]
        out.append({"l": ch["l"], "s": s, "n": n, "_first_text": first_text})
        flat_texts.extend(ch["_texts"])
    return out, flat_texts


def verify_chapters(chapters, flat_array):
    """
    Verify: sum(n) == len(flat_array); for every chapter with n>0, the
    "# text=" first-sentence string equals flat_array[s]["t"] exactly.
    Returns (ok: bool, reason: str or None).
    """
    total = sum(c["n"] for c in chapters)
    if total != len(flat_array):
        return False, f"sentence count mismatch: chapters sum={total} vs flat array={len(flat_array)}"
    for c in chapters:
        if c["n"] == 0:
            # build_chapters_from_dcs() drops empty chapters before this
            # point, so n==0 here indicates a logic error upstream.
            return False, f"unexpected n=0 chapter reached verification (label={c['l']!r})"
        idx = c["s"]
        if idx >= len(flat_array):
            return False, f"chapter start index {idx} out of range (label={c['l']!r})"
        expected = flat_array[idx].get("t")
        got = c.get("_first_text")
        if expected != got:
            return False, (
                f"first-sentence mismatch at chapter {c['l']!r} (s={idx}): "
                f"flat_array text={expected!r} vs conllu text={got!r}"
            )
    return True, None


def strip_internal(chapters):
    return [{"l": c["l"], "s": c["s"], "n": c["n"]} for c in chapters]


def load_flat_array(text_id):
    path = os.path.join(DATA_DIR, f"{text_id}.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def process_dcs_text(text_id):
    """Returns (status, payload) where status in {"emitted","single","failed"}."""
    text_dir = find_dcs_dir(text_id)
    if text_dir is None:
        return "failed", {"text": text_id, "reason": "no DCS directory found (incl. NFC/NFD variants)"}

    flat_array = load_flat_array(text_id)
    if flat_array is None:
        return "failed", {"text": text_id, "reason": f"missing data/{text_id}.json"}

    try:
        chapters, flat_texts = build_chapters_from_dcs(text_dir)
    except RuntimeError as e:
        return "failed", {"text": text_id, "reason": str(e)}

    if len(chapters) == 0:
        return "failed", {"text": text_id, "reason": "no chapters found in DCS directory"}

    if len(chapters) == 1:
        # still verify sentence count sanity for informational purposes, but
        # per spec: no file, just count it as single-chapter.
        return "single", {"text": text_id, "n_dcs": len(flat_texts), "n_flat": len(flat_array)}

    ok, reason = verify_chapters(chapters, flat_array)
    if not ok:
        return "failed", {"text": text_id, "reason": reason}

    return "emitted", {"text": text_id, "chapters": strip_internal(chapters)}


def process_bhagavadgita():
    text_id = "Bhagavadgītā"
    flat_array = load_flat_array(text_id)
    if flat_array is None:
        return "failed", {"text": text_id, "reason": f"missing data/{text_id}.json"}
    if not os.path.isfile(GITA_READER_PATH):
        return "failed", {"text": text_id, "reason": "missing gita_reader.json"}
    with open(GITA_READER_PATH, encoding="utf-8") as fh:
        gita = json.load(fh)
    if len(gita) != len(flat_array):
        return "failed", {
            "text": text_id,
            "reason": f"length mismatch: gita_reader.json={len(gita)} vs data/{text_id}.json={len(flat_array)}",
        }

    chapters = []
    cur_ch = None
    cur_start = 0
    cur_count = 0
    for i, item in enumerate(gita):
        ch = item.get("ch")
        if ch is None:
            return "failed", {"text": text_id, "reason": f"gita_reader.json item {i} missing 'ch' field"}
        if cur_ch is None:
            cur_ch = ch
            cur_start = i
            cur_count = 1
        elif ch == cur_ch:
            cur_count += 1
        else:
            chapters.append({"l": f"BhG, {cur_ch}", "s": cur_start, "n": cur_count})
            cur_ch = ch
            cur_start = i
            cur_count = 1
    if cur_ch is not None:
        chapters.append({"l": f"BhG, {cur_ch}", "s": cur_start, "n": cur_count})

    if len(chapters) < 2:
        return "single", {"text": text_id, "n_dcs": len(gita), "n_flat": len(flat_array)}

    total = sum(c["n"] for c in chapters)
    if total != len(flat_array):
        return "failed", {"text": text_id, "reason": f"sum(n)={total} != len(flat array)={len(flat_array)}"}
    # cross-check first sentence of each chapter against flat array by IAST text.
    # gita_reader.json 'iast' should equal flat_array[s]['t'].
    for c in chapters:
        idx = c["s"]
        expected = flat_array[idx].get("t")
        got = gita[idx].get("iast")
        if expected != got:
            return "failed", {
                "text": text_id,
                "reason": f"first-sentence mismatch at {c['l']!r} (s={idx}): flat={expected!r} vs gita_reader={got!r}",
            }

    return "emitted", {"text": text_id, "chapters": chapters}


def process_nala():
    text_id = "Nala"
    flat_array = load_flat_array(text_id)
    if flat_array is None:
        return "failed", {"text": text_id, "reason": f"missing data/{text_id}.json"}
    if not os.path.isfile(NALA_READER_PATH):
        return "failed", {"text": text_id, "reason": "missing sanskrit-nala-reader/data/nala_reader.json"}
    with open(NALA_READER_PATH, encoding="utf-8") as fh:
        nala = json.load(fh)
    if len(nala) != len(flat_array):
        return "failed", {
            "text": text_id,
            "reason": f"length mismatch: nala_reader.json={len(nala)} vs data/{text_id}.json={len(flat_array)}",
        }

    chapters = []
    cur_ch = None
    cur_start = 0
    cur_count = 0
    for i, item in enumerate(nala):
        ch = item.get("ch")
        if ch is None:
            return "failed", {"text": text_id, "reason": f"nala_reader.json item {i} missing 'ch' field"}
        if cur_ch is None:
            cur_ch = ch
            cur_start = i
            cur_count = 1
        elif ch == cur_ch:
            cur_count += 1
        else:
            chapters.append({"l": f"MBh, 3, {cur_ch}", "s": cur_start, "n": cur_count})
            cur_ch = ch
            cur_start = i
            cur_count = 1
    if cur_ch is not None:
        chapters.append({"l": f"MBh, 3, {cur_ch}", "s": cur_start, "n": cur_count})

    if len(chapters) < 2:
        return "single", {"text": text_id, "n_dcs": len(nala), "n_flat": len(flat_array)}

    total = sum(c["n"] for c in chapters)
    if total != len(flat_array):
        return "failed", {"text": text_id, "reason": f"sum(n)={total} != len(flat array)={len(flat_array)}"}
    for c in chapters:
        idx = c["s"]
        expected = flat_array[idx].get("t")
        got = nala[idx].get("iast")
        if expected != got:
            return "failed", {
                "text": text_id,
                "reason": f"first-sentence mismatch at {c['l']!r} (s={idx}): flat={expected!r} vs nala_reader={got!r}",
            }

    return "emitted", {"text": text_id, "chapters": chapters}


def main():
    with open(CATALOG_PATH, encoding="utf-8") as fh:
        catalog = json.load(fh)

    emitted = []       # list of (text_id, n_chapters)
    single = []        # list of text_id
    failed = []        # list of {"text","reason"}

    nch_map = {}        # text_id -> chapter count, for catalog patch

    for entry in catalog:
        text_id = entry["id"]
        if text_id == "Bhagavadgītā":
            status, payload = process_bhagavadgita()
        elif text_id == "Nala":
            status, payload = process_nala()
        else:
            status, payload = process_dcs_text(text_id)

        if status == "emitted":
            chapters = payload["chapters"]
            out_path = os.path.join(DATA_DIR, f"{text_id}.chapters.json")
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(chapters, fh, ensure_ascii=False, separators=(",", ":"))
            nch_map[text_id] = len(chapters)
            emitted.append((text_id, len(chapters)))
        elif status == "single":
            single.append(text_id)
        else:
            failed.append(payload)

    # Update catalog.json in place: add "nch" to emitted entries, drop stale
    # "nch" from entries that no longer qualify, preserve all else and entry
    # order.
    for entry in catalog:
        text_id = entry["id"]
        if text_id in nch_map:
            entry["nch"] = nch_map[text_id]
        elif "nch" in entry:
            del entry["nch"]

    with open(CATALOG_PATH, "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, separators=(",", ":"))

    # Remove stale *.chapters.json files for texts that did not qualify this run.
    qualifying_ids = set(nch_map.keys())
    removed_stale = []
    for path in glob.glob(os.path.join(DATA_DIR, "*.chapters.json")):
        base = os.path.basename(path)[: -len(".chapters.json")]
        if base not in qualifying_ids:
            os.remove(path)
            removed_stale.append(base)

    # ---- Summary ----
    print(f"=== Chapter index build complete ===")
    print(f"catalog texts processed: {len(catalog)}")
    print(f"emitted (>=2 chapters, verified): {len(emitted)}")
    print(f"single-chapter (no file needed): {len(single)}")
    print(f"failed (skipped): {len(failed)}")
    if removed_stale:
        print(f"removed stale chapter files: {removed_stale}")
    print()

    if failed:
        print("--- failures ---")
        for f in failed:
            print(f"  {f['text']}: {f['reason']}")
        print()

    print("--- sample entries ---")
    for sample_id in ["Mahābhārata", "Ṛgveda", "Bhagavadgītā"]:
        match = [c for t, c in emitted if t == sample_id]
        if not match:
            print(f"  {sample_id}: NOT EMITTED")
            continue
        path = os.path.join(DATA_DIR, f"{sample_id}.chapters.json")
        with open(path, encoding="utf-8") as fh:
            chs = json.load(fh)
        print(f"  {sample_id}: {len(chs)} chapters, first 3:")
        for c in chs[:3]:
            print(f"    {c}")

    return {
        "emitted": len(emitted),
        "single": len(single),
        "failed": failed,
    }


if __name__ == "__main__":
    main()
