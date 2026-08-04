"""建置 Kale 梵語語法泰譯內容 → kosa 閱讀器數據的索引（全書庫版）。

把 content/kale/ 下 184 個語法點跟閱讀器數據 static/reader/data/<書名>.json
做匹配，每本書產出一個 <書名>.grammar.json，外加全站共用的
static/reader/data/kale_grammar_points.json（語法點展示內容）。

用法：
    python3 scripts/build_kale_grammar_index.py                # 全書庫（catalog.json）
    python3 scripts/build_kale_grammar_index.py --text Nala    # 指定書（可重複）
    python3 scripts/build_kale_grammar_index.py --points-only  # 只重出語法點內容
    python3 scripts/build_kale_grammar_index.py --report-only  # 只算統計不寫檔

分兩層偵測：

- 層 1（連音）：詞界連音在 reader 的 token 特徵 `m` 裏完全沒有標注，
  只能靠「未連音的 f 陣列」與「連音後的 t 行文」兩相比對反推。
  規則表與對齊驅動邏輯搬自 kale-thai/sandhi_detect.py（已驗證）。

- 層 2（形態標注 + 詞幹推導 + 詞元閉類）：讀 content/kale/tag_mapping.json
  的 matchers，對每個詞的 UD 特徵串 `m`／詞元 `l` 做比對。

⚠ 兩種閱讀器數據形狀（260804 全書庫化時查出，這是原版只能跑薄伽梵歌的眞正原因）

    形狀 A（只有薄伽梵歌）：w 陣列是扁平詞表，複合詞成分以尾部連字符
        標記（"dharma-"），沒有整形行。
    形狀 B（其餘 271 本）：w 陣列是兩層結構——先一個「整形行」
        （l="_"、m=""、f=連音後的正字法整詞，如 "tathaiva"），
        緊接着才是它的成分行（"tathā"、"eva"）；複合詞成分只靠
        m 裏的 Case=Cpd 標記，不帶連字符。

    原腳本把整形行也當成一個詞去跟句面對齊，於是第一個整形行就撞牆。
    這不是「規則不適用於別的書」，是數據形狀沒被處理——修法就是層 1
    跳過 l 為 "" / "_" 的行（wi 仍照原始 w 索引記，前端才對得上）。
    實測：MMK 20.7% → 95.9%、Kathāsaritsāgara 8.4% → 95.8%。

輸出格式（260804 起改用緊湊編碼，見 read.html 的 grammarIdsAt）：

    {"_meta": {...},
     "legend": ["point.id", ...],        # 點 id 表
     "sets":   [[0,1], [2,3,7], ...],    # 去重後的點集合，值為 legend 下標
     "index":  {"3": [0,-1,-1,4], ...}}  # 每偈一個陣列，值為 sets 下標，-1 = 無

    舊版逐詞重複整串點 id，薄伽梵歌 700 偈就 1.3MB；全書庫 673 萬詞
    照舊版算約 950MB，不可能上線。緊湊編碼後全庫約 30MB。
    read.html 兩種格式都吃（沒有 legend 就當舊格式），故前後端可分開部署。
"""
import argparse
import json
import re
import sys
import unicodedata as ud
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content/kale"
DATA_DIR = ROOT / "static/reader/data"
CATALOG_PATH = DATA_DIR / "catalog.json"
OUT_POINTS = DATA_DIR / "kale_grammar_points.json"

CHAPTERS = ["sandhi", "samasa", "verbs", "declension", "syntax", "derivation", "misc"]

# 連音層的品質閘：某本書對齊率低於此值就整本停用層 1，只出層 2。
# 對齊失敗多半意味着該書的 f 欄不是眞・未連音形（DCS 有時給規範化的異體
# 形，如 Nala 的 mūrdhani/句面 mūrdhni、Yogasūtra 的 khyātyāḥ/句面 khyāteḥ），
# 這種書再硬跑，剩下的「命中」有多少是碰巧撞上的無從判斷 —— 寧可不給。
SANDHI_MIN_ALIGN = 0.85

# ============================================================
# 層 1：連音偵測
# ============================================================

VOWELS = ["ai", "au", "ā", "ī", "ū", "ṝ", "ḹ", "ṛ", "ḷ", "a", "i", "u", "e", "o"]
CONSONANTS = ["kh", "gh", "ch", "jh", "ṭh", "ḍh", "th", "dh", "ph", "bh",
              "k", "g", "ṅ", "c", "j", "ñ", "ṭ", "ḍ", "ṇ", "t", "d", "n",
              "p", "b", "m", "y", "r", "l", "v", "ś", "ṣ", "s", "h"]
MARKS = ["ḥ", "ṃ", "ṁ"]
GRAPHEMES = sorted(VOWELS + CONSONANTS + MARKS, key=len, reverse=True)

VOWEL_SET = set(VOWELS)
A_KIND = {"a", "ā"}
VOICED = {"g", "gh", "j", "jh", "ḍ", "ḍh", "d", "dh", "b", "bh",
          "ṅ", "ñ", "ṇ", "n", "m", "y", "r", "l", "v", "h"}
VOICELESS_STOP = {"k", "kh", "c", "ch", "ṭ", "ṭh", "t", "th", "p", "ph"}
SIBILANT = {"ś", "ṣ", "s"}
NASAL = {"ṅ", "ñ", "ṇ", "n", "m"}
PALATAL = {"c", "ch", "j", "jh", "ñ", "ś"}
RETROFLEX = {"ṭ", "ṭh", "ḍ", "ḍh", "ṇ", "ṣ"}
AVAGRAHA = {"'", "’", "ʼ"}
LENGTHEN = {"a": "ā", "i": "ī", "u": "ū", "ṛ": "ṝ"}


def graphemes(s):
    out, i = [], 0
    while i < len(s):
        for g in GRAPHEMES:
            if s.startswith(g, i):
                out.append(g)
                i += len(g)
                break
        else:
            out.append(s[i])
            i += 1
    return out


def is_vowel(g):
    return g in VOWEL_SET


GUNA = {("a", "i"): "e", ("a", "ī"): "e", ("ā", "i"): "e", ("ā", "ī"): "e",
        ("a", "u"): "o", ("a", "ū"): "o", ("ā", "u"): "o", ("ā", "ū"): "o",
        ("a", "ṛ"): "ar", ("a", "ṝ"): "ar", ("ā", "ṛ"): "ar", ("ā", "ṝ"): "ar"}
VRDDHI = {("a", "e"): "ai", ("a", "ai"): "ai", ("ā", "e"): "ai", ("ā", "ai"): "ai",
          ("a", "o"): "au", ("a", "au"): "au", ("ā", "o"): "au", ("ā", "au"): "au"}
SAVARNA = {("a", "a"): "ā", ("a", "ā"): "ā", ("ā", "a"): "ā", ("ā", "ā"): "ā",
           ("i", "i"): "ī", ("i", "ī"): "ī", ("ī", "i"): "ī", ("ī", "ī"): "ī",
           ("u", "u"): "ū", ("u", "ū"): "ū", ("ū", "u"): "ū", ("ū", "ū"): "ū",
           ("ṛ", "ṛ"): "ṝ"}
YAN = {"i": "y", "ī": "y", "u": "v", "ū": "v", "ṛ": "r", "ṝ": "r", "ḷ": "l"}
AYAV = {"e": "ay", "o": "av", "ai": "āy", "au": "āv"}
ELIDE_DIPHTHONG = {"e": "a", "ai": "ā", "o": "a", "au": "ā"}
PALATAL_OF = {"t": "c", "d": "c", "n": "ñ"}
PALATAL_VOICED_OF = {"t": "j", "d": "j", "n": "ñ"}
RETROFLEX_OF = {"t": "ṭ", "d": "ṭ", "n": "ṇ"}
RETROFLEX_VOICED_OF = {"t": "ḍ", "d": "ḍ", "n": "ṇ"}
VOICE_STOP = {"k": "g", "c": "j", "ṭ": "ḍ", "t": "d", "p": "b"}
UNVOICE_STOP = {"g": "k", "j": "c", "ḍ": "ṭ", "d": "t", "b": "p"}
STOP_TO_NASAL = {"k": "ṅ", "g": "ṅ", "c": "ñ", "j": "ñ", "ṭ": "ṇ", "ḍ": "ṇ",
                 "t": "n", "d": "n", "p": "m", "b": "m", "ṣ": "ṇ", "ś": "ṅ"}
ASPIRATE = {"g": "gh", "j": "jh", "ḍ": "ḍh", "d": "dh", "b": "bh"}
N_SIBILANT_INSERT = {"c": "ṃś", "ch": "ṃś", "ṭ": "ṃṣ", "ṭh": "ṃṣ",
                     "t": "ṃs", "th": "ṃs"}
VOICED_PALATAL = {"j", "jh"}
VOICED_RETROFLEX = {"ḍ", "ḍh"}
# 詞尾腭音／噝音在濁音、元音前的實際落點（jhal 化）。原表只有 →k 一路，
# 遇到 hiraṇyanirṇij + ayo → nirṇig 這類就撞牆。
FINAL_PALATAL_VOICED = {"j": "g", "c": "g", "ś": "g", "ṣ": "ḍ", "h": "g"}

SAH_ESAH = {"saḥ", "eṣaḥ", "syaḥ"}


def candidate_rules(a_last, a_prev, b_first, a_tok=""):
    """枚舉可能的規則。a_prev 是 A 倒數第二個字位（視沙格規則需要）。"""
    out = []

    if a_tok in SAH_ESAH and not is_vowel(b_first) and b_first not in ("k", "kh"):
        out.append(("a_only", 1, "", "sandhi.visarga.saḥ_eṣaḥ",
                    "§50 saḥ/eṣaḥ 輔音前視沙格脫落"))

    if is_vowel(a_last) and is_vowel(b_first):
        k = (a_last, b_first)
        if k in SAVARNA:
            out.append(("fuse", 1, SAVARNA[k], "sandhi.svara.similar", "savarṇa dīrgha"))
        if k in GUNA:
            out.append(("fuse", 1, GUNA[k], "sandhi.svara.guna", "guṇa"))
        if k in VRDDHI:
            out.append(("fuse", 1, VRDDHI[k], "sandhi.svara.vrddhi", "vṛddhi"))
        if a_last in YAN and a_last != b_first:
            out.append(("fuse", 1, YAN[a_last] + b_first,
                        "sandhi.svara.semivowel", "yaṇ（半元音）"))
        if a_last in YAN:
            out.append(("a_only", 1, YAN[a_last],
                        "sandhi.svara.semivowel", "yaṇ（半元音，分寫）"))
        if a_last in AYAV:
            if b_first == "a":
                for av in ("'", "’"):
                    out.append(("fuse", 1, a_last + av,
                                "sandhi.svara.avagraha", "avagraha（a 脫落）"))
                    out.append(("fuse", 1, a_last + " " + av,
                                "sandhi.svara.avagraha", "avagraha（a 脫落，分寫）"))
            out.append(("fuse", 1, AYAV[a_last] + b_first,
                        "sandhi.svara.ayavayav", "ayavāyāv"))
            out.append(("a_only", 1, AYAV[a_last],
                        "sandhi.svara.ayavayav", "ayavāyāv（分寫）"))
            out.append(("a_only", 1, ELIDE_DIPHTHONG[a_last],
                        "sandhi.svara.optional_hiatus", "§24a 省略 y/v，留 hiatus"))
        out.append(("a_only", 1, a_last,
                    "sandhi.svara.pragryhya", "未連音（pragṛhya/選擇性）"))

    elif a_last in ("ḥ", "s"):
        if a_last == "s":
            out.append(("a_only", 1, "ḥ",
                        "sandhi.visarga.formation", "§45 詞尾 s → 視沙格"))
        if a_prev == "a":
            if b_first == "a":
                chain = ["sandhi.visarga.aḥ_before_voiced", "sandhi.svara.avagraha"]
                for av in ("'", "’"):
                    out.append(("fuse", 2, "o" + av, chain, "aḥ + a → o’"))
                    out.append(("fuse", 2, "o " + av, chain, "aḥ + a → o’（分寫）"))
            if b_first in VOICED:
                out.append(("a_only", 2, "o",
                            "sandhi.visarga.aḥ_before_voiced", "aḥ + 濁音 → o"))
            if is_vowel(b_first) and b_first != "a":
                out.append(("a_only", 1, "",
                            "sandhi.visarga.aḥ_before_other_vowel",
                            "aḥ + 非a元音 → 視沙格脫落"))
        elif a_prev == "ā":
            if b_first in VOICED or is_vowel(b_first):
                out.append(("a_only", 1, "",
                            "sandhi.visarga.āḥ_before_voiced",
                            "āḥ + 濁音/元音 → 視沙格脫落"))
        else:
            if b_first in VOICED or is_vowel(b_first):
                out.append(("a_only", 1, "r",
                            "sandhi.visarga.other_vowel_before_voiced", "非a元音 + ḥ → r"))
        # r- 前：視沙格先變 r，兩個 r 相遇則前 r 脫落、前面的短元音補長
        # （§45 注；guṇair iṣṭaiḥ rūpavān → ...iṣṭai rūpavān）
        if b_first == "r":
            out.append(("a_only", 1, "",
                        "sandhi.visarga.other_vowel_before_voiced",
                        "ḥ → r，r 前 r 脫落"))
            if a_prev in LENGTHEN:
                out.append(("a_only", 2, LENGTHEN[a_prev],
                            "sandhi.visarga.other_vowel_before_voiced",
                            "ḥ → r，r 前 r 脫落並補長前元音"))
        if b_first in VOICELESS_STOP:
            if b_first in PALATAL:
                out.append(("a_only", 1, "ś", "sandhi.hal.dental_to_class", "ḥ → ś（腭音前）"))
            elif b_first in RETROFLEX:
                out.append(("a_only", 1, "ṣ", "sandhi.hal.dental_to_class", "ḥ → ṣ（捲舌前）"))
            elif b_first in {"t", "th"}:
                out.append(("a_only", 1, "s", "sandhi.hal.dental_to_class", "ḥ → s（齒音前）"))
            out.append(("a_only", 1, "ḥ",
                        "sandhi.visarga.before_voiceless", "ḥ 於清音前不變"))
        if b_first in SIBILANT:
            out.append(("a_only", 1, b_first,
                        "sandhi.visarga.before_voiceless", "ḥ 同化為後接噝音"))
            out.append(("a_only", 1, "ḥ",
                        "sandhi.visarga.before_voiceless", "ḥ 於噝音前不變"))

    else:
        if a_last == "m":
            out.append(("a_only", 1, "ṃ", "sandhi.hal.final_m", "詞尾 m → 隨鼻音"))
            out.append(("a_only", 1, "ṁ", "sandhi.hal.final_m", "詞尾 m → 隨鼻音（異寫）"))
            if b_first in NASAL:
                out.append(("a_only", 1, b_first,
                            "sandhi.hal.final_m", "詞尾 m 同化為後接鼻音"))
            if b_first in STOP_TO_NASAL:
                out.append(("a_only", 1, STOP_TO_NASAL[b_first],
                            "sandhi.hal.anusvara_to_class_nasal",
                            "隨鼻音 → 後接塞音的同類鼻音"))

        if a_last in PALATAL_OF:
            if b_first in PALATAL:
                sub = (PALATAL_VOICED_OF if b_first in VOICED_PALATAL else PALATAL_OF)[a_last]
                if b_first == "ś":
                    out.append(("fuse", 1, sub + " ch",
                                "sandhi.hal.ś_assimilation", "ś → ch（隨前塞音）"))
                    out.append(("fuse", 1, sub + "ch",
                                "sandhi.hal.ś_assimilation", "ś → ch（連寫）"))
                out.append(("a_only", 1, sub,
                            "sandhi.hal.dental_to_class", "齒音 → 腭音"))
            if b_first in RETROFLEX:
                sub = (RETROFLEX_VOICED_OF if b_first in VOICED_RETROFLEX
                       else RETROFLEX_OF)[a_last]
                out.append(("a_only", 1, sub,
                            "sandhi.hal.dental_to_class", "齒音 → 捲舌音"))
            if b_first == "l":
                out.append(("a_only", 1, "l" if a_last != "n" else "ṃl",
                            "sandhi.hal.dental_before_l", "齒音 → l"))

        if a_last in ("n", "ṅ", "ṇ") and a_prev in ("a", "i", "u", "ṛ") and is_vowel(b_first):
            out.append(("a_only", 1, a_last * 2,
                        "sandhi.hal.short_vowel_doubling", "§39(2) 短元音後鼻音加倍"))

        if a_last == "ś":
            out.append(("a_only", 1, "k",
                        "sandhi.hal.final_stop_simplification", "詞尾 ś → k"))
        if a_last in ("c", "j"):
            out.append(("a_only", 1, "k",
                        "sandhi.hal.final_stop_simplification", "詞尾腭音 → k"))
        if a_last in FINAL_PALATAL_VOICED and (b_first in VOICED or is_vowel(b_first)):
            out.append(("a_only", 1, FINAL_PALATAL_VOICED[a_last],
                        "sandhi.hal.final_stop_simplification",
                        "詞尾腭音/噝音 → 同類濁塞音（濁音、元音前）"))

        if a_last == "r":
            if b_first == "r":
                out.append(("a_only", 1, "",
                            "sandhi.visarga.other_vowel_before_voiced", "r 前 r 脫落"))
                if a_prev in LENGTHEN:
                    out.append(("a_only", 2, LENGTHEN[a_prev],
                                "sandhi.visarga.other_vowel_before_voiced",
                                "r 前 r 脫落並補長前元音"))
            if b_first in SIBILANT:
                out.append(("a_only", 1, b_first,
                            "sandhi.visarga.before_voiceless", "詞尾 r 同化為後接噝音"))
            if b_first in VOICELESS_STOP:
                if b_first in PALATAL:
                    out.append(("a_only", 1, "ś",
                                "sandhi.visarga.before_voiceless", "r → ś（腭音前）"))
                elif b_first in RETROFLEX:
                    out.append(("a_only", 1, "ṣ",
                                "sandhi.visarga.before_voiceless", "r → ṣ（捲舌前）"))
                elif b_first in ("t", "th"):
                    out.append(("a_only", 1, "s",
                                "sandhi.visarga.before_voiceless", "r → s（齒音前）"))
                out.append(("a_only", 1, "ḥ",
                            "sandhi.visarga.before_voiceless", "r → 視沙格（清音前）"))
            out.append(("a_only", 1, "ḥ",
                        "sandhi.visarga.formation", "詞尾 r → 視沙格"))

        if a_last == "n" and b_first in N_SIBILANT_INSERT:
            out.append(("a_only", 1, N_SIBILANT_INSERT[b_first],
                        "sandhi.hal.nasal_sibilant_insertion", "§38 n 後插噝音"))

        if a_last in STOP_TO_NASAL and b_first in NASAL:
            out.append(("a_only", 1, STOP_TO_NASAL[a_last],
                        "sandhi.hal.final_stop_to_nasal", "塞音 → 同類鼻音"))
            if a_last in ("c", "j"):
                out.append(("a_only", 1, "ṅ",
                            "sandhi.hal.final_stop_to_nasal", "詞尾腭音 → ṅ（鼻音前）"))

        if a_last in VOICE_STOP and (b_first in VOICED or is_vowel(b_first)):
            v = VOICE_STOP[a_last]
            if b_first == "h":
                out.append(("fuse", 1, v + " " + ASPIRATE[v],
                            "sandhi.hal.h_after_stop", "h → 同類濁送氣（分寫）"))
                out.append(("fuse", 1, v + ASPIRATE[v],
                            "sandhi.hal.h_after_stop", "h → 同類濁送氣（連寫）"))
            out.append(("a_only", 1, v,
                        "sandhi.hal.final_stop_simplification", "清塞音 → 濁（濁音前）"))
        if a_last in UNVOICE_STOP and (b_first in VOICELESS_STOP or b_first in SIBILANT):
            out.append(("a_only", 1, UNVOICE_STOP[a_last],
                        "sandhi.hal.final_stop_simplification", "濁塞音 → 清（清音前）"))
        # 兜底放最後：句中頓（丹達）前的詞尾清化。正規化把 / 併成空白，
        # 對齊器看不到停頓，只能讓這條當最後候選（dharmavid / mahiṣyā → dharmavit）
        if a_last in UNVOICE_STOP:
            out.append(("a_only", 1, UNVOICE_STOP[a_last],
                        "sandhi.hal.final_stop_simplification",
                        "詞尾濁塞音 → 清（停頓前/句面拼寫）"))
    return out


def normalize_text(s):
    s = ud.normalize("NFC", s)
    s = s.replace("//", " ").replace("/", " ")
    s = s.replace("+", " ")
    s = re.sub(r"[|｜।॥]", " ", s)
    s = re.sub(r"[,;:!?．，、；：！？]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def sandhi_rows(verse):
    """層 1 用的行：丟掉整形行（l 為 ""/"_"），回傳 (tokens, 原始 w 下標)。

    見檔頭「兩種閱讀器數據形狀」。整形行是連音後的正字法整詞，跟其後的
    成分行講的是同一段句面；一起餵進對齊器等於把同一段字符數兩遍。
    """
    toks, idx = [], []
    for i, w in enumerate(verse.get("w") or []):
        lem = w.get("l") or ""
        if lem in ("", "_"):
            continue
        f = w.get("f") or ""
        if not f or f == "_":
            f = lem
        toks.append({"f": f, "m": w.get("m", ""), "l": lem})
        idx.append(i)
    return toks, idx


def restore_avagraha(tok):
    """f 以避諱號開頭（"'nyaḥ"）＝詞首短 a 已脫落；還原成 "anyaḥ"。

    這樣上一個詞的 aḥ + a → o’ 那條鏈式規則才對得上，
    否則 b_first 會是輔音，整偈從這裏斷掉（Yogasūtra/Kathāsaritsāgara 常見）。
    """
    if tok and tok[0] in AVAGRAHA:
        return "a" + tok[1:]
    return tok


def analyze_verse(verse):
    """回傳 (junctions, ok, break_idx)。junctions 的 after 是 sandhi_rows 下標。"""
    rows, _ = sandhi_rows(verse)
    toks_raw = [t["f"] for t in rows]
    feats = [t.get("m", "") for t in rows]
    toks = [restore_avagraha(ud.normalize("NFC", t.rstrip().rstrip("-")))
            for t in toks_raw]
    text = normalize_text(verse.get("t") or "")

    cursor = 0
    skip_head = False
    junctions = []

    for i, tok in enumerate(toks):
        g = graphemes(tok)
        if skip_head:
            g = g[1:]
            skip_head = False
        if not g:
            continue
        body = "".join(g[:-1])
        a_last = g[-1]
        a_prev = g[-2] if len(g) >= 2 else ""
        last_tok = i == len(toks) - 1
        nxt_first = graphemes(toks[i + 1])[0] if not last_tok else None

        def sep_ok(after):
            if after >= len(text):
                return True
            ch = text[after]
            if ch == " ":
                return True
            return nxt_first is not None and text.startswith(nxt_first, after)

        plain = body + a_last
        if text.startswith(plain, cursor):
            after = cursor + len(plain)
            nxt_ch = text[after] if after < len(text) else ""
            probe = after + (1 if nxt_ch == " " else 0)
            nxt_g = graphemes(toks[i + 1]) if not last_tok else []
            b_elided = (not last_tok
                        and probe < len(text)
                        and text[probe] in AVAGRAHA
                        and nxt_g[:1] == ["a"])
            b_cch = (not last_tok
                     and not b_elided
                     and nxt_g[:1] == ["ch"]
                     and text.startswith("cch", probe)
                     and is_vowel(a_last))
            # sep_ok 之外還放行 b_cch/b_elided：ch → cch 使句面在詞界處
            # 多出一個 c，sep_ok 只認「空白或下詞首字位」，會誤判成沒對上
            # （samucchritasita+cchattraḥ）。
            if b_elided or b_cch or sep_ok(after):
                if b_elided:
                    junctions.append({"after": i, "point": "sandhi.svara.avagraha",
                                      "label": "avagraha（後詞首 a 脫落）",
                                      "a": tok, "b": toks[i + 1],
                                      "surface": a_last + " " + text[probe]})
                    cursor = probe + 1
                    skip_head = True
                    continue
                if b_cch:
                    junctions.append({"after": i, "point": "sandhi.hal.cch_insertion",
                                      "label": "§44 詞首 ch → cch（短元音後）",
                                      "a": tok, "b": toks[i + 1],
                                      "surface": a_last + " cch"})
                    cursor = probe + 1
                    continue
                cursor = probe
                if not last_tok:
                    if is_vowel(a_last) and nxt_g[:1] and is_vowel(nxt_g[0]):
                        pid = ("sandhi.svara.pragryhya"
                               if "Number=Dual" in feats[i]
                               else "sandhi.svara.optional_hiatus")
                        lab = ("§26 pragṛhya（雙數詞尾不連音）"
                               if pid.endswith("pragryhya") else "§23 選擇性不連音")
                        junctions.append({"after": i, "point": pid, "points": [pid],
                                          "label": lab, "a": tok, "b": toks[i + 1]})
                    else:
                        junctions.append({"after": i, "point": None,
                                          "label": "無連音", "surface": plain[-2:]})
                continue

        if last_tok:
            break
        hit = None
        for kind, nback, repl, pid, label in candidate_rules(
                a_last, a_prev, nxt_first, tok):
            stem = "".join(g[:-nback]) if nback <= len(g) else None
            if stem is None:
                continue
            pred = stem + repl
            if not text.startswith(pred, cursor):
                continue
            if kind == "fuse":
                hit = (pid, label, len(pred), True)
                break
            if sep_ok(cursor + len(pred)):
                hit = (pid, label, len(pred), False)
                break
        if hit is None:
            return junctions, False, i
        pid, label, plen, consumed = hit
        pts = pid if isinstance(pid, list) else [pid]
        junctions.append({
            "after": i, "point": pts[0], "points": pts, "label": label,
            "a": tok, "b": toks[i + 1],
        })
        cursor += plen
        if not consumed and cursor < len(text) and text[cursor] == " ":
            cursor += 1
        skip_head = consumed
    return junctions, True, None


# ============================================================
# 層 2：形態標注匹配 + 詞幹推導 + 詞元閉類
# ============================================================

STEM_POINTS = {
    "a_mn": ["declension.stems.a_masc_neut"],
    "aa_f": ["declension.stems.a_fem_and_masc_a"],
    "i_u": ["declension.stems.i_u_general"],
    "ii_uu_f": ["declension.stems.fem_i_u_nadi_vadhu"],
    "r_agent": ["declension.stems.r_agent_nouns"],
    "r_kin": ["declension.stems.r_kinship"],
    "r_both": ["declension.stems.r_agent_nouns", "declension.stems.r_kinship"],
    "an": ["declension.stems.an_stem_rajan_naman_atman"],
    "cons": ["declension.stems.consonant_overview"],
}
VOWEL_END = ("ā", "ī", "ū", "ṛ", "a", "i", "u", "e", "o")

# ṛ 幹分兩章（§81 施事名詞、§82 親屬詞）。原版兩章一律同時給，
# 但親屬詞是封閉類，-tṛ 後綴則是能產的施事後綴——分得開就別含糊。
R_KINSHIP = {"pitṛ", "mātṛ", "bhrātṛ", "duhitṛ", "svasṛ", "naptṛ", "jāmātṛ",
             "devṛ", "nanāndṛ", "yātṛ", "tvaṣṭṛ"}
# 真・不規則詞幹（各自有專章），詞元閉類直判
LEMMA_STEM_POINTS = {
    "sakhi": ["declension.stems.i_irregular_sakhi"],
    "dhī": ["declension.stems.root_nouns_i_u"],
    "bhrū": ["declension.stems.root_nouns_i_u"],
}


def stem_type(lemma, gender):
    if not lemma:
        return None
    if lemma.endswith("an") and len(lemma) > 2:
        return "an"
    if lemma.endswith("ṛ"):
        if lemma in R_KINSHIP:
            return "r_kin"
        if lemma.endswith("tṛ"):
            return "r_agent"
        return "r_both"
    if lemma.endswith("ā"):
        return "aa_f" if gender == "Fem" else "a_mn"
    if lemma.endswith("ī") or lemma.endswith("ū"):
        return "ii_uu_f" if gender == "Fem" else "i_u"
    if lemma.endswith("i") or lemma.endswith("u"):
        return "i_u"
    if lemma.endswith("a"):
        return "a_mn" if gender in ("Masc", "Neut", None) else "aa_f"
    if not lemma.endswith(VOWEL_END):
        return "cons"
    return None


def feats_of(m):
    out = {}
    for kv in (m or "").split("|"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k] = v
    return out


REAL_CASES = {"Nom", "Acc", "Ins", "Dat", "Abl", "Gen", "Loc", "Voc"}

# 恆走代詞變格（sarvanāma）或數詞專章的詞元：一律不套普通名詞的幹型推導。
# ⚠ 疑問代詞的 DCS 詞元是 **ka** 不是 kim（kim 另有其詞，作不變詞用）。
#   tag_mapping.json 原本只列 kim，於是 kasya/kasmai/kasmāt 這些眞・代詞
#   變格形一個都沒匹配到，反而被判成「a 幹陽性」——正好判反。
ALWAYS_PRONOMINAL = {
    "mad", "tvad", "asmad", "yuṣmad", "tad", "etad", "idam", "adas",
    "yad", "ka", "kim", "kaścit", "kaścana", "kaccit", "bhavat",
    "sarva", "sva", "anya", "para", "ubha", "ubhaya", "eka",
    "itara", "katara", "katama", "anyatara", "viśva",
    "dvi", "tri", "catur", "pañcan", "ṣaṣ", "saptan", "aṣṭan", "navan",
    "daśan",
}
# 「意義而定」的一批（Kale §147-§153）：作方位/次序義時走代詞變格，
# 作普通形容詞時照 a 幹變。兩種都可能，故兩條注釋都給——語法點本身
# 標題就寫明 "Meaning-dependent Declension"，正是講這個歧義。
OPTIONALLY_PRONOMINAL = {
    "pūrva", "apara", "adhara", "uttara", "dakṣiṇa", "antara",
}
PRONOMINAL_LEMMAS = ALWAYS_PRONOMINAL

# 化石格形副詞（§372-§373）：-tas / -tra / -dā / -thā / -dhā 後綴。
# 只在該詞完全沒有形態標註時觸發（眞・不變詞），故 mitra/kathā 這類
# 名詞不會被掃進來——kathā 偶有漏標，單獨列入排除。
FOSSIL_ADVERB_SUFFIXES = ("tas", "tra", "dā", "thā", "dhā")
FOSSIL_ADVERB_DENY = {"kathā"}

# 詞元閉類 → 語法點。全是 Kale 明確列舉的封閉小類，逐條核過內容才加。
# 只在該詞「沒有格位標註」（眞・不變詞）時觸發，避免把同形的名詞掃進來。
INDECL_LEMMA_POINTS = {
    "na": ["indeclinables.negation_na_ma"],
    "mā": ["indeclinables.negation_na_ma", "indeclinables.na_vs_ma_aorist"],
    "ca": ["indeclinables.ca_postposition", "indeclinables.focus_and_connective_particles"],
    "vā": ["indeclinables.tu_hi_va_kila_postposition",
           "indeclinables.focus_and_connective_particles"],
    "tu": ["indeclinables.tu_hi_va_kila_postposition"],
    "hi": ["indeclinables.tu_hi_va_kila_postposition"],
    "kila": ["indeclinables.tu_hi_va_kila_postposition", "indeclinables.mood_particles"],
    "eva": ["indeclinables.focus_and_connective_particles"],
    "api": ["indeclinables.focus_and_connective_particles"],
    "iti": ["indeclinables.iti_quotation_marker"],
    "atha": ["indeclinables.atha_multiple_senses"],
    "iva": ["indeclinables.comparison_iva_yatha"],
    "yathā": ["indeclinables.comparison_iva_yatha"],
    "yadi": ["indeclinables.yadi_cet_conditional",
             "indeclinables.conditional_and_temporal_conjunctions"],
    "ced": ["indeclinables.yadi_cet_conditional",
            "indeclinables.conditional_and_temporal_conjunctions"],
    "cet": ["indeclinables.yadi_cet_conditional",
            "indeclinables.conditional_and_temporal_conjunctions"],
    "tarhi": ["indeclinables.conditional_and_temporal_conjunctions"],
    "khalu": ["indeclinables.mood_particles"],
    "nu": ["indeclinables.mood_particles"],
    "vai": ["indeclinables.mood_particles"],
    "ha": ["indeclinables.mood_particles"],
    "sma": ["indeclinables.mood_particles"],
    "aho": ["indeclinables.interjections"],
    "hanta": ["indeclinables.interjections"],
    "bho": ["indeclinables.interjections"],
    "he": ["indeclinables.interjections"],
    "svayam": ["pronouns.atman_svayam_reflexive"],
}
# a/an 私有前綴（DCS 單列成詞元 a/an、無形態標註）→ 南・複合詞
NAN_PREFIX = {"a", "an"}


def morph_points(tok, is_last):
    """單一 token → 語法點列表（層 2 全部規則）。"""
    f = feats_of(tok.get("m"))
    lem = tok.get("l") or ""
    case = f.get("Case")
    real_case = case in REAL_CASES
    pts = []

    # --- 名詞性：格位總覽 ---
    if real_case:
        pts += ["declension.pratipadika_subanta", "declension.gender_number_case"]
        if case == "Voc":
            pts.append("declension.neuter_and_vocative_shortcuts")
    if case == "Cpd":
        pts += ["samasa.definition", "samasa.dissolution"]

    # --- 動詞形態 ---
    tense, mood, vf = f.get("Tense"), f.get("Mood"), f.get("VerbForm")
    finite = (tense or mood) and vf in (None, "Fin")
    if finite:
        pts.append("verb.overview.lakara_system")
    if tense == "Pres" and mood == "Ind":
        pts.append("verb.present.lat_formation")
    if tense == "Impf":
        pts.append("verb.present.lan_imperfect")
    if mood == "Imp":
        pts.append("verb.present.lot_imperative")
    if mood == "Opt":
        pts.append("verb.present.lin_potential")
    if mood == "Jus":
        pts.append("verb.past.lun_aorist")
    if mood == "Cond":
        pts.append("verb.past.lrn_conditional")
    if tense == "Fut":
        pts.append("verb.past.lrt_simple_future")
    if tense == "Past":
        pts += ["verb.past.lit_perfect", "verb.past.lun_aorist"]
    if f.get("Formation") == "peri":
        pts.append("verb.past.lut_periphrastic_future")
    if f.get("Voice") == "Pass":
        pts.append("verb.derived.passive")

    # --- 分詞／不定式 ---
    # tag_mapping.json 的 participle-ambiguous 註記說 VerbForm=Part 分不出
    # 現在分詞與過去被動分詞，只能兩條都給——實測那條註記過時了：Tense 欄
    # 就是判準。全庫抽樣中 Tense 缺席的 Part 一律是 -ta/-na 過去被動分詞
    # （utpannā/upapannaḥ/samavetāḥ），Tense=Pres 才是 -at/-ant/-māna
    # （san/viṣīdan/gamyamāna）。故改成二選一，不再兩條齊發。
    if vf == "Part":
        if tense in ("Pres", "Fut"):
            pts.append("verb.participle.present_active")
        else:
            pts.append("verb.participle.past_passive")
        if real_case:
            pts.append("participles.general_agreement")
    elif vf == "Conv":
        pts += ["verb.participle.absolutive", "participles.gerund_connecting_clauses"]
    elif vf == "Gdv":
        pts += ["verb.participle.gerundive", "participles.gerundive_obligation"]
        if real_case:
            pts.append("participles.general_agreement")
    elif vf == "Inf":
        pts.append("verb.participle.infinitive")

    # --- 代詞／數詞：講的是「怎麼變格」，故要求眞有格位（Cpd 不算）---
    if real_case:
        if lem in ("mad", "tvad", "asmad", "yuṣmad"):
            pts.append("declension.pronouns.personal_asmad_yusmad")
        if lem in ("tad", "etad", "idam", "adas"):
            pts.append("declension.pronouns.demonstrative_tad_etad_idam_adas")
        if lem in ("yad", "ka", "kim", "kaścit", "kaścana", "kaccit"):
            pts.append("declension.pronouns.relative_yad_interrogative_kim")
        if lem in ("sarva", "sva", "anya", "para", "ubha", "ubhaya", "eka",
                   "itara", "katara", "katama", "anyatara", "viśva",
                   "ka") or lem in OPTIONALLY_PRONOMINAL:
            pts.append("declension.pronouns.sarvanama_class")
        if lem == "ātman":
            pts += ["declension.pronouns.atman_reflexive",
                    "pronouns.atman_svayam_reflexive"]
        if lem == "bhavat":
            pts.append("pronouns.bhavat_honorific")
        if lem in ("eka", "dvi", "tri", "catur"):
            pts.append("declension.numerals.eka_to_catur")
        if lem in ("pañcan", "ṣaṣ", "saptan", "aṣṭan", "navan", "daśan",
                   "śata", "sahasra"):
            pts.append("declension.numerals.panca_and_higher")
        if lem in ("prathama", "dvitīya", "tṛtīya", "caturtha", "pañcama",
                   "ṣaṣṭha", "saptama", "aṣṭama", "navama", "daśama"):
            pts.append("declension.numerals.ordinals_and_formation")
        pts += LEMMA_STEM_POINTS.get(lem, [])

    # --- 詞幹類型推導 ---
    # 兩道閘，缺一不可：
    # ① 只認眞・格位。Case=Cpd 的成分根本沒變格，給它「a 幹陽/中性怎麼
    #    變格」是張冠李戴（原版在這裏多噴了複合詞成分的量，
    #    薄伽梵歌 7383 次 vs 眞格位 6086 次）。
    # ② 分詞／動名詞一律不推。DCS 給分詞的 l 是**動詞詞根**不是名詞幹
    #    （upapannaḥ 的 l 是 upapad），末音拿來判幹型必錯：upapanna 明明
    #    是 a 幹，卻會判成輔音幹並掛上「輔音幹變格總論」。這類詞已有
    #    分詞條目 + participles.general_agreement，寧可少給也不要給錯。
    # ③ 代詞／數詞不推。它們走 sarvanāma 的代詞變格（tad → tasya/tasmai），
    #    不是普通名詞幹；照末音判會把 tad/etad/idam 判成「輔音幹」、把
    #    dvi 判成「i 幹」——各自都已有專屬條目，不需要也不該再套幹型。
    if (real_case and vf not in ("Part", "Gdv", "Inf", "Conv")
            and lem not in PRONOMINAL_LEMMAS):
        st = stem_type(lem, f.get("Gender"))
        if st:
            pts += STEM_POINTS[st]

    # --- 不變詞閉類 ---
    if not case and not tense and not mood and not vf:
        pts += INDECL_LEMMA_POINTS.get(lem, [])
        if lem in NAN_PREFIX and not is_last:
            pts.append("samasa.nan")
        if (len(lem) >= 4 and lem.endswith(FOSSIL_ADVERB_SUFFIXES)
                and lem not in FOSSIL_ADVERB_DENY):
            pts.append("indeclinables.adverbs_from_case_fossils")

    seen = []
    for p in pts:
        if p not in seen:
            seen.append(p)
    return seen


# ============================================================
# 語法點內容載入
# ============================================================

def load_points_raw():
    points = {}
    for chapter_dir in sorted(CONTENT_DIR.iterdir()):
        if not chapter_dir.is_dir():
            continue
        chapter = chapter_dir.name
        manifest_path = chapter_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for sec in manifest.get("sections", []):
            fpath = chapter_dir / sec["file"]
            data = json.loads(fpath.read_text(encoding="utf-8"))
            for pt in data:
                points[pt["id"]] = (pt, chapter)
    return points


def extract_examples(pt):
    ex = pt.get("examples")
    if isinstance(ex, list) and ex:
        return ex[:3]
    for key in ("cases", "subtypes", "rules"):
        sub = pt.get(key)
        if isinstance(sub, list) and sub:
            first = sub[0]
            if isinstance(first, dict):
                sub_ex = first.get("examples")
                if isinstance(sub_ex, list) and sub_ex:
                    return sub_ex[:3]
    return []


def build_points_summary(points_raw):
    out = {}
    for pid, (pt, chapter) in points_raw.items():
        out[pid] = {
            "title_th": pt.get("title_th", ""),
            "title_en": pt.get("title_en", ""),
            "kale_ref": pt.get("kale_ref", ""),
            "rule_th": pt.get("rule_th", ""),
            # 英文層：閱讀器偏好面板可把語法注釋切成英文（pref.gramLang），
            # 缺英文時前端逐欄回退泰文，故這裏照原樣送出、不在此補洞
            "rule_en": pt.get("rule_en", ""),
            "examples": extract_examples(pt),
            "chapter": chapter,
        }
    return out


# ============================================================
# 單書處理
# ============================================================

def build_one(name, valid_points, write=True):
    """回傳統計 dict；write=True 時寫出 <name>.grammar.json。"""
    path = DATA_DIR / f"{name}.json"
    if not path.exists():
        return {"name": name, "error": "missing .json"}
    verses = json.loads(path.read_text(encoding="utf-8"))

    n_verses = len(verses)
    n_tokens = 0
    n_real_tokens = 0          # 非整形行（前端會顯示語法注釋的行）
    sandhi_hits = Counter()
    point_hits = Counter()
    aligned = 0
    unresolved = []
    per_verse = {}             # vi -> {wi: [pid,...]}

    # ---- 層 1：先全跑一遍，算對齊率 ----
    sandhi_raw = {}
    for vi, v in enumerate(verses):
        rows, idxmap = sandhi_rows(v)
        n_tokens += len(v.get("w") or [])
        n_real_tokens += len(rows)
        if not rows:
            aligned += 1
            continue
        try:
            junctions, ok, brk = analyze_verse(v)
        except Exception:
            junctions, ok, brk = [], False, None
        if ok:
            aligned += 1
        elif len(unresolved) < 10 and brk is not None:
            unresolved.append({
                "vi": vi,
                "a": rows[brk]["f"],
                "b": rows[brk + 1]["f"] if brk + 1 < len(rows) else None,
                "t": (v.get("t") or "")[:70],
            })
        for j in junctions:
            pts = j.get("points") or ([j["point"]] if j.get("point") else [])
            pts = [p for p in pts if p in valid_points]
            if not pts:
                continue
            wi = idxmap[j["after"]]
            sandhi_raw.setdefault(vi, {}).setdefault(wi, [])
            for p in pts:
                if p not in sandhi_raw[vi][wi]:
                    sandhi_raw[vi][wi].append(p)

    align_rate = aligned / n_verses if n_verses else 1.0
    sandhi_on = align_rate >= SANDHI_MIN_ALIGN
    if sandhi_on:
        for vi, wmap in sandhi_raw.items():
            for wi, pts in wmap.items():
                per_verse.setdefault(vi, {}).setdefault(wi, [])
                for p in pts:
                    if p not in per_verse[vi][wi]:
                        per_verse[vi][wi].append(p)
                    sandhi_hits[p] += 1

    # ---- 層 2 ----
    words_with_notes = 0
    for vi, v in enumerate(verses):
        w = v.get("w") or []
        last = len(w) - 1
        for wi, t in enumerate(w):
            lem = t.get("l") or ""
            if lem in ("", "_"):
                continue                     # 整形行：前端標成 dim chip，不掛注釋
            pts = [p for p in morph_points(t, wi >= last) if p in valid_points]
            if not pts:
                continue
            per_verse.setdefault(vi, {}).setdefault(wi, [])
            for p in pts:
                if p not in per_verse[vi][wi]:
                    per_verse[vi][wi].append(p)
                point_hits[p] += 1

    for wmap in per_verse.values():
        words_with_notes += len(wmap)

    triggered = set()
    for wmap in per_verse.values():
        for pts in wmap.values():
            triggered.update(pts)

    stats = {
        "name": name,
        "verses": n_verses,
        "tokens": n_tokens,
        "real_tokens": n_real_tokens,
        "words_with_notes": words_with_notes,
        "hit_rate": words_with_notes / n_real_tokens if n_real_tokens else 0.0,
        "align_rate": align_rate,
        "sandhi_on": sandhi_on,
        "points_triggered": len(triggered),
        "unresolved": unresolved,
        "sandhi_hits": sandhi_hits,
        "point_hits": point_hits,
    }
    if not write:
        return stats

    # ---- 緊湊編碼 ----
    legend, legend_ix = [], {}
    sets, set_ix = [], {}
    index = {}
    for vi in sorted(per_verse):
        wmap = per_verse[vi]
        top = max(wmap)
        row = [-1] * (top + 1)
        for wi, pts in wmap.items():
            key = tuple(pts)
            sid = set_ix.get(key)
            if sid is None:
                ids = []
                for p in pts:
                    li = legend_ix.get(p)
                    if li is None:
                        li = len(legend)
                        legend_ix[p] = li
                        legend.append(p)
                    ids.append(li)
                sid = len(sets)
                set_ix[key] = sid
                sets.append(ids)
            row[wi] = sid
        index[str(vi)] = row

    out = {
        "_meta": {
            "text": name,
            "source": f"content/kale/ ({len(valid_points)} points) matched against "
                      f"static/reader/data/{name}.json ({n_verses} verses)",
            "generated_by": "scripts/build_kale_grammar_index.py",
            "format": "compact-v2",
            "verses_total": n_verses,
            "tokens_annotatable": n_real_tokens,
            "words_with_notes": words_with_notes,
            "hit_rate": round(stats["hit_rate"], 4),
            "sandhi_layer": sandhi_on,
            "sandhi_align_rate": round(align_rate, 4),
            "points_triggered": len(triggered),
            "points_total": len(valid_points),
        },
        "legend": legend,
        "sets": sets,
        "index": index,
    }
    (DATA_DIR / f"{name}.grammar.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return stats


def _worker(args):
    name, valid, write = args
    try:
        return build_one(name, valid, write)
    except Exception as e:  # 單書炸掉不要拖垮整批
        return {"name": name, "error": f"{type(e).__name__}: {e}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", action="append", default=None,
                    help="只處理指定書名（可重複）；預設跑 catalog.json 全部")
    ap.add_argument("--points-only", action="store_true",
                    help="只重出 kale_grammar_points.json")
    ap.add_argument("--report-only", action="store_true",
                    help="只算統計，不寫 grammar.json")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    points_raw = load_points_raw()
    valid_points = set(points_raw)
    print(f"content/kale/ 語法點總數: {len(valid_points)}")

    points_summary = build_points_summary(points_raw)
    OUT_POINTS.write_text(
        json.dumps(points_summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"寫入 {OUT_POINTS}")
    if args.points_only:
        return

    if args.text:
        names = args.text
    else:
        names = [c["id"] for c in json.loads(CATALOG_PATH.read_text(encoding="utf-8"))]
    print(f"待處理書目: {len(names)}\n")

    write = not args.report_only
    jobs = [(n, valid_points, write) for n in names]
    results = []
    if args.jobs > 1 and len(names) > 1:
        import multiprocessing as mp
        with mp.Pool(args.jobs, maxtasksperchild=1) as pool:
            for i, r in enumerate(pool.imap_unordered(_worker, jobs), 1):
                results.append(r)
                if i % 20 == 0 or i == len(jobs):
                    print(f"  ... {i}/{len(jobs)}", file=sys.stderr)
    else:
        for j in jobs:
            results.append(_worker(j))

    ok = [r for r in results if "error" not in r]
    bad = [r for r in results if "error" in r]
    ok.sort(key=lambda r: -r["real_tokens"])

    tot_tok = sum(r["real_tokens"] for r in ok)
    tot_hit = sum(r["words_with_notes"] for r in ok)
    all_triggered = set()
    sandhi_off = [r for r in ok if not r["sandhi_on"]]
    point_hits = Counter()
    for r in ok:
        point_hits.update(r["point_hits"])
        point_hits.update(r["sandhi_hits"])
    all_triggered = set(point_hits)

    print("\n" + "=" * 96)
    print(f"完成 {len(ok)} 本"
          + (f"（{len(bad)} 本失敗）" if bad else "")
          + f"；可標注詞 {tot_tok:,}，帶語法注釋 {tot_hit:,}"
            f"（{100*tot_hit/tot_tok:.1f}%）")
    print(f"最終可達率：{len(valid_points)} 個語法點中，"
          f"{len(all_triggered & valid_points)} 個 "
          f"({100*len(all_triggered & valid_points)/len(valid_points):.1f}%) "
          f"被全書庫眞實文本觸發")
    print(f"連音層停用（對齊率 < {SANDHI_MIN_ALIGN:.0%}）: {len(sandhi_off)} 本")
    print("=" * 96)

    print(f"\n{'書名':38s}{'偈':>7s}{'可標注詞':>10s}{'命中率':>8s}{'連音對齊':>9s}  層1")
    print("-" * 96)
    for r in ok[:25]:
        print(f"{r['name'][:36]:38s}{r['verses']:>7d}{r['real_tokens']:>10d}"
              f"{100*r['hit_rate']:>7.1f}%{100*r['align_rate']:>8.1f}%  "
              f"{'on' if r['sandhi_on'] else 'OFF'}")

    if sandhi_off:
        print(f"\n連音層被停用的書（層 2 形態注釋照常）:")
        for r in sorted(sandhi_off, key=lambda x: x["align_rate"])[:40]:
            print(f"    {100*r['align_rate']:5.1f}%  {r['name']}")
            for u in r["unresolved"][:1]:
                print(f"             斷點 {u['a']!r} + {u['b']!r} | {u['t']}")

    if bad:
        print("\n失敗:")
        for r in bad:
            print(f"    {r['name']}: {r['error']}")

    print(f"\n語法點命中量（前 40）:")
    for p, n in point_hits.most_common(40):
        print(f"  {n:>10,}  {p}")

    never = sorted(valid_points - all_triggered)
    print(f"\n未被任何書觸發的語法點 ({len(never)}):")
    for p in never:
        print(f"    [{points_raw[p][1]}] {p}")


if __name__ == "__main__":
    main()
