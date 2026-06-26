#!/usr/bin/env python3
"""烤製「薄伽梵歌 a 詞幹名詞」操練集（MVP）。

從 gita_reader.json 取 a 詞幹陽/中性名詞 → 用 heritage_grammar 生成整套範式 →
附 Gītā 內的眞實出現（連音前形 f + 詩節）+ 短釋義 → 輸出靜態 JSON。

從 corpus-site 根目錄運行：  ./.venv/bin/python scripts/build_drill_sets.py
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 把 corpus-site/ 放上 sys.path
from app import sanskrit as s
from app import config

READER = Path(__file__).resolve().parent.parent / "static" / "reader"
GITA = READER / "gita_reader.json"
OUT_DIR = READER / "drill"
OUT = OUT_DIR / "gita_a_stems.json"
TOP_N = 40

CASE_UD = {"Nom": "Nominative", "Acc": "Accusative", "Ins": "Instrumental",
           "Dat": "Dative", "Abl": "Ablative", "Gen": "Genitive",
           "Loc": "Locative", "Voc": "Vocative"}
NUM_UD = {"Sing": "Singular", "Dual": "Dual", "Plur": "Plural"}
GEN_UD = {"Masc": "Mas", "Neut": "Neu"}        # MVP：只 a 詞幹陽/中性
# 代詞/特殊詞變格不規則，初級 a 詞幹課先排除
PRONOUN_STOP = {"ka", "tad", "etad", "idam", "adas", "sarva", "yad",
                "ima", "ena", "sva", "eka", "anya", "para"}


def parse_morph(m):
    d = {}
    for kv in (m or "").split("|"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            d[k] = v
    return d


def short_gloss(lemma, conn):
    for dct in ("macdonell_practical_1893", "apte_practical_1957", "monier_williams_1899"):
        row = conn.execute(
            "SELECT body FROM entries WHERE canonical_key=? AND dict=? LIMIT 1",
            (lemma, dct)).fetchone()
        if row and row[0]:
            txt = re.sub(r"<[^>]+>", " ", row[0])
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt:
                return txt[:140]
    return ""


def main():
    verses = json.loads(GITA.read_text("utf-8"))
    acc = {}   # (lemma, gender_heritage) -> {freq, ex:{(case,num):example}}
    for vv in verses:
        ref, iast = vv.get("ref"), vv.get("iast", "")
        for w in vv.get("an", []):
            l = unicodedata.normalize("NFC", w.get("l", "")).strip()
            md = parse_morph(w.get("m", ""))
            g, c, n = md.get("Gender"), md.get("Case"), md.get("Number")
            if "VerbForm" in md:                       # 跳過分詞
                continue
            if g not in GEN_UD or c not in CASE_UD or n not in NUM_UD:
                continue
            if not l or not l.endswith("a") or l.endswith("ā"):
                continue
            if l in PRONOUN_STOP:
                continue
            key = (l, GEN_UD[g])
            rec = acc.setdefault(key, {"freq": 0, "ex": {}})
            rec["freq"] += 1
            cell = (CASE_UD[c], NUM_UD[n])
            rec["ex"].setdefault(cell, {
                "case": CASE_UD[c], "number": NUM_UD[n],
                "form": w.get("f", "").rstrip("-"), "ref": ref, "iast": iast,
            })

    hg = s._ro(config.HERITAGE_GRAMMAR_DB)
    dd = s._ro(config.DICT_SQLITE)
    items, skipped = [], []
    try:
        for (lemma, gh), rec in acc.items():
            stem_vh = s.iast_to_vh(lemma)
            rows = hg.execute(
                "SELECT case_, number, form FROM declension WHERE stem=? AND gender=?",
                (stem_vh, gh)).fetchall()
            para = {f"{c}|{n}": f for c, n, f in rows}
            if not para:
                skipped.append(lemma)
                continue
            examples = [e for cell, e in rec["ex"].items()
                        if f"{e['case']}|{e['number']}" in para]
            items.append({
                "lemma": lemma, "stem": stem_vh, "gender": gh,
                "gloss": short_gloss(lemma, dd), "freq": rec["freq"],
                "paradigm": para, "examples": examples,
            })
    finally:
        hg.close()
        dd.close()

    items.sort(key=lambda it: -it["freq"])
    items = items[:TOP_N]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "id": "gita-a-stems", "source": "Bhagavadgītā",
        "desc": f"a 詞幹陽/中性名詞，按 Gītā 出現頻率取前 {TOP_N}",
        "count": len(items), "items": items,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"候選 (lemma,gender): {len(acc)}；有範式: {len(acc) - len(skipped)}；"
          f"heritage 無範式跳過: {len(skipped)}")
    print(f"輸出前 {len(items)} 條 → {OUT}")
    print("前 12:", ", ".join(f"{it['lemma']}({it['gender']},×{it['freq']})" for it in items[:12]))
    sample = next((it for it in items if it["lemma"] == "dharma"), None)
    if sample:
        print(f"樣例 dharma：{len(sample['paradigm'])} 格位，"
              f"Nom.Sg={sample['paradigm'].get('Nominative|Singular')}，"
              f"例句數={len(sample['examples'])}")


if __name__ == "__main__":
    main()
