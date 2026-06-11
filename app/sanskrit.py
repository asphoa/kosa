"""梵語形態分析（務實版 Reader 後端）。

思路：用戶點原文裡一個 IAST 詞 → 在 Heritage 變格/變位表裡逆查（form→詞幹）→
得語法分析 + 詞幹（Velthuis 轉 IAST）→ 用詞幹去 dict.sqlite 取各家釋義。

不做 sandhi 拆分（連寫的需手動空格分開）；單個屈折詞的分析很可靠。
"""
import re
import sqlite3
import unicodedata
from . import config

# ── Velthuis-Huet（Heritage 內部轉寫）→ IAST ──────────────────────────────────
# Heritage 的 stem/root 列用 VH；form 列已是 IAST。homonym 以 #N 標記。
_VH_REPL = [
    (".rr", "ṝ"), (".ll", "ḹ"),
    ("aa", "ā"), ("ii", "ī"), ("uu", "ū"),
    (".r", "ṛ"), (".l", "ḷ"),
    (".t", "ṭ"), (".d", "ḍ"), (".n", "ṇ"),
    (".m", "ṃ"), (".h", "ḥ"),
    ("~n", "ñ"), ("f", "ṅ"), ("z", "ś"), (".s", "ṣ"),
]


def vh_to_iast(stem: str) -> str:
    s = re.sub(r"#\d+$", "", stem)        # 去 homonym 標記
    s = s.replace("_", "").replace("$", "")  # 去 hiatus / 邊界標記
    for a, b in _VH_REPL:
        s = s.replace(a, b)
    return s


def normalize(word: str) -> str:
    """規範化輸入詞：NFC、去首尾標點、小寫。"""
    w = unicodedata.normalize("NFC", word).strip()
    w = w.strip(".,;:!?।॥()[]{}\"'“”‘’—–-")  # 含 danda । ॥
    return w


# ── 連接（每次調用開只讀連接，waitress 多線程安全）─────────────────────────────
def _ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


# 語法標籤的中/英/泰顯示
CASE_LABELS = {
    "Nominative": ("體格", "Nom.", "กรรตุ"), "Accusative": ("業格", "Acc.", "กรรม"),
    "Instrumental": ("具格", "Instr.", "กรณ"), "Dative": ("為格", "Dat.", "สัมปทาน"),
    "Ablative": ("從格", "Abl.", "อปาทาน"), "Genitive": ("屬格", "Gen.", "สัมพันธ"),
    "Locative": ("依格", "Loc.", "อธิกรณ"), "Vocative": ("呼格", "Voc.", "อาลปน"),
}
NUM_LABELS = {"Singular": ("單", "sg.", "เอก"), "Dual": ("雙", "du.", "ทวิ"),
              "Plural": ("複", "pl.", "พหุ")}
GENDER_LABELS = {"Mas": ("陽", "m.", "ปุํ"), "Fem": ("陰", "f.", "สตรี"),
                 "Neu": ("中", "n.", "นปุ")}
TENSE_LABELS = {
    "Present": ("現在", "pres.", "ปัจจุบัน"), "Imperfect": ("未完成過去", "impf.", "อดีต"),
    "Imperative": ("命令", "impv.", "คำสั่ง"), "Optative": ("祈願", "opt.", "ปรารถนา"),
    "Perfect": ("完成", "perf.", "สมบูรณ์"), "Aorist": ("不定過去", "aor.", "อดีตกาล"),
    "Future": ("未來", "fut.", "อนาคต"), "Periphrastic Future": ("迂迴未來", "periph.fut.", "อนาคตอ้อม"),
    "Benedictive": ("祝禱", "ben.", "อวยพร"), "Conditional": ("條件", "cond.", "เงื่อนไข"),
    "Injunctive": ("命令過去", "inj.", "อิงค์"),
}
VOICE_LABELS = {"Active": ("為他", "act.", "กรรตุ"), "Middle": ("為己", "mid.", "อาตมเน"),
                "Passive": ("被動", "pass.", "กรรม")}
PERSON_LABELS = {"First": ("一人稱", "1st", "บุรุษ1"), "Second": ("二人稱", "2nd", "บุรุษ2"),
                 "Third": ("三人稱", "3rd", "บุรุษ3")}
# 基本變位 Primary 不顯示（避免冗餘）；派生變位才標注
SYSTEM_LABELS = {"Primary": ("", "", ""), "Causative": ("使役", "caus.", "เหตุ"),
                 "Desiderative": ("願望", "desid.", "ปรารถนา"), "Intensive": ("强調", "intens.", "ย้ำ")}


def labels_for(lang: str) -> dict:
    idx = {"zh": 0, "en": 1, "th": 2}.get(lang, 1)
    def m(d):
        return {k: v[idx] for k, v in d.items()}
    return {
        "case": m(CASE_LABELS), "number": m(NUM_LABELS), "gender": m(GENDER_LABELS),
        "tense": m(TENSE_LABELS), "voice": m(VOICE_LABELS), "person": m(PERSON_LABELS),
        "system": m(SYSTEM_LABELS),
    }

# 釋義優先級：按界面語言把對應的 Heritage 譯本頂到最前，再接 MW 等。
# 中文暫無譯本 → 回退英譯；泰文 → 泰譯（最關鍵）。
_HERITAGE_BY_LANG = {
    "th": "huet_heritage_aligned_th",
    "en": "huet_heritage_aligned_en",
    "zh": "huet_heritage_aligned_en",   # 中譯未完成，先用英譯
}
_GLOSS_BASE = [
    "monier_williams_1899", "apte_practical_1957", "apte_practical_1890",
    "macdonell_practical_1893", "cappeller_english_1891",
    "boehtlingk_roth_grosses_1855",
]
GLOSS_MAX = 4
# 用戶可在 Reader 界面自選的詞典全集（/api/analyze 的 dicts 參數白名單）
SELECTABLE_DICTS = set(_GLOSS_BASE) | {"huet_heritage_aligned_en", "huet_heritage_aligned_th"}


def _gloss_order(lang):
    heritage = _HERITAGE_BY_LANG.get(lang, "huet_heritage_aligned_en")
    return [heritage] + _GLOSS_BASE


def _form_candidates(w):
    """生成查表用的候選形：應對詞末 anusvara sandhi（ṃ↔m）。"""
    cands = [w]
    if w.endswith("ṃ"):
        cands.append(w[:-1] + "m")   # 詞末 ṃ（原文）→ m（詞表存儲形）
    elif w.endswith("m"):
        cands.append(w[:-1] + "ṃ")
    return cands


def _decl_analyses(form, conn):
    qs = _form_candidates(form)
    ph = ",".join("?" * len(qs))
    rows = conn.execute(
        f"SELECT stem, gender, case_, number FROM declension WHERE form IN ({ph})", qs
    ).fetchall()
    out = []
    seen = set()
    for stem, gender, case_, number in rows:
        lemma = vh_to_iast(stem)
        key = (lemma, gender, case_, number)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "type": "noun", "lemma": lemma,
            "gender": gender, "case": case_, "number": number,
        })
    return out


_SYSTEM_RANK = {"Primary": 0, "Causative": 1, "Desiderative": 2, "Intensive": 3}


def _conj_analyses(form, conn):
    qs = _form_candidates(form)
    ph = ",".join("?" * len(qs))
    rows = conn.execute(
        f"SELECT root, class_, system, tense, voice, person, number "
        f"FROM conjugation WHERE form IN ({ph})", qs
    ).fetchall()
    out = []
    seen = set()
    for root, cls, system, tense, voice, person, number in rows:
        lemma = vh_to_iast(root)
        key = (lemma, cls, system, tense, voice, person, number)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "type": "verb", "lemma": lemma, "vclass": cls, "system": system,
            "tense": tense, "voice": voice, "person": person, "number": number,
        })
    # 基本變位（Primary）排前，派生在後
    out.sort(key=lambda a: _SYSTEM_RANK.get(a["system"], 9))
    return out


def _glosses(lemmas, conn, lang="en", sel=None):
    """對每個候選詞幹取詞典釋義 HTML。

    sel 為用戶自選詞典列表（已驗證的 dict id）：只取這些詞典、按用戶順序，總量上限放寬到 12；
    不傳則沿用按界面語言的默認優先序、上限 GLOSS_MAX。"""
    gloss_order = list(sel) if sel else _gloss_order(lang)
    cap = 12 if sel else GLOSS_MAX
    out = []
    taken = 0
    for lemma in lemmas:
        rows = conn.execute(
            "SELECT dict, page, homonym, body FROM entries WHERE canonical_key=?",
            (lemma,)
        ).fetchall()
        if not rows:
            continue
        by_dict = {}
        for dct, page, hom, body in rows:
            by_dict.setdefault(dct, []).append((page, body))
        if sel:
            order = [d for d in gloss_order if d in by_dict]
        else:
            order = [d for d in gloss_order if d in by_dict] + \
                    [d for d in by_dict if d not in gloss_order]
        for dct in order:
            if taken >= cap:
                break
            senses = by_dict[dct]
            html = "".join(b for _, b in senses)
            out.append({
                "lemma": lemma, "dict": dct,
                "page": senses[0][0] or "",
                "html": html,
            })
            taken += 1
        if taken >= cap:
            break
    return out


def analyze(word: str, lang: str = "en", sel=None) -> dict:
    w = normalize(word)
    if not w:
        return {"word": word, "analyses": [], "glosses": [], "lemmas": []}

    hg = _ro(config.HERITAGE_GRAMMAR_DB)
    try:
        analyses = _decl_analyses(w, hg) + _conj_analyses(w, hg)
    finally:
        hg.close()

    # 名詞 + 基本動詞在前，派生變位在後；上限 16 條避免面板過長
    analyses = analyses[:16]

    # 候選詞幹（保序去重）；再把表面詞本身也作候選（應對不變詞 / 已是詞元的情況）
    lemmas = []
    for a in analyses:
        if a["lemma"] not in lemmas:
            lemmas.append(a["lemma"])
    if w not in lemmas:
        lemmas.append(w)

    dd = _ro(config.DICT_SQLITE)
    try:
        glosses = _glosses(lemmas, dd, lang, sel)
    finally:
        dd.close()

    # 只保留眞有釋義或在分析裡出現的詞幹
    gloss_lemmas = {g["lemma"] for g in glosses}
    lemmas = [l for l in lemmas if l in gloss_lemmas or any(a["lemma"] == l for a in analyses)]

    return {"word": w, "analyses": analyses, "glosses": glosses, "lemmas": lemmas}
