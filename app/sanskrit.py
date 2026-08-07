"""梵語形態分析（務實版 Reader 後端）。

思路：用戶點原文裡一個 IAST 詞 → 在 Heritage 變格/變位表裡逆查（form→詞幹）→
得語法分析 + 詞幹（Velthuis 轉 IAST）→ 用詞幹去 dict.sqlite 取各家釋義。

不做 sandhi 拆分（連寫的需手動空格分開）；單個屈折詞的分析很可靠。
"""
import json
import re
import sqlite3
import unicodedata
from . import config

# 詞根引用統一擴鍵表（零級→guṇa 單向）。模塊級一次加載；缺失則空(不擴)。
try:
    _ROOT_EXPAND = json.loads(config.ROOT_EXPANSION.read_text(encoding="utf-8"))
except Exception:
    _ROOT_EXPAND = {}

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


# ── 天城體 → IAST 確定性轉寫（零依賴；語法庫存 IAST，點天城體詞須先轉）─────
_DEVA_VOWEL = {"अ": "a", "आ": "ā", "इ": "i", "ई": "ī", "उ": "u", "ऊ": "ū",
               "ऋ": "ṛ", "ॠ": "ṝ", "ऌ": "ḷ", "ॡ": "ḹ", "ए": "e", "ऐ": "ai",
               "ओ": "o", "औ": "au", "ऍ": "e", "ऑ": "o"}
_DEVA_MATRA = {"ा": "ā", "ि": "i", "ी": "ī", "ु": "u", "ू": "ū", "ृ": "ṛ",
               "ॄ": "ṝ", "ॢ": "ḷ", "ॣ": "ḹ", "े": "e", "ै": "ai", "ो": "o",
               "ौ": "au", "ॅ": "e", "ॉ": "o"}
_DEVA_CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ṅ", "च": "c",
              "छ": "ch", "ज": "j", "झ": "jh", "ञ": "ñ", "ट": "ṭ", "ठ": "ṭh",
              "ड": "ḍ", "ढ": "ḍh", "ण": "ṇ", "त": "t", "थ": "th", "द": "d",
              "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
              "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "ś",
              "ष": "ṣ", "स": "s", "ह": "h", "ळ": "ḷ", "क़": "q", "ख़": "kh",
              "ग़": "g", "ज़": "z", "ड़": "ṛ", "ढ़": "ṛh", "फ़": "f", "य़": "y"}
_DEVA_SIGN = {"ं": "ṃ", "ः": "ḥ", "ँ": "m̐", "ऽ": "'"}
_VIRAMA = "्"


def deva_to_iast(s: str) -> str:
    """把天城體字串逐字轉為 IAST。非天城體字元原樣保留。"""
    out = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in _DEVA_CONS:
            out.append(_DEVA_CONS[c])
            nxt = s[i + 1] if i + 1 < n else ""
            if nxt == _VIRAMA:
                i += 2
            elif nxt in _DEVA_MATRA:
                out.append(_DEVA_MATRA[nxt]); i += 2
            else:
                out.append("a"); i += 1
        elif c in _DEVA_VOWEL:
            out.append(_DEVA_VOWEL[c]); i += 1
        elif c in _DEVA_MATRA:
            out.append(_DEVA_MATRA[c]); i += 1
        elif c in _DEVA_SIGN:
            out.append(_DEVA_SIGN[c]); i += 1
        elif "०" <= c <= "९":
            out.append(chr(ord("0") + ord(c) - ord("०"))); i += 1
        else:
            out.append(c); i += 1
    return "".join(out)


def has_devanagari(s: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in s)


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


def _all_db_dicts():
    """dict.sqlite 裡全部詞典 id。失敗回退空集。

    ⚠ 這是**庫裏實際有什麼**，不是「可以給誰看什麼」——它同時裝着 Apte 1957、
    Edgerton、Stchoupak 等在版權詞典。當白名單用會出事；它的兩個正當用途是
    ① 與編目取交集（見 SELECTABLE_DICTS）、② 當黑名單的全集餵給
    roles.blocked_slugs（見 ALL_DB_DICTS 與 views_main._blocked_dicts）。
    """
    try:
        con = sqlite3.connect(f"file:{config.DICT_SQLITE}?mode=ro", uri=True)
        ds = {r[0] for r in con.execute("SELECT DISTINCT dict FROM entries")}
        con.close()
        return ds
    except Exception:
        return set()


# dict.sqlite 裏實際存在的全部 dict id（黑名單全集用，見 blocked_slugs 的 universe）。
ALL_DB_DICTS = frozenset(_all_db_dicts())


def _catalogued_dicts():
    """dict_catalog.json 裏已編目的詞典 id。讀不到時回空集（＝一本都不給選）。

    刻意在**這一側**失敗閉合：編目讀不出來時 Reader 選擇器空着是可見的功能故障，
    有人會來報；反過來「編目讀不到就全放行」則是無聲的泄漏。
    """
    try:
        from . import content   # 延遲導入：避免 sanskrit 在模塊層拖進 content 的整條依賴鏈
        return set(content._dict_catalog().get("dicts", {}))
    except Exception:
        return set()


# 用戶可在 Reader 界面自選的詞典全集（/api/analyze 的 dicts 參數白名單）。
#
# ⚠ 2026-08-07：改成 allow-list，與 /dictionaries 頁面（content.list_dicts）同一道門。
# 舊寫法是 `_GLOSS_BASE | 固定別名 | dict.sqlite 全庫`——即「庫裏有什麼就給什麼」，
# 只靠下游扣掉明確 RESTRICTED 的那幾本（deny-list）。於是任何新灌進 dict.sqlite、
# 還沒編目也沒過版權分類的詞典，當天就能被任何登入用戶在 Reader 裏選出來讀正文；
# 而詞典頁那邊早就是「沒登記進 dict_catalog.json 就不上架」。兩條通道同一批數據、
# 兩套規則，鬆的那條說了算。
#
# 現在的判準：**已編目 ∩ 庫裏眞有**。受限與否不在這裏判——那仍是逐用戶的事，
# 由 views_main 用 roles.blocked_slugs("dict") 扣除，admin 照舊選得到在版權詞典。
SELECTABLE_DICTS = _catalogued_dicts() & set(ALL_DB_DICTS)


def _gloss_order(lang):
    heritage = _HERITAGE_BY_LANG.get(lang, "huet_heritage_aligned_en")
    if lang == "th":
        # 泰語界面：MW 泰譯版置頂（英文版仍在 _GLOSS_BASE 裏可選）
        return [heritage, "monier_williams_1899_th"] + _GLOSS_BASE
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


def _glosses(lemmas, conn, lang="en", sel=None, blocked=frozenset()):
    """對每個候選詞幹取詞典釋義 HTML。

    sel 為用戶自選詞典列表（已驗證的 dict id）：只取這些詞典、按用戶順序，總量上限放寬到 12；
    不傳則沿用按界面語言的默認優先序、上限 GLOSS_MAX。

    blocked：對當前用戶受限的在版權詞典 id。⚠ 這一步不能省——dict.sqlite 裏
    確實裝着 Apte 1957、Edgerton、Stchoupak 等在版權詞典，而 apte_practical_1957
    還在 _GLOSS_BASE 默認優先序裏；不濾的話 Reader 面板會照常把它們的正文吐給
    任何登錄用戶，等於下載路由攔了、釋義接口沒攔。"""
    gloss_order = [d for d in (list(sel) if sel else _gloss_order(lang)) if d not in blocked]
    cap = len(gloss_order) if sel else GLOSS_MAX   # 用戶顯式選了多少就給多少（放開全庫自選）
    if sel and not gloss_order:
        return []
    out = []
    taken = 0
    for lemma in lemmas:
        # 零級→guṇa 擴鍵：查 lemma 本身 + 其 guṇa 詞頭別名（德系詞典把 kṛ 立目爲 kar）
        keys = [lemma] + [a for a in _ROOT_EXPAND.get(lemma, []) if a != lemma]
        ph = ",".join("?" * len(keys))
        # 主匹配（entries.canonical_key 直接命中）+ 子錨點匹配（複合詞/派生詞別名經
        # sub_lookup 重定向到母詞條，同 scripts/query.py 的離線查詢邏輯）
        rows = conn.execute(
            f"SELECT dict, page, homonym, body, canonical_key FROM entries "
            f"WHERE canonical_key IN ({ph}) "
            f"UNION ALL "
            f"SELECT e.dict, e.page, e.homonym, e.body, e.canonical_key "
            f"FROM entries e JOIN sub_lookup s ON s.entry_id = e.id "
            f"WHERE s.canonical_key IN ({ph})",
            keys + keys
        ).fetchall()
        if not rows:
            continue
        by_dict = {}
        for dct, page, hom, body, ck in rows:
            by_dict.setdefault(dct, []).append((page, body, ck))
        if sel:
            order = [d for d in gloss_order if d in by_dict]
        else:
            # ⚠ 兜底分支會把 by_dict 裏**任何**詞典補進來（默認優先序之外的也上），
            # 所以這裏必須再濾一次 blocked，否則受限詞典從這條路照樣泄出去。
            order = [d for d in gloss_order if d in by_dict] + \
                    [d for d in by_dict if d not in gloss_order and d not in blocked]
        for dct in order:
            if taken >= cap:
                break
            senses = by_dict[dct]
            # 原始 CDSL 詞典（如英文 MW）把每個 ¦ 義項存成獨立一行；用空格分隔拼接，
            # 否則上一義項末尾的 token 會撞上下一義項開頭（如 <ls>Inscr.</ls> + <s>vīra—sena</s>
            # → 「Inscr.vīra—sena」）。結構化單行詞典（泰語 MW、Heritage）只有一行，join 不加分隔、不受影響。
            html = " ".join(b.strip() for _, b, _ in senses)
            via = sorted({ck for _, _, ck in senses if ck != lemma})   # 經 guṇa 別名命中者
            out.append({
                "lemma": lemma, "dict": dct,
                "page": senses[0][0] or "",
                "html": html,
                "via_guna": via,   # 空=直接命中零級;非空=經 kar 側 guṇa 詞頭
            })
            taken += 1
        if taken >= cap:
            break
    return out


def analyze(word: str, lang: str = "en", sel=None, blocked=frozenset()) -> dict:
    if has_devanagari(word):          # 點天城體詞 → 先轉 IAST 再查（語法庫存 IAST）
        word = deva_to_iast(word)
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
        glosses = _glosses(lemmas, dd, lang, sel, blocked)
    finally:
        dd.close()

    # 只保留眞有釋義或在分析裡出現的詞幹
    gloss_lemmas = {g["lemma"] for g in glosses}
    lemmas = [l for l in lemmas if l in gloss_lemmas or any(a["lemma"] == l for a in analyses)]

    return {"word": w, "analyses": analyses, "glosses": glosses, "lemmas": lemmas}


# ══ 詞形操練（drill）支持：反向轉寫、生成、寬容判分 ════════════════════════════
# 反向 IAST → Velthuis-Huet（從 IAST 詞元生成屈折形時用；純 VH 輸入會原樣通過）。
_IAST_TO_VH = [
    ("ṝ", ".rr"), ("ḹ", ".ll"),
    ("ā", "aa"), ("ī", "ii"), ("ū", "uu"),
    ("ṛ", ".r"), ("ḷ", ".l"),
    ("ṭ", ".t"), ("ḍ", ".d"), ("ṇ", ".n"),
    ("ṃ", ".m"), ("ḥ", ".h"),
    ("ñ", "~n"), ("ṅ", "f"), ("ś", "z"), ("ṣ", ".s"),
]


def iast_to_vh(lemma: str) -> str:
    """IAST 詞元 → Heritage 內部 Velthuis 詞幹鍵。純 IAST 才轉，已是 VH 的輸入原樣通過。"""
    s = unicodedata.normalize("NFC", (lemma or "")).strip()
    for a, b in _IAST_TO_VH:
        s = s.replace(a, b)
    return s


def inflect_noun(stem_vh, gender, case_, number, conn=None):
    """生成名詞/形容詞的單個變格形（產出題答案鍵）。stem_vh 為 Velthuis 詞幹；無則 None。"""
    close = False
    if conn is None:
        conn = _ro(config.HERITAGE_GRAMMAR_DB)
        close = True
    try:
        row = conn.execute(
            "SELECT form FROM declension WHERE stem=? AND gender=? AND case_=? AND number=?",
            (stem_vh, gender, case_, number),
        ).fetchone()
    finally:
        if close:
            conn.close()
    return row[0] if row else None


def noun_paradigm(stem_vh, gender):
    """整套變格表 {'Case|Number': form}（reader「操練這個範式」+ 反饋深鏈用）。"""
    conn = _ro(config.HERITAGE_GRAMMAR_DB)
    try:
        rows = conn.execute(
            "SELECT case_, number, form FROM declension WHERE stem=? AND gender=?",
            (stem_vh, gender),
        ).fetchall()
    finally:
        conn.close()
    return {f"{c}|{n}": f for c, n, f in rows}


# 寬容判分用的去變音符映射（長短音、點符、anusvara/visarga 一律拍平）。
_DIA_FLATTEN = {
    "ā": "a", "ī": "i", "ū": "u", "ṝ": "r", "ṛ": "r", "ḹ": "l", "ḷ": "l",
    "ṭ": "t", "ḍ": "d", "ṇ": "n", "ṅ": "n", "ñ": "n", "ś": "s", "ṣ": "s",
    "ṃ": "m", "ḥ": "",
}


def _flatten(s):
    out = unicodedata.normalize("NFC", s)
    for a, b in _DIA_FLATTEN.items():
        out = out.replace(a, b)
    return out.lower()


def match_production(user, correct):
    """寬容比較作答 vs 正確形，返回 'exact' | 'diacritic' | 'wrong'。

    接受 IAST 與 Velthuis 輸入；詞末 ṃ↔m 互通；只差變音符時單列為可教的 'diacritic'
    （前端據此提示「少了長 ā / 該用捲舌 ṇ」而非直接判錯）。"""
    nc = normalize(correct)
    cands = {normalize(user), normalize(vh_to_iast(user))}
    for cand in cands:
        if cand == nc or cand in _form_candidates(nc) or nc in _form_candidates(cand):
            return "exact"
    if any(_flatten(cand) == _flatten(nc) for cand in cands):
        return "diacritic"
    return "wrong"
