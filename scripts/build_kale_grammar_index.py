"""建置 Kale 梵語語法泰譯內容 → kosa 閱讀器數據的索引。

把 content/kale/ 下 184 個語法點跟 static/reader/data/Bhagavadgītā.json
（700 條偈頌的正式上線數據）做匹配，產出兩個檔案：

1. static/reader/data/Bhagavadgītā.grammar.json
   稀疏索引：{verse_idx: {word_idx: [point_id, ...]}}
2. static/reader/data/kale_grammar_points.json
   184 個語法點的精簡展示資料（標題/規則/例句/所屬章節）

分兩層偵測：

- 層 1（連音）：詞界連音在 reader 的 token 特徵 `m` 裏完全沒有標注，
  只能靠「未連音的 f 陣列」與「連音後的 t 行文」兩相比對反推。
  這套規則表與對齊驅動邏輯完整搬自
  /Users/asphodelus/Claude/kale-thai/sandhi_detect.py（已驗證，
  99.6% 對齊率），只改了讀取欄位名（t/w 而非舊檔的 iast/an）。
  規則本身不動——見該檔案開頭的文檔字串瞭解設計理由與已知限制。

- 層 2（形態標注 + 詞幹推導）：讀 content/kale/tag_mapping.json 的
  matchers 陣列，對每個詞的 UD 特徵串 `m`／詞元 `l` 做比對；
  stem-type 推導邏輯搬自
  /Users/asphodelus/Claude/kale-thai/verify_mapping.py 的 stem_type()。

可重跑：語法內容或閱讀器數據更新後，重新執行本腳本即可。
"""
import json
import re
import unicodedata as ud
from collections import Counter
from pathlib import Path

ROOT = Path("/Users/asphodelus/Claude/corpus-site")
CONTENT_DIR = ROOT / "content/kale"
READER_PATH = ROOT / "static/reader/data/Bhagavadgītā.json"
OUT_GRAMMAR = ROOT / "static/reader/data/Bhagavadgītā.grammar.json"
OUT_POINTS = ROOT / "static/reader/data/kale_grammar_points.json"

CHAPTERS = ["sandhi", "samasa", "verbs", "declension", "syntax", "derivation", "misc"]

# ============================================================
# 層 1：連音偵測 —— 完整搬自 kale-thai/sandhi_detect.py
# （規則表與對齊驅動邏輯原樣保留，只改欄位名 t/w）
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

        if a_last == "r":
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
        if a_last in UNVOICE_STOP and is_vowel(b_first):
            out.append(("a_only", 1, UNVOICE_STOP[a_last],
                        "sandhi.hal.final_stop_simplification",
                        "濁塞音 → 清（原文拼寫，非標準）"))
    return out


def normalize_text(s):
    s = ud.normalize("NFC", s)
    s = s.replace("//", " ").replace("/", " ")
    s = s.replace("+", " ")
    s = re.sub(r"[|｜।॥]", " ", s)
    s = re.sub(r"[,;:!?．，、；：！？]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def analyze_verse(verse):
    """回傳 (junctions, ok, break_idx)。junctions 為每個詞界的判定。"""
    toks_raw = [t["f"] for t in verse["w"]]
    feats = [t.get("m", "") for t in verse["w"]]
    cpd = [t.rstrip().endswith("-") for t in toks_raw]
    toks = [ud.normalize("NFC", t.rstrip().rstrip("-")) for t in toks_raw]
    text = normalize_text(verse["t"])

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
        sep_expected = "" if cpd[i] else " "

        def sep_ok(after):
            if after >= len(text):
                return True
            ch = text[after]
            if ch == " ":
                return True
            return nxt_first is not None and text.startswith(nxt_first, after)

        plain = body + a_last
        if text.startswith(plain, cursor) and sep_ok(cursor + len(plain)):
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
# 層 2：形態標注匹配 + 詞幹推導
# stem_type() 搬自 kale-thai/verify_mapping.py
# ============================================================

STEM_POINTS = {
    "a_mn": ["declension.stems.a_masc_neut"],
    "aa_f": ["declension.stems.a_fem_and_masc_a"],
    "i_u": ["declension.stems.i_u_general"],
    "ii_uu_f": ["declension.stems.fem_i_u_nadi_vadhu"],
    "r": ["declension.stems.r_agent_nouns", "declension.stems.r_kinship"],
    "an": ["declension.stems.an_stem_rajan_naman_atman"],
    "cons": ["declension.stems.consonant_overview"],
}
VOWEL_END = ("ā", "ī", "ū", "ṛ", "a", "i", "u", "e", "o")


def stem_type(lemma, gender):
    if not lemma:
        return None
    if lemma.endswith("an") and len(lemma) > 2:
        return "an"
    if lemma.endswith("ṛ"):
        return "r"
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


# ============================================================
# 語法點內容載入
# ============================================================

def load_points_raw():
    """回傳 {id: (raw_point_dict, chapter)}，遍歷各章 manifest.json 指到的檔案。"""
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
    """取前 3 個 examples；若頂層沒有扁平 examples 陣列，
    就從第一個 cases/subtypes/rules 子項的 examples 裏取；否則空陣列。"""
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
# 主流程
# ============================================================

def main():
    points_raw = load_points_raw()
    all_point_ids = set(points_raw)
    print(f"content/kale/ 語法點總數: {len(all_point_ids)}")

    verses = json.loads(READER_PATH.read_text(encoding="utf-8"))
    print(f"reader 偈頌總數: {len(verses)}\n")

    tag_mapping = json.loads((CONTENT_DIR / "tag_mapping.json").read_text(encoding="utf-8"))
    matchers = tag_mapping["matchers"]

    # ---- 層 1：連音偵測，對 700 條全跑一遍 ----
    aligned = 0
    unresolved = []
    sandhi_index = {}  # vi -> {wi: [point_id,...]}
    sandhi_hit_counts = Counter()

    for vi, v in enumerate(verses):
        junctions, ok, brk = analyze_verse(v)
        if ok:
            aligned += 1
        else:
            toks = [t["f"] for t in v["w"]]
            unresolved.append({
                "vi": vi,
                "break_token": brk,
                "a": toks[brk] if brk is not None else None,
                "b": toks[brk + 1] if brk is not None and brk + 1 < len(toks) else None,
            })
        for j in junctions:
            pts = j.get("points") or ([j["point"]] if j.get("point") else [])
            pts = [p for p in pts if p]
            if not pts:
                continue
            wi = j["after"]
            sandhi_index.setdefault(vi, {}).setdefault(wi, [])
            for p in pts:
                if p not in sandhi_index[vi][wi]:
                    sandhi_index[vi][wi].append(p)
                sandhi_hit_counts[p] += 1

    print(f"連音對齊: {aligned}/{len(verses)} 偈 ({100*aligned/len(verses):.1f}%)")
    if aligned / len(verses) < 0.9:
        print("⚠ 對齊率明顯偏低！停下來看 unresolved 診斷輸出（欄位名是否為 t/w，"
              "或是否遇到新的邊界情況），不要靜默沖過去。")
    if unresolved:
        print(f"未能完整對齊 ({len(unresolved)} 條)，前 10 條斷點:")
        for u in unresolved[:10]:
            print(f"    vi={u['vi']}: {u['a']!r} + {u['b']!r} (after token idx {u['break_token']})")

    # ---- 層 2：形態標注匹配 + 詞幹推導 ----
    feat_lemma_matchers = [m for m in matchers if m["on"] in ("feat", "lemma")]
    matcher_hit_counts = Counter()
    stem_hit_count = 0
    stem_derived_points = set()
    morph_index = {}  # vi -> {wi: [point_id,...]}

    for vi, v in enumerate(verses):
        for wi, t in enumerate(v.get("w", [])):
            f = feats_of(t.get("m"))
            lem = t.get("l")
            word_points = []

            for m in feat_lemma_matchers:
                if m["on"] == "feat":
                    if all(f.get(k) in vals for k, vals in m["match"].items()):
                        matcher_hit_counts[m["id"]] += 1
                        word_points.extend(m["points"])
                elif m["on"] == "lemma":
                    if lem in m["lemmas"]:
                        matcher_hit_counts[m["id"]] += 1
                        word_points.extend(m["points"])

            if f.get("Case"):
                st = stem_type(lem, f.get("Gender"))
                if st:
                    stem_hit_count += 1
                    pts = STEM_POINTS[st]
                    stem_derived_points.update(pts)
                    word_points.extend(pts)

            if word_points:
                seen = []
                for p in word_points:
                    if p not in seen:
                        seen.append(p)
                morph_index.setdefault(vi, {}).setdefault(wi, [])
                for p in seen:
                    if p not in morph_index[vi][wi]:
                        morph_index[vi][wi].append(p)

    # ---- 合併層 1 + 層 2 ----
    merged = {}
    for vi, wmap in sandhi_index.items():
        for wi, pts in wmap.items():
            merged.setdefault(vi, {}).setdefault(wi, [])
            for p in pts:
                if p not in merged[vi][wi]:
                    merged[vi][wi].append(p)
    for vi, wmap in morph_index.items():
        for wi, pts in wmap.items():
            merged.setdefault(vi, {}).setdefault(wi, [])
            for p in pts:
                if p not in merged[vi][wi]:
                    merged[vi][wi].append(p)

    triggered_points = set()
    for wmap in merged.values():
        for pts in wmap.values():
            triggered_points.update(pts)

    # ---- 輸出 1：稀疏索引 ----
    index_out = {}
    for vi in sorted(merged):
        index_out[str(vi)] = {
            str(wi): merged[vi][wi] for wi in sorted(merged[vi])
        }

    grammar_json = {
        "_meta": {
            "source": "content/kale/ (184 points) matched against "
                       "static/reader/data/Bhagavadgītā.json (700 verses)",
            "generated_by": "scripts/build_kale_grammar_index.py",
            "verses_total": len(verses),
            "sandhi_verses_aligned": aligned,
            "points_triggered": len(triggered_points & all_point_ids),
            "points_total": len(all_point_ids),
        },
        "index": index_out,
    }
    OUT_GRAMMAR.write_text(
        json.dumps(grammar_json, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 輸出 2：語法點精簡展示資料 ----
    points_summary = build_points_summary(points_raw)
    OUT_POINTS.write_text(
        json.dumps(points_summary, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 統計輸出 ----
    print(f"\n寫入 {OUT_GRAMMAR}")
    print(f"寫入 {OUT_POINTS}")

    print("\n" + "=" * 100)
    print(f"最終可達率：184 個語法點中，{len(triggered_points & all_point_ids)} 個"
          f" ({100*len(triggered_points & all_point_ids)/len(all_point_ids):.1f}%)"
          f" 被 700 條眞實文本觸發")
    print("=" * 100)

    print(f"\n各 matcher 命中 token 數（feat/lemma 層）:")
    print(f"{'matcher':32s}{'類型':6s}{'命中 token':>11s}  指向的語法點")
    print("-" * 100)
    for m in feat_lemma_matchers:
        n = matcher_hit_counts[m["id"]]
        pts = ", ".join(p.split(".", 1)[-1] for p in m["points"])
        flag = "  ⚠ 零命中" if n == 0 else ""
        print(f"{m['id']:32s}{m['on']:6s}{n:>11d}  {pts[:50]}{flag}")

    sandhi_reachable = sandhi_hit_counts.keys() & all_point_ids
    print(f"\n{'sandhi-all':32s}{'sandhi':6s}{len(sandhi_reachable):>11d}  "
          f"（連音章 34 點中 {len(sandhi_reachable)} 個被眞實文本觸發）")
    print(f"{'stem-type':32s}{'derived':6s}{stem_hit_count:>11d}  "
          f"（推導出 {len(stem_derived_points & all_point_ids)} 個詞幹類型點）")

    print("\n各連音規則命中詞界數:")
    for p, n in sandhi_hit_counts.most_common():
        print(f"  {n:6d}  {p}")

    never = sorted(all_point_ids - triggered_points)
    if never:
        print(f"\n未被觸發的語法點 ({len(never)}):")
        for p in never:
            chapter = points_raw[p][1]
            print(f"    [{chapter}] {p}")


if __name__ == "__main__":
    main()
