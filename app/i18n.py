"""輕量四語 i18n（zh 繁體 / hans 簡體 / en / th）。缺譯一律回退繁體中文，永不報錯。

語言解析優先級：?lang=xx 查詢參數 → cookie → 默認 zh。
模板裡用 {{ t('key') }} 取字串、{{ status_label(s) }} 取狀態顯示、{{ lang_switch() }} 取切換鏈接。

260814：新增 hans（簡體）。做法是「只加不改」——`zh` 的資料完全不動，簡體字串另外
存在 app/i18n_hans.py（由 scripts/gen_zh_hans.py 用 OpenCC tw2sp 批量生成，不是手寫），
在本檔案載入時合併進 STRINGS/STATUS 各自的 "hans" 欄位。i18n_hans.py 尚未生成時
（例如全新環境還沒跑過那支腳本）import 會失敗，此處吞掉例外——任何缺 "hans" 的
key，既有的 t()/status_label() 容錯邏輯會自動退回繁體 zh，不會 500。
"""
from urllib.parse import urlencode
from flask import g, request

LANGS = ("zh", "hans", "en", "th")
DEFAULT_LANG = "zh"
LANG_NAMES = {"zh": "中文", "hans": "简体", "en": "EN", "th": "ไทย"}
HTML_LANG = {"zh": "zh-Hant", "hans": "zh-Hans", "en": "en", "th": "th"}
# 語言切換器裡，zh/hans 兩個要合併成一個「中文」下拉選單顯示的子選項名稱
# （跟 LANG_NAMES["zh"]="中文" 不同——那個是給其他地方讀取單一語言標籤用的）
ZH_VARIANT_NAMES = {"zh": "繁體", "hans": "简体"}


def resolve_lang() -> str:
    q = (request.args.get("lang") or "").lower()
    if q in LANGS:
        return q
    c = (request.cookies.get("lang") or "").lower()
    if c in LANGS:
        return c
    return DEFAULT_LANG


def t(key: str) -> str:
    m = STRINGS.get(key)
    if not m:
        return key
    lang = getattr(g, "lang", DEFAULT_LANG)
    return m.get(lang) or m.get(DEFAULT_LANG) or key


def unit_book(n: int) -> str:
    """書籍單位量詞。英文有單複數之分（1 book / 2 books），中/泰文無此問題。"""
    lang = getattr(g, "lang", DEFAULT_LANG)
    if lang == "en":
        return "book" if n == 1 else "books"
    m = STRINGS.get("unit_book", {})
    return m.get(lang) or m.get(DEFAULT_LANG) or "unit_book"


def status_label(status: str) -> str:
    m = STATUS.get(status)
    if not m:
        return status
    lang = getattr(g, "lang", DEFAULT_LANG)
    return m.get(lang) or status


def lang_switch():
    """當前頁切換到各語言的鏈接，供模板渲染切換器。
    zh/hans 兩項多帶一個 group="zh" 標記，模板據此把它們收進同一個「中文」
    下拉選單；en/th 沒有 group，維持原本的平行連結。"""
    args = request.args.to_dict(flat=True)
    cur = getattr(g, "lang", DEFAULT_LANG)
    out = []
    for code in LANGS:
        a = dict(args)
        a["lang"] = code
        out.append({
            "code": code,
            "name": ZH_VARIANT_NAMES.get(code, LANG_NAMES[code]),
            "group": "zh" if code in ZH_VARIANT_NAMES else None,
            "url": request.path + "?" + urlencode(a),
            "active": code == cur,
        })
    return out


# ---- 狀態（數據值保持中文 key，僅顯示翻譯）----
STATUS = {
    "終稿 S":     {"zh": "終稿 S", "en": "Final S", "th": "ฉบับสมบูรณ์ S"},
    "已歸檔":     {"zh": "已歸檔", "en": "Archived", "th": "จัดเก็บแล้ว"},
    "校對中":     {"zh": "校對中", "en": "In review", "th": "กำลังตรวจทาน"},
    "OCR 完成":   {"zh": "OCR 完成", "en": "OCR done", "th": "OCR เสร็จ"},
    "雙源OCR+Opus終判": {"zh": "雙源OCR+Opus終判", "en": "Dual-source OCR · Opus-adjudicated", "th": "OCR สองแหล่ง · ตัดสินโดย Opus"},
    "學習版":     {"zh": "學習版", "en": "Study edition", "th": "ฉบับเรียน"},
}


STRINGS = {
    # ---- 品牌 ----
    # 260807 QA 掃描發現：SITE_SUBTITLE 原本在 config.py 寫死中文，382 個頁面實例
    # 不論語言一律顯示中文副標題，是掃描裡影響面最大的一條。वाणी（梵語「言語」）
    # 保留原文不譯（品牌元素，同 logo 待遇），只譯後半的內容描述。
    "site_subtitle": {"zh": "वाणी · 梵典語料庫", "en": "वाणी · Sanskrit Corpus",
                       "th": "वाणी · คลังข้อมูลสันสกฤต"},

    # ---- 導航 / chrome ----
    "nav_progress":     {"zh": "進度", "en": "Progress", "th": "ความคืบหน้า"},
    "nav_library":      {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "nav_capsule":      {"zh": "膠囊庫", "en": "Capsules", "th": "คลังแคปซูล"},
    "nav_hindi":        {"zh": "印地語", "en": "Hindi", "th": "ภาษาฮินดี"},
    "nav_dictionaries": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "nav_reader":       {"zh": "解析閱讀", "en": "Reader", "th": "อ่านวิเคราะห์"},
    "nav_search":       {"zh": "語義檢索", "en": "Search", "th": "ค้นหา"},
    "nav_vidyut":       {"zh": "Vidyut 斷詞", "en": "Vidyut", "th": "Vidyut"},
    "nav_refs":         {"zh": "參考書", "en": "Reference", "th": "หนังสืออ้างอิง"},
    "nav_qid":          {"zh": "引文溯源", "en": "Find Quote", "th": "ค้นหาที่มา"},

    # ---- 語義檢索 ----
    "search_pagetitle":  {"zh": "語義檢索", "en": "Semantic Search", "th": "ค้นหาเชิงความหมาย"},
    "search_kicker":     {"zh": "754,726 句 · 270 部 DCS 語料", "en": "754,726 sentences · 270 DCS works", "th": "754,726 ประโยค · 270 คัมภีร์ DCS"},
    "search_h":          {"zh": "語義檢索", "en": "Semantic Search", "th": "ค้นหาเชิงความหมาย"},
    "search_lede":       {"zh": "用英文描述概念,或直接輸入 IAST 梵語詞,在全部 DCS 原典中檢索語義相近的段落。三路融合:句級語義+段落級語義+詞面匹配。", "en": "Describe a concept in English, or type IAST Sanskrit terms, to find semantically similar passages across the DCS corpus. Three-way fusion: sentence-level, passage-level, and lemma match.", "th": "พิมพ์แนวคิดเป็นภาษาอังกฤษหรือคำสันสกฤต IAST เพื่อค้นหาข้อความที่มีความหมายใกล้เคียงในคลัง DCS ทั้งหมด ผสานสามทาง: ความหมายระดับประโยค + ความหมายระดับย่อหน้า + การจับคู่คำตรงตัว"},
    "search_placeholder": {"zh": "例:wherever there is craving, there is sorrow / tṛṣṇā duḥkha", "en": "e.g. wherever there is craving, there is sorrow / tṛṣṇā duḥkha", "th": "เช่น wherever there is craving, there is sorrow / tṛṣṇā duḥkha"},
    "search_btn":        {"zh": "檢索", "en": "Search", "th": "ค้นหา"},
    "search_nofilter":   {"zh": "包含語法書、祭儀、曆算文獻(默認排除)", "en": "Include grammar, ritual and astronomy texts (excluded by default)", "th": "รวมตำราไวยากรณ์ พิธีกรรม และโหราศาสตร์ (ปกติไม่รวม)"},
    "search_running":    {"zh": "檢索中…(查詢編碼約需數秒)", "en": "Searching… (query encoding takes a few seconds)", "th": "กำลังค้นหา… (การเข้ารหัสคำค้นใช้เวลาไม่กี่วินาที)"},
    "search_nres":       {"zh": "條結果", "en": "results", "th": "ผลลัพธ์"},
    "search_none":       {"zh": "沒有找到結果", "en": "No results", "th": "ไม่พบผลลัพธ์"},
    "search_err":        {"zh": "檢索服務暫不可用", "en": "Search service unavailable", "th": "บริการค้นหาไม่พร้อมใช้งาน"},
    "search_degraded_lexical": {"zh": "語義檢索暫不可用；以下僅為 IAST 詞面匹配", "en": "Semantic search is temporarily unavailable; these are IAST lemma matches only", "th": "การค้นหาเชิงความหมายไม่พร้อมใช้งานชั่วคราว ผลลัพธ์นี้จับคู่คำ IAST เท่านั้น"},
    "search_degraded_none": {"zh": "語義檢索暫不可用；IAST 詞面也沒有找到結果", "en": "Semantic search is temporarily unavailable; no IAST lemma match was found", "th": "การค้นหาเชิงความหมายไม่พร้อมใช้งานชั่วคราว และไม่พบคำ IAST ที่ตรงกัน"},
    "search_degraded_unavailable": {"zh": "語義檢索暫不可用；查詢沒有可用的 IAST 詞面詞，請稍後重試", "en": "Semantic search is temporarily unavailable; this query has no usable IAST lemma, so please retry later", "th": "การค้นหาเชิงความหมายไม่พร้อมใช้งานชั่วคราว และคำค้นนี้ไม่มีคำ IAST ที่ใช้ค้นหาได้ โปรดลองอีกครั้งภายหลัง"},
    "search_reason_encoder_timeout": {"zh": "編碼器超時", "en": "encoder timed out", "th": "ตัวเข้ารหัสหมดเวลา"},
    "search_reason_encoder_unavailable": {"zh": "編碼器連接失敗或返回無效", "en": "encoder unavailable or returned invalid data", "th": "ตัวเข้ารหัสไม่พร้อมใช้งานหรือส่งข้อมูลไม่ถูกต้อง"},
    "search_reason_encoder_busy": {"zh": "編碼器忙碌", "en": "encoder busy", "th": "ตัวเข้ารหัสไม่ว่าง"},
    "search_reason_encoder_request_rejected": {"zh": "查詢超出編碼器限制", "en": "query exceeds encoder limits", "th": "คำค้นเกินขีดจำกัดของตัวเข้ารหัส"},
    "search_reason_encoder_circuit_open": {"zh": "最近編碼失敗，暫停重試", "en": "retry paused after a recent encoder failure", "th": "พักการลองใหม่หลังจากตัวเข้ารหัสล้มเหลว"},
    "search_path_sent":  {"zh": "句", "en": "sent", "th": "ประโยค"},
    "search_path_pass":  {"zh": "段", "en": "pass", "th": "ย่อหน้า"},
    "search_path_lemma": {"zh": "詞", "en": "lemma", "th": "ศัพท์"},

    "vidyut_pagetitle": {"zh": "Vidyut 斷詞", "en": "Vidyut Segmentation", "th": "ตัดคำ Vidyut"},
    "vidyut_kicker":    {"zh": "ambuda-org · Rust 梵語 NLP", "en": "ambuda-org · Rust Sanskrit NLP", "th": "ambuda-org · Rust Sanskrit NLP"},
    "vidyut_h":         {"zh": "Vidyut 連寫斷詞", "en": "Vidyut Sandhi Segmentation", "th": "การตัดคำสนธิ Vidyut"},
    "vidyut_lede":      {"zh": "貼一句連寫梵語文本(IAST),自動拆分詞界並標註詞法(格位/時態等)。⚠ 這是 ambuda-org 官方標註的 experimental 功能,準確率不保證,複雜句/長句尤其容易切錯——僅供輔助參考,不能取代逐詞查詢或 Heritage 分析。", "en": "Paste a line of sandhi-joined Sanskrit (IAST) to auto-split word boundaries with morphological tags (case/tense/etc). ⚠ This is marked experimental by ambuda-org itself — accuracy is not guaranteed, especially on longer/complex sentences. Use as a rough aid, not a replacement for word-by-word lookup or Heritage analysis.", "th": "วางประโยคสันสกฤตแบบสนธิ (IAST) เพื่อตัดคำอัตโนมัติพร้อมป้ายไวยากรณ์ ⚠ ฟีเจอร์นี้ ambuda-org ระบุว่าเป็น experimental ความแม่นยำไม่รับประกัน โดยเฉพาะประโยคยาว/ซับซ้อน ใช้เป็นตัวช่วยคร่าวๆ เท่านั้น"},
    "vidyut_placeholder": {"zh": "例:dharmakṣetre kurukṣetre samavetā yuyutsavaḥ", "en": "e.g. dharmakṣetre kurukṣetre samavetā yuyutsavaḥ", "th": "เช่น dharmakṣetre kurukṣetre samavetā yuyutsavaḥ"},
    "vidyut_btn":       {"zh": "斷詞", "en": "Segment", "th": "ตัดคำ"},
    "vidyut_meter_btn": {"zh": "順便試格律辨識", "en": "Also try meter ID", "th": "ลองระบุฉันทลักษณ์ด้วย"},
    "vidyut_running":   {"zh": "分析中…", "en": "Analysing…", "th": "กำลังวิเคราะห์…"},
    "vidyut_none":      {"zh": "沒有解析出結果", "en": "No tokens found", "th": "ไม่พบผลลัพธ์"},
    "vidyut_err":       {"zh": "Vidyut 服務暫不可用", "en": "Vidyut service unavailable", "th": "บริการ Vidyut ไม่พร้อมใช้งาน"},
    "vidyut_meter_none": {"zh": "未辨識出格律(chandas 模塊本身也是實驗性質,常見於非標準格律或斷句不準)", "en": "No meter identified (chandas is itself experimental — common with non-standard metres or imperfect line breaks)", "th": "ไม่พบฉันทลักษณ์ (โมดูล chandas เองก็เป็น experimental)"},
    "vidyut_run_btn":   {"zh": "執行", "en": "Run", "th": "รัน"},
    "vidyut_lipi_h":    {"zh": "1. 轉寫 (vidyut.lipi)", "en": "1. Transliteration (vidyut.lipi)", "th": "1. การถอดอักษร (vidyut.lipi)"},
    "vidyut_lipi_note": {"zh": "支援 IAST/SLP1/天城體/HK 等多種轉寫方案互轉,不需語言資料,永遠可用。", "en": "Converts between IAST/SLP1/Devanāgarī/HK and other schemes; no linguistic data needed, always available.", "th": "แปลงระหว่าง IAST/SLP1/เทวนาครี/HK ฯลฯ ไม่ต้องใช้ข้อมูลภาษา ใช้ได้เสมอ"},
    "vidyut_cheda_h":   {"zh": "2. 連寫斷詞 (vidyut.cheda)", "en": "2. Sandhi Segmentation (vidyut.cheda)", "th": "2. การตัดคำสนธิ (vidyut.cheda)"},
    "vidyut_chandas_h": {"zh": "3. 格律辨識 (vidyut.chandas)", "en": "3. Meter Identification (vidyut.chandas)", "th": "3. การระบุฉันทลักษณ์ (vidyut.chandas)"},
    "vidyut_sandhi_h":  {"zh": "4. 連音拆分 (vidyut.sandhi)", "en": "4. Sandhi Splitting (vidyut.sandhi)", "th": "4. การแยกสนธิ (vidyut.sandhi)"},
    "vidyut_sandhi_note": {"zh": "低階連音規則引擎:列出單詞內每個位置在語音上合法的所有拆法(不驗證是否為真實詞,示範原理用)。", "en": "Low-level sandhi rule engine: lists every phonetically valid split at each position in a word (not lexicon-checked — demonstrates the mechanism).", "th": "เครื่องมือกฎสนธิระดับล่าง: แสดงการแยกที่ถูกต้องทางเสียงในทุกตำแหน่ง (ไม่ตรวจสอบว่าเป็นคำจริง)"},
    "vidyut_kosha_h":   {"zh": "5. 詞典查詢 (vidyut.kosha)", "en": "5. Dictionary Lookup (vidyut.kosha)", "th": "5. การค้นหาพจนานุกรม (vidyut.kosha)"},
    "vidyut_kosha_note": {"zh": "輸入一個已變位/變格的表面形(如 gacchati),反查詞幹與完整語法分析——近億詞的壓縮詞典。", "en": "Enter an already-inflected surface form (e.g. gacchati) to look up its stem and full grammatical analysis — a compact dictionary of nearly 100M words.", "th": "ป้อนรูปคำที่ผันแล้ว (เช่น gacchati) เพื่อค้นหารากศัพท์และการวิเคราะห์ไวยากรณ์"},
    "vidyut_prakriya_h": {"zh": "6. 詞形生成 (vidyut.prakriya)", "en": "6. Word Generation (vidyut.prakriya)", "th": "6. การสร้างรูปคำ (vidyut.prakriya)"},
    "vidyut_prakriya_note": {"zh": "輸入詞根(簡體,如 gam/BU/kf)+ 想要的時態人稱數,按《八章書》規則衍生動詞形式。⚠ 只支援站上詞典已收錄的詞根,冷門詞根可能查無。", "en": "Enter a root (plain spelling, e.g. gam/bhū/kṛ) plus desired tense/person/number to derive the verb form per Pāṇinian rules. ⚠ Only roots present in the bundled dictionary are supported — obscure roots may not be found.", "th": "ป้อนรากศัพท์ (เช่น gam/BU/kf) พร้อมกาล/บุรุษ/พจน์ที่ต้องการ เพื่อสร้างรูปกริยาตามกฎไวยากรณ์ปาณินี"},

    # ---- 參考書語義檢索 ----
    "refs_pagetitle":  {"zh": "參考書檢索", "en": "Reference Search", "th": "ค้นหาหนังสืออ้างอิง"},
    "refs_kicker":     {"zh": "13,954 條目 · 10 部語法書與詞源詞典", "en": "13,954 entries · 10 grammars & etymological dictionaries", "th": "13,954 รายการ · ไวยากรณ์และพจนานุกรมนิรุกติศาสตร์ 10 เล่ม"},
    "refs_h":          {"zh": "參考書語義檢索", "en": "Reference Library Search", "th": "ค้นหาหนังสืออ้างอิงเชิงความหมาย"},
    "refs_lede":       {"zh": "在二手參考文獻(Mayrhofer 詞源詞典、Wackernagel/Renou 語法、Lanman 讀本、Salomon 碑銘學等)中按語義跨卷檢索。中/英/德/法/IAST 皆可。", "en": "Semantic cross-volume search over secondary reference works (Mayrhofer's etymological dictionary, Wackernagel/Renou grammars, Lanman's reader, Salomon's epigraphy, etc.). Query in Chinese, English, German, French, or IAST.", "th": "ค้นหาเชิงความหมายข้ามเล่มในหนังสืออ้างอิง (พจนานุกรมนิรุกติศาสตร์ของ Mayrhofer, ไวยากรณ์ Wackernagel/Renou, หนังสืออ่านของ Lanman, จารึกวิทยาของ Salomon ฯลฯ) พิมพ์เป็นจีน อังกฤษ เยอรมัน ฝรั่งเศส หรือ IAST"},
    "refs_placeholder": {"zh": "例:cerebralization after sibilant / locative singular i-stems / étymologie de la racine", "en": "e.g. cerebralization after sibilant / locative singular i-stems / étymologie de la racine", "th": "เช่น cerebralization after sibilant / locative singular i-stems / étymologie de la racine"},
    "refs_allbooks":   {"zh": "全部書", "en": "All books", "th": "ทุกเล่ม"},
    "refs_btn":        {"zh": "檢索", "en": "Search", "th": "ค้นหา"},
    "refs_running":    {"zh": "檢索中…", "en": "Searching…", "th": "กำลังค้นหา…"},
    "refs_nres":       {"zh": "條結果", "en": "results", "th": "ผลลัพธ์"},
    "refs_none":       {"zh": "沒有找到結果(換個說法試試)", "en": "No results (try rephrasing)", "th": "ไม่พบผลลัพธ์"},
    "refs_err":        {"zh": "檢索服務暫不可用", "en": "Search service unavailable", "th": "บริการค้นหาไม่พร้อมใช้งาน"},
    # ---- 引文溯源(quotation identifier) ----
    "qid_pagetitle":  {"zh": "引文溯源", "en": "Quotation Identifier", "th": "ค้นหาที่มาของคำคม"},
    "qid_kicker":     {"zh": "貼上半記得的偈頌 · 找出處", "en": "Paste a half-remembered verse · find its source", "th": "วางบทกลอนที่จำได้บางส่วน · หาที่มา"},
    "qid_h":          {"zh": "引文溯源", "en": "Quotation Identifier", "th": "ค้นหาที่มาของคำคม"},
    "qid_lede":       {"zh": "跟語義檢索不同：這裏找的是原文出處,不是意思相近的段落。天城體、IAST(帶不帶變音符皆可)、Harvard-Kyoto 都能貼。就算引文有訛變、漏字、詞序調換也能試着找。", "en": "Different job from semantic search: this finds the SOURCE passage, not passages with similar meaning. Paste Devanagari, IAST (with or without diacritics), or Harvard-Kyoto. Tolerates some corruption, missing words, or reordering.", "th": "ต่างจากการค้นหาเชิงความหมาย: นี่คือการหาต้นฉบับ ไม่ใช่ข้อความที่มีความหมายคล้ายกัน วางได้ทั้งเทวนาครี, IAST (มีหรือไม่มีเครื่องหมายเสียงก็ได้), หรือ Harvard-Kyoto รองรับข้อความที่คลาดเคลื่อน ขาดคำ หรือสลับลำดับคำได้บ้าง"},
    "qid_placeholder": {"zh": "貼上偈頌…", "en": "Paste a verse…", "th": "วางบทกลอน…"},
    "qid_btn":        {"zh": "查出處", "en": "Find source", "th": "ค้นหาที่มา"},
    "qid_running":    {"zh": "搜尋中…", "en": "Searching…", "th": "กำลังค้นหา…"},
    "qid_nres":       {"zh": "個候選出處", "en": "candidate sources", "th": "แหล่งที่มาที่เป็นไปได้"},
    "qid_none":       {"zh": "沒有找到候選出處", "en": "No candidate sources found", "th": "ไม่พบแหล่งที่มาที่เป็นไปได้"},
    "qid_err":        {"zh": "檢索服務暫不可用", "en": "Search service unavailable", "th": "บริการค้นหาไม่พร้อมใช้งาน"},
    "nav_achievements": {"zh": "成果", "en": "Achievements", "th": "ผลงาน"},
    "nav_cost":         {"zh": "成本", "en": "Cost", "th": "ต้นทุน"},
    "lw_allconf":       {"zh": "— 全部置信 —", "en": "— All confidence —", "th": "— ทุกระดับความเชื่อมั่น —"},
    "lw_searchbtn":     {"zh": "搜索", "en": "Search", "th": "ค้นหา"},
    "cost_empty":       {"zh": "（暫無成本報告）", "en": "(No cost reports yet)", "th": "(ยังไม่มีรายงานต้นทุน)"},
    "cost_spent_h":     {"zh": "實際支出", "en": "Actual spend", "th": "ค่าใช้จ่ายจริง"},
    "cost_spent_lede":  {"zh": "按供應商發票逐筆列出，非估算。", "en": "Itemised from real vendor invoices — not an estimate.", "th": "รายการตามใบแจ้งหนี้จริงของผู้ให้บริการ ไม่ใช่การประมาณการ"},
    "cost_avoided_h":   {"zh": "規避的計量費用（估算）", "en": "Metered cost avoided (estimate)", "th": "ค่าใช้จ่ายที่หลีกเลี่ยงได้ (ประมาณการ)"},
    "cost_avoided_lede":{"zh": "若同等工作量改走按量計費 API，粗估的對照值——詳情見下方各項報告。", "en": "A rough counterfactual — what the same work would have cost at metered API rates. Details in the reports below.", "th": "ค่าประมาณการเทียบเท่าหากใช้ API แบบจ่ายตามการใช้งาน — รายละเอียดในรายงานด้านล่าง"},
    "cost_col_vendor":  {"zh": "供應商", "en": "Vendor", "th": "ผู้ให้บริการ"},
    "cost_col_note":    {"zh": "用途", "en": "Purpose", "th": "วัตถุประสงค์"},
    "cost_col_invoices":{"zh": "發票數", "en": "Invoices", "th": "จำนวนใบแจ้งหนี้"},
    "cost_col_total":   {"zh": "小計", "en": "Total", "th": "ยอดรวม"},
    "cost_grand_total": {"zh": "合計", "en": "Grand total", "th": "ยอดรวมทั้งหมด"},
    "cost_view_detail": {"zh": "查看明細 →", "en": "View detail →", "th": "ดูรายละเอียด →"},
    "cost_vendor_back": {"zh": "← 返回成本總覽", "en": "← Back to cost overview", "th": "← กลับไปหน้าภาพรวม"},
    "cost_col_date":    {"zh": "日期", "en": "Date", "th": "วันที่"},
    "cost_col_desc":    {"zh": "說明", "en": "Description", "th": "รายละเอียด"},
    "cost_col_amount":  {"zh": "金額", "en": "Amount", "th": "จำนวนเงิน"},
    "cost_col_download":{"zh": "發票", "en": "Invoice", "th": "ใบแจ้งหนี้"},
    "cost_download_admin_only": {"zh": "（僅 admin/creator 可下載原始 PDF）", "en": "(raw PDF download: admin/creator only)", "th": "(ดาวน์โหลด PDF ต้นฉบับ: admin/creator เท่านั้น)"},
    "cost_download_btn":{"zh": "下載", "en": "Download", "th": "ดาวน์โหลด"},
    "cost_reports_h":   {"zh": "各項任務詳細報告", "en": "Per-task detailed reports", "th": "รายงานรายละเอียดแต่ละงาน"},
    "cost_dup_h":       {"zh": "⚠ 疑似重複扣款，建議核對", "en": "⚠ Possible duplicate charges — worth checking", "th": "⚠ อาจมีการเรียกเก็บซ้ำ ควรตรวจสอบ"},
    "cost_dup_line":    {"zh": "{vendor}：{count} 筆 {amount} {currency}，日期 {dates}（發票號 {ids}）——可能是重覆計費，也可能是正常的多筆訂閱，建議對照信用卡帳單核實。",
                          "en": "{vendor}: {count} charges of {amount} {currency} on {dates} (invoice IDs {ids}) — may be a genuine duplicate bill, or just multiple legitimate subscriptions. Worth checking against the card statement.",
                          "th": "{vendor}: {count} รายการ {amount} {currency} วันที่ {dates} (เลขที่ใบแจ้งหนี้ {ids}) — อาจเป็นการเรียกเก็บซ้ำจริง หรือเป็นการสมัครสมาชิกหลายรายการที่ถูกต้อง ควรตรวจสอบกับใบแจ้งยอดบัตร"},
    "cost_monthly_h":   {"zh": "每月支出走勢（按供應商分色）", "en": "Monthly spend by vendor", "th": "ค่าใช้จ่ายรายเดือนแยกตามผู้ให้บริการ"},
    "cost_runrate_h":   {"zh": "目前花錢步調（估算）", "en": "Current run rate (estimate)", "th": "อัตราการใช้จ่ายปัจจุบัน (ประมาณการ)"},
    "cost_runrate_lede":{"zh": "以近期發票估算的月度等效值：訂閱按最近一期金額計，年繳按 ÷12 攤銷，按量計費按已滿月份均值——非精確預測。",
                          "en": "Monthly-equivalent estimate from recent invoices: subscriptions use the latest invoice, annual plans are amortised ÷12, metered vendors use the average of complete months — not a precise forecast.",
                          "th": "ประมาณการรายเดือนจากใบแจ้งหนี้ล่าสุด: การสมัครสมาชิกใช้ใบแจ้งหนี้ล่าสุด รายปีหารเฉลี่ย 12 เดือน ผู้ให้บริการแบบจ่ายตามการใช้งานใช้ค่าเฉลี่ยของเดือนที่ครบสมบูรณ์ — ไม่ใช่การพยากรณ์ที่แม่นยำ"},
    "cost_runrate_monthly": {"zh": "月度", "en": "Monthly", "th": "รายเดือน"},
    "cost_runrate_annual":  {"zh": "年度推算", "en": "Annualised", "th": "คาดการณ์รายปี"},
    "cost_runrate_basis_latest_invoice": {"zh": "以最近一期為準", "en": "latest invoice", "th": "อิงใบแจ้งหนี้ล่าสุด"},
    "cost_runrate_basis_annual_amortized": {"zh": "年繳÷12攤銷", "en": "annual ÷12", "th": "รายปีหาร 12"},
    "cost_runrate_basis_metered_avg": {"zh": "已滿月份均值", "en": "avg. of complete months", "th": "ค่าเฉลี่ยเดือนที่ครบ"},
    "cost_runrate_basis_single_point": {"zh": "僅單筆數據，僅供參考", "en": "single data point — rough only", "th": "ข้อมูลจุดเดียว — เป็นเพียงการประมาณคร่าวๆ"},
    "cost_committed_h": {"zh": "固定訂閱 vs. 按量計費", "en": "Committed subscriptions vs. metered", "th": "ค่าสมัครสมาชิกประจำ vs. จ่ายตามการใช้งาน"},
    "cost_committed_lede": {"zh": "固定訂閱是即使停工也持續產生的「底線」支出；按量計費隨用量增減，可隨時收放。",
                             "en": "Committed subscriptions are the \"floor\" spend that continues even if work stops; metered spend scales with actual use and can be throttled anytime.",
                             "th": "ค่าสมัครสมาชิกประจำคือค่าใช้จ่าย \"พื้นฐาน\" ที่เกิดขึ้นต่อเนื่องแม้หยุดทำงาน ส่วนแบบจ่ายตามการใช้งานปรับขึ้นลงตามการใช้จริงและหยุดได้ทุกเมื่อ"},
    "cost_committed":   {"zh": "固定訂閱", "en": "Committed", "th": "ค่าสมัครสมาชิกประจำ"},
    "cost_metered":     {"zh": "按量計費", "en": "Metered", "th": "จ่ายตามการใช้งาน"},
    "cost_concentration": {"zh": "{vendor} 佔總支出 {pct}%", "en": "{vendor} accounts for {pct}% of total spend", "th": "{vendor} คิดเป็น {pct}% ของค่าใช้จ่ายทั้งหมด"},
    "cost_ledger_h": {"zh": "逐筆台賬", "en": "Ledger", "th": "บัญชีรายการ"},
    "cost_overview_h": {"zh": "整體概況", "en": "Overview", "th": "ภาพรวม"},
    "cost_composition_h": {"zh": "供應商構成", "en": "By vendor", "th": "แยกตามผู้ให้บริการ"},
    "cost_col_share": {"zh": "佔比", "en": "Share", "th": "สัดส่วน"},
    "cost_col_monthly_equiv": {"zh": "月度等效", "en": "Monthly equiv.", "th": "เทียบเท่ารายเดือน"},
    "cost_billing_monthly": {"zh": "月訂閱", "en": "monthly sub", "th": "สมาชิกรายเดือน"},
    "cost_billing_annual": {"zh": "年訂閱", "en": "annual sub", "th": "สมาชิกรายปี"},
    "cost_billing_metered": {"zh": "按量", "en": "metered", "th": "ตามการใช้งาน"},
    "cost_month_subtotal": {"zh": "月小計", "en": "month subtotal", "th": "ยอดรวมเดือน"},
    "cost_col_settled": {"zh": "結算狀態", "en": "Settled", "th": "สถานะการชำระ"},
    "cost_col_payer": {"zh": "支付者", "en": "Payer", "th": "ผู้จ่าย"},
    "cost_settled_yes": {"zh": "已結算", "en": "Settled", "th": "ชำระแล้ว"},
    "cost_settled_no": {"zh": "未結算", "en": "Unsettled", "th": "ยังไม่ชำระ"},
    "cost_payer_fund": {"zh": "資助方", "en": "Fund", "th": "กองทุน"},
    "cost_status_saving": {"zh": "儲存中…", "en": "Saving…", "th": "กำลังบันทึก…"},
    "cost_status_saved": {"zh": "已儲存", "en": "Saved", "th": "บันทึกแล้ว"},
    "cost_status_error": {"zh": "儲存失敗，重試", "en": "Save failed, retry", "th": "บันทึกล้มเหลว ลองใหม่"},
    "nav_roadmap":      {"zh": "進行中", "en": "Roadmap", "th": "แผนงาน"},
    "nav_loanwords":    {"zh": "泰梵借詞", "en": "Thai–Skt", "th": "คำยืมสันสกฤต"},
    "nav_about":        {"zh": "理念", "en": "Methodology", "th": "วิธีการศึกษา"},
    "nav_contact":      {"zh": "留言板", "en": "Contact", "th": "ติดต่อ"},

    # ---- 主題欄目（外部開放語料的預留入口）----
    "nav_vedic":        {"zh": "吠陀", "en": "Vedic", "th": "พระเวท"},
    "nav_buddhist":     {"zh": "佛典", "en": "Buddhist", "th": "คัมภีร์พุทธ"},
    "nav_grammar":      {"zh": "文法", "en": "Grammar", "th": "ไวยากรณ์"},
    "kale_pagetitle":   {"zh": "Kale 梵語文法泰譯", "en": "Kale's Sanskrit Grammar (Thai)", "th": "ไวยากรณ์สันสกฤตของ Kale (ฉบับภาษาไทย)"},
    "kale_lede":        {
        "zh": "取自 M. R. Kale《A Higher Sanskrit Grammar》（第 7 版，1931，公有領域）的 184 條語法點，以泰語重新闡述、附梵語例詞與 Kale 原書節號。",
        "en": "184 grammar points drawn from M. R. Kale's A Higher Sanskrit Grammar (7th ed., 1931, public domain) — original Thai exposition with Sanskrit examples, cross-referenced to Kale's own section numbers.",
        "th": "ไวยากรณ์สันสกฤต 184 ข้อ เรียบเรียงจาก M. R. Kale, A Higher Sanskrit Grammar (พิมพ์ครั้งที่ 7, ค.ศ. 1931, สาธารณสมบัติ) — อธิบายเป็นภาษาไทยต้นฉบับ พร้อมตัวอย่างภาษาสันสกฤตและเลขมาตราอ้างอิงตามต้นฉบับ Kale",
    },
    "kale_search_ph":   {"zh": "搜尋語法點…", "en": "Search grammar points…", "th": "ค้นหาข้อไวยากรณ์…"},
    "kale_colophon":    {
        "zh": "Kale 原書（1931）作者身故於出版之前，於泰國（歿後 50 年）、印度（60 年）及歐盟等法域已進入公有領域；本頁的泰語闡述與例句編排為原創，非逐句翻譯。詞彙選用已對照泰語梵語教材語料核實，尚待母語者最終審定；歡迎透過「意見板」回報用字或內容問題。",
        "en": "Kale's original (1931) was published after the author's death and is public domain in Thailand (life+50), India (life+60), and EU jurisdictions. The Thai exposition and example selection here are an original composition, not a line-by-line translation. Terminology has been checked against a corpus of Thai Sanskrit textbooks but awaits final native-speaker review — please use the feedback board to flag anything that reads oddly.",
        "th": "ต้นฉบับของ Kale (ค.ศ. 1931) ตีพิมพ์หลังผู้แต่งถึงแก่กรรม จึงเป็นสาธารณสมบัติแล้วในไทย (50 ปีหลังมรณกรรม) อินเดีย (60 ปี) และเขตอียู เนื้อหาภาษาไทยในหน้านี้เป็นการเรียบเรียงต้นฉบับ ไม่ใช่การแปลตรงตัว คำศัพท์ได้ตรวจสอบกับคลังตำราสันสกฤตภาษาไทยแล้ว แต่ยังรอการตรวจทานขั้นสุดท้ายจากเจ้าของภาษา — หากพบคำหรือเนื้อหาที่ไม่เป็นธรรมชาติ กรุณาแจ้งผ่านกระดานความคิดเห็น",
    },
    "hub_status_planned": {"zh": "籌備中", "en": "Planned", "th": "กำลังเตรียม"},
    "hub_status_partial": {"zh": "部分上線", "en": "Partial", "th": "บางส่วน"},
    "hub_status_live":    {"zh": "已上線", "en": "Live", "th": "พร้อมใช้"},
    "hub_brings":       {"zh": "帶來", "en": "Adds", "th": "เพิ่ม"},
    "hub_license":      {"zh": "授權", "en": "License", "th": "สัญญาอนุญาต"},
    "hub_source":       {"zh": "來源站", "en": "Source", "th": "แหล่งข้อมูล"},
    "hub_enter":        {"zh": "進入讀本", "en": "Open reader", "th": "เปิดอ่าน"},
    # ---- 工具介紹（學習工具配置教程視頻）----
    "nav_tools":        {"zh": "工具介紹", "en": "Study Tools", "th": "เครื่องมือเรียน"},
    "tools_related":    {"zh": "相關", "en": "Related", "th": "ที่เกี่ยวข้อง"},
    "tools_watch":      {"zh": "在 YouTube 觀看", "en": "Watch on YouTube", "th": "ดูบน YouTube"},
    "tools_guide":      {"zh": "看圖文教程", "en": "Read the guide", "th": "อ่านคู่มือภาพ"},
    "tools_pdf":        {"zh": "下載原版 PDF", "en": "Download PDF", "th": "ดาวน์โหลด PDF"},
    "tools_visit":      {"zh": "前往官網", "en": "Visit site", "th": "ไปที่เว็บไซต์"},
    # ---- 巴利讀本（SuttaCentral 三語段落對齊）----
    "pali_h":           {"zh": "巴利讀本", "en": "Pali Reader", "th": "อ่านบาลี"},
    "pali_lede":        {"zh": "段落對齊的巴利—泰—英三語讀本，數據來自 SuttaCentral（CC0 公版）。右上角可隱藏某一語言層。", "en": "A segment-aligned Pali–Thai–English reader; data from SuttaCentral (CC0 public domain). Hide a language layer at the top right.", "th": "คลังอ่านสามภาษา บาลี–ไทย–อังกฤษ แบบจัดเรียงตามท่อน ข้อมูลจาก SuttaCentral (CC0 สาธารณสมบัติ) ซ่อนภาษาใดภาษาหนึ่งได้ที่มุมขวาบน"},
    "pali_segments":    {"zh": "段", "en": "segments", "th": "ท่อน"},
    "pali_show_th":     {"zh": "泰譯", "en": "Thai", "th": "ไทย"},
    "pali_show_en":     {"zh": "英譯", "en": "English", "th": "อังกฤษ"},
    "pali_source":      {"zh": "來源", "en": "Source", "th": "แหล่งที่มา"},
    "pali_source_note": {"zh": "全部文本為 SuttaCentral 的 CC0 公有領域數據（根本巴利＝Mahāsaṅgīti 版；泰譯＝dhiranandi；英譯＝Bhikkhu Sujato）。此為佛典欄目首批試點，後續按同法擴充。", "en": "All texts are CC0 public-domain data from SuttaCentral (root Pali = Mahāsaṅgīti; Thai = dhiranandi; English = Bhikkhu Sujato). This is the first pilot of the Buddhist section; more will be added the same way.", "th": "ข้อความทั้งหมดเป็นข้อมูลสาธารณสมบัติ CC0 จาก SuttaCentral (บาลีต้นฉบับ = Mahāsaṅgīti; ไทย = dhiranandi; อังกฤษ = Bhikkhu Sujato) นี่คือชุดนำร่องแรกของหมวดคัมภีร์พุทธ จะเพิ่มเติมด้วยวิธีเดียวกัน"},
    # ---- Spoken Sanskrit 教學視頻(梵/泰/英同步字幕) ----
    "nav_spoken":       {"zh": "口語梵語課", "en": "Spoken Sanskrit", "th": "สันสกฤตภาษาพูด"},
    "sp_lede":          {"zh": "120課口語梵語教學視頻，梵語原句可點擊查詞，逐句同步泰語／英語譯文。", "en": "120 spoken-Sanskrit teaching lessons with word-clickable Sanskrit and synced Thai/English translation.", "th": "บทเรียนภาษาสันสกฤตแบบพูด 120 บท คำสันสกฤตคลิกดูความหมายได้ พร้อมคำแปลไทย/อังกฤษที่ซิงค์ตามประโยค"},
    "sp_prev":          {"zh": "上一課", "en": "Previous", "th": "บทก่อนหน้า"},
    "sp_next":          {"zh": "下一課", "en": "Next", "th": "บทถัดไป"},
    "sp_autoscroll":    {"zh": "自動捲動", "en": "Auto-scroll", "th": "เลื่อนอัตโนมัติ"},
    "hub_reserved_note": {"zh": "本欄目為擬引入的開放語料預留位置；標「籌備中」的資源正按授權與技術可行性分批接入，接好即改為「已上線」。", "en": "These sections reserve space for open corpora being brought in; resources marked “Planned” are being integrated in waves per license and feasibility, and flip to “Live” as they land.", "th": "ส่วนเหล่านี้กันที่ไว้สำหรับคลังข้อมูลแบบเปิดที่กำลังจะนำเข้ามา; รายการที่ระบุ “กำลังเตรียม” กำลังทยอยผนวกตามสัญญาอนุญาตและความเป็นไปได้ทางเทคนิค และจะเปลี่ยนเป็น “พร้อมใช้” เมื่อเสร็จ"},
    "capsule_h":        {"zh": "膠囊庫 · 梵語教材", "en": "Capsule Library · Sanskrit Lessons", "th": "คลังแคปซูล · บทเรียนสันสกฤต"},
    "capsule_lede":     {"zh": "為泰國學生設計的梵語教學法教材——用泰語裏的梵語同源詞解碼梵語。每課中／泰／英三語，右上角切換語言。", "en": "A Sanskrit pedagogy course for Thai learners — decoding Sanskrit through its Thai cognates. Each capsule in Chinese / Thai / English; switch language top-right.", "th": "ชุดบทเรียนไวยากรณ์สันสกฤตสำหรับผู้เรียนชาวไทย — ถอดรหัสสันสกฤตผ่านคำร่วมเชื้อสายในภาษาไทย แต่ละแคปซูลมีสามภาษา (จีน/ไทย/อังกฤษ) สลับภาษาได้ที่มุมขวาบน"},
    "nav_readinglib":   {"zh": "閱讀庫", "en": "Reading Library", "th": "ห้องอ่าน"},
    "nav_learn":        {"zh": "梵語學堂", "en": "Learn", "th": "เรียนสันสกฤต"},
    "nav_srs":          {"zh": "生詞本", "en": "Word bank", "th": "คลังคำ"},
    "nav_drill":        {"zh": "詞形操練", "en": "Drill", "th": "ฝึกผันรูป"},
    "nav_admin":        {"zh": "管理", "en": "Admin", "th": "จัดการ"},
    "nav_reports":      {"zh": "內容狀態", "en": "Content status", "th": "สถานะเนื้อหา"},
    "nav_inbox":        {"zh": "收件匣", "en": "Inbox", "th": "กล่องข้อความ"},

    "inbox_title":            {"zh": "收件匣", "en": "Inbox", "th": "กล่องข้อความ"},
    "inbox_status_open":      {"zh": "未處理", "en": "Open", "th": "ยังไม่จัดการ"},
    "inbox_status_read":      {"zh": "已讀", "en": "Read", "th": "อ่านแล้ว"},
    "inbox_status_resolved":  {"zh": "已解決", "en": "Resolved", "th": "แก้ไขแล้ว"},
    "inbox_status_all":       {"zh": "全部", "en": "All", "th": "ทั้งหมด"},
    "inbox_empty":            {"zh": "這個篩選條件下沒有項目。", "en": "Nothing under this filter.", "th": "ไม่มีรายการ"},
    "inbox_src_feedback":     {"zh": "反饋", "en": "Feedback", "th": "ความคิดเห็น"},
    "inbox_src_contact":      {"zh": "公開板", "en": "Public board", "th": "กระดานสาธารณะ"},
    "inbox_mark_read":        {"zh": "標為已讀", "en": "Mark read", "th": "ทำเครื่องหมายว่าอ่านแล้ว"},
    "inbox_mark_resolved":    {"zh": "標為已解決", "en": "Mark resolved", "th": "ทำเครื่องหมายว่าแก้ไขแล้ว"},
    "inbox_reply":            {"zh": "回覆（會寫進對方的站內信）", "en": "Reply (goes to their inbox)", "th": "ตอบกลับ (ส่งเข้ากล่องข้อความ)"},
    "inbox_reply_placeholder": {"zh": "回覆內容…", "en": "Your reply…", "th": "ข้อความตอบกลับ…"},
    "inbox_send_reply":       {"zh": "送出回覆", "en": "Send reply", "th": "ส่งคำตอบ"},
    "inbox_screenshot":       {"zh": "查看使用者當時的畫面（近似截圖）", "en": "View the user's screen at the time (approximate screenshot)", "th": "ดูภาพหน้าจอของผู้ใช้ ณ ขณะนั้น (โดยประมาณ)"},

    # ---- 導航分組標籤(260803 導航重構:26個平鋪連結收進幾個下拉群組)----
    "nav_grp_learn":    {"zh": "學習練習", "en": "Learn & Practice", "th": "เรียนและฝึกฝน"},
    "nav_grp_research": {"zh": "文獻與研究工具", "en": "Library & Research", "th": "คลังเอกสารและเครื่องมือวิจัย"},
    "nav_grp_about":    {"zh": "關於本站", "en": "About This Site", "th": "เกี่ยวกับเว็บนี้"},
    "nav_ai":           {"zh": "AI", "en": "AI", "th": "AI"},

    # ---- 我的內容(彙總頁:上課進度/生詞本/詞形操練)----
    "nav_mycontent":     {"zh": "我的內容", "en": "My Content", "th": "เนื้อหาของฉัน"},
    "mycontent_h":       {"zh": "我的內容", "en": "My Content", "th": "เนื้อหาของฉัน"},
    "mycontent_lede":    {"zh": "你在本站的學習紀錄，一次看完。", "en": "All your learning records on this site, in one place.", "th": "บันทึกการเรียนของคุณบนเว็บนี้ ดูได้ในที่เดียว"},
    "mycontent_lessons": {"zh": "已完成課程", "en": "Lessons completed", "th": "บทเรียนที่เรียนจบ"},
    "mycontent_week":    {"zh": "第 {n} 週", "en": "Week {n}", "th": "สัปดาห์ที่ {n}"},
    "mycontent_vocab":   {"zh": "收藏生詞", "en": "Saved vocabulary", "th": "คำศัพท์ที่บันทึกไว้"},
    "mycontent_vocab_note": {"zh": "點擊前往生詞本複習", "en": "Click to review in the word bank", "th": "คลิกเพื่อทบทวนในคลังคำ"},
    "mycontent_drill":   {"zh": "詞形操練", "en": "Word-form drills", "th": "แบบฝึกผันรูปคำ"},
    "mycontent_drill_note": {"zh": "已練習過的詞形數", "en": "Number of forms practised", "th": "จำนวนรูปคำที่ฝึกแล้ว"},
    # 260813b：導航「我的內容」拆成下拉選單後,第一個子項要跟選單按鈕本身
    # （也叫「我的內容」）區分開,不能兩層都寫同一個字。
    "mycontent_nav_overview": {"zh": "總覽", "en": "Overview", "th": "ภาพรวม"},
    "mycontent_more_h": {"zh": "更多", "en": "More", "th": "เพิ่มเติม"},

    # ---- 我的文獻(260806c CP6：個人上傳文庫，第四塊)----
    "mysources_h":       {"zh": "我的文獻", "en": "My Sources", "th": "เอกสารของฉัน"},
    "mysources_lede":    {"zh": "永久保存，供跨頌/跨書 AI 討論引用——僅你自己看得到，僅個人研習使用。",
                           "en": "Kept permanently, for AI discussions to draw on across verses and books — visible only to you, for personal study only.",
                           "th": "เก็บถาวรถาวร ให้ AI ใช้อ้างอิงข้ามบท/ข้ามเล่ม — เห็นได้เฉพาะคุณ เพื่อการศึกษาส่วนตัวเท่านั้น"},
    "mysources_drop":    {"zh": "拖放 PDF／Word（.docx）到這裡，或點擊選擇檔案", "en": "Drag a PDF or Word (.docx) file here, or click to choose one", "th": "ลาก PDF หรือ Word (.docx) มาวางที่นี่ หรือคลิกเพื่อเลือกไฟล์"},
    "mysources_drop_limit": {"zh": "單檔上限 {n}", "en": "Max {n} per file", "th": "สูงสุด {n} ต่อไฟล์"},
    "mysources_col_title": {"zh": "標題", "en": "Title", "th": "ชื่อเรื่อง"},
    "mysources_col_type":  {"zh": "類型", "en": "Type", "th": "ประเภท"},
    "mysources_col_size":  {"zh": "大小", "en": "Size", "th": "ขนาด"},
    "mysources_col_date":  {"zh": "日期", "en": "Date", "th": "วันที่"},
    "mysources_empty":     {"zh": "還沒有上傳任何文獻。", "en": "No sources uploaded yet.", "th": "ยังไม่มีเอกสารที่อัปโหลด"},
    "mysources_tos": {"zh": "你上傳的文獻僅供個人研習使用，不會被分享、公開或用於本站的公開語料庫。上傳前請確認你有權以此方式使用該文獻（例如：你本人購買/取得的合法副本）。若權利人通知本站移除，我們保留應要求移除的權利。",
      "en": "Files you upload are for your personal study only — never shared, made public, or added to the site's public corpus. By uploading, you confirm you have the right to use this material this way (e.g. a copy you lawfully own or obtained). If a rights holder notifies us, we reserve the right to remove it on request.",
      "th": "เอกสารที่คุณอัปโหลดใช้เพื่อการศึกษาส่วนตัวเท่านั้น จะไม่ถูกแชร์ เผยแพร่ หรือรวมเข้ากับคลังข้อมูลสาธารณะของเว็บไซต์ การอัปโหลดถือว่าคุณยืนยันว่ามีสิทธิ์ใช้เอกสารนี้ในลักษณะนี้ หากเจ้าของสิทธิ์แจ้งขอให้ลบ เราขอสงวนสิทธิ์ในการลบตามคำขอ"},

    # ---- 我的 AI 對話記錄(260813：/me 頁第五塊——跨書總覽,純前端 JS 驅動,
    #      複用 /ai-demo/api/discuss/threads 既有的全域列表模式)----
    "mydiscuss_h":    {"zh": "AI 對話記錄", "en": "AI Conversations", "th": "บทสนทนากับ AI"},
    "mydiscuss_lede": {"zh": "你在本站所有書目底下開過的 AI 討論串，按書分組列出。點擊可回到原本的討論視窗。",
                        "en": "Every AI discussion thread you've opened across the site, grouped by text. Click one to reopen it in its original discussion window.",
                        "th": "กระทู้สนทนากับ AI ทั้งหมดที่คุณเปิดไว้ทั่วเว็บไซต์ จัดกลุ่มตามเล่ม คลิกเพื่อเปิดกระทู้เดิมอีกครั้ง"},
    "mydiscuss_empty": {"zh": "還沒有任何 AI 討論記錄。", "en": "No AI discussions yet.", "th": "ยังไม่มีบทสนทนากับ AI"},

    # ---- 管理後台：文獻應通知刪除通道(260806b §9.1)----
    "admin_sources_title":  {"zh": "用戶文獻（應通知刪除）", "en": "User Sources (notice-and-takedown)", "th": "เอกสารผู้ใช้ (แจ้งลบ)"},
    "admin_sources_lede":   {"zh": "僅顯示元數據（標題/大小/日期/擁有者），不顯示內容——受理下架請求用。",
                              "en": "Metadata only (title/size/date/owner), never content — for handling takedown requests.",
                              "th": "แสดงเฉพาะข้อมูลเมทา (ชื่อ/ขนาด/วันที่/เจ้าของ) ไม่แสดงเนื้อหา — สำหรับจัดการคำขอลบ"},
    "admin_sources_col_owner": {"zh": "擁有者", "en": "Owner", "th": "เจ้าของ"},
    "admin_sources_del_confirm": {"zh": "確定刪除這份文獻？此操作無法復原。", "en": "Delete this source? This cannot be undone.", "th": "ลบเอกสารนี้? ไม่สามารถย้อนกลับได้"},
    "admin_sources_del":    {"zh": "刪除", "en": "Delete", "th": "ลบ"},
    "admin_sources_empty":  {"zh": "目前沒有任何用戶文獻。", "en": "No user sources currently.", "th": "ไม่มีเอกสารผู้ใช้ในขณะนี้"},

    # ---- 管理後台：操作審計 ----
    "audit_log_title": {"zh": "操作記錄", "en": "Audit Log", "th": "บันทึกการดำเนินการ"},
    "audit_log_lede":  {"zh": "管理員對其他帳號做過的破壞性／敏感操作：刪號、刪文獻、任免、授權、停用、重置密碼。只讀。",
                         "en": "Destructive or sensitive admin actions on other accounts: deletions, takedowns, role and access changes, deactivation, password resets. Read-only.",
                         "th": "การดำเนินการที่มีผลกระทบของผู้ดูแลต่อบัญชีอื่น: ลบบัญชี ลบเอกสาร เปลี่ยนสิทธิ์ ระงับบัญชี รีเซ็ตรหัสผ่าน (อ่านอย่างเดียว)"},
    "audit_log_empty": {"zh": "目前沒有任何記錄。", "en": "No entries yet.", "th": "ยังไม่มีบันทึก"},
    "audit_log_limit": {"zh": "只顯示最近 200 筆。", "en": "Showing the 200 most recent entries.", "th": "แสดง 200 รายการล่าสุด"},
    "audit_col_time":   {"zh": "時間（UTC）", "en": "Time (UTC)", "th": "เวลา (UTC)"},
    "audit_col_admin":  {"zh": "操作者", "en": "Admin", "th": "ผู้ดำเนินการ"},
    "audit_col_action": {"zh": "動作", "en": "Action", "th": "การกระทำ"},
    "audit_col_target": {"zh": "對象", "en": "Target", "th": "เป้าหมาย"},
    "audit_admin_gone": {"zh": "帳號已刪", "en": "account deleted", "th": "บัญชีถูกลบแล้ว"},
    "admin_th_last_login":  {"zh": "最後登入", "en": "Last login", "th": "เข้าสู่ระบบล่าสุด"},
    "admin_th_login_count": {"zh": "登入次數", "en": "Logins", "th": "จำนวนครั้ง"},

    # ---- 訊息(站方 → 用戶私訊,含註冊歡迎信)----
    "nav_messages": {"zh": "訊息", "en": "Messages", "th": "ข้อความ"},
    "msg_h":        {"zh": "訊息", "en": "Messages", "th": "ข้อความ"},
    "msg_sub":      {"zh": "站方發給你的訊息，包含首次註冊時的歡迎信。", "en": "Messages sent to you by the site, including your welcome note on registration.", "th": "ข้อความที่ทางเว็บส่งถึงคุณ รวมถึงข้อความต้อนรับตอนสมัครสมาชิก"},
    "msg_empty":    {"zh": "目前沒有訊息", "en": "No messages yet", "th": "ยังไม่มีข้อความ"},
    "msg_empty_body": {"zh": "站方公告、課程通知，以及註冊時的歡迎信，都會出現在這裏。",
                       "en": "Site announcements, course notices and your registration welcome note all arrive here.",
                       "th": "ประกาศจากเว็บ ข้อความแจ้งเกี่ยวกับบทเรียน และข้อความต้อนรับตอนสมัครสมาชิก จะปรากฏที่นี่"},
    "msg_empty_cta": {"zh": "有話想說？到留言板留言", "en": "Something to tell us? Leave a note on the board",
                      "th": "อยากบอกอะไรเราไหม ไปเขียนที่กระดานข้อความ"},
    "msg_untitled": {"zh": "站方訊息", "en": "Site message", "th": "ข้อความจากเว็บ"},
    # 只有一則時英文要用單數（zh/th 無數的變化，兩鍵值相同即可）
    "msg_meta_total":     {"zh": "共 {n} 則訊息", "en": "{n} messages in total", "th": "ทั้งหมด {n} ข้อความ"},
    "msg_meta_total_one": {"zh": "共 1 則訊息", "en": "1 message in total", "th": "ทั้งหมด 1 ข้อความ"},
    "msg_meta_unread": {"zh": "{n} 則新訊息", "en": "{n} new", "th": "ใหม่ {n} ข้อความ"},
    "msg_new":      {"zh": "新", "en": "New", "th": "ใหม่"},

    # ---- 後台:發訊息給用戶 ----
    "admin_msg_h":             {"zh": "發訊息給用戶", "en": "Send a message to users", "th": "ส่งข้อความถึงผู้ใช้"},
    "admin_msg_lede":          {"zh": "訊息會進到收件人自己的「訊息」頁，不是公開留言板。", "en": "Messages go to each recipient's private Messages page, not a public board.", "th": "ข้อความจะเข้าไปในหน้า “ข้อความ” ส่วนตัวของผู้รับ ไม่ใช่กระดานสาธารณะ"},
    "admin_msg_target_user":   {"zh": "單一用戶", "en": "Single user", "th": "ผู้ใช้รายเดียว"},
    "admin_msg_target_cohort": {"zh": "整個班級", "en": "Cohort", "th": "ทั้งรุ่น/กลุ่ม"},
    "admin_msg_target_all":    {"zh": "全體用戶", "en": "All users", "th": "ผู้ใช้ทั้งหมด"},
    "admin_msg_no_cohorts":    {"zh": "目前沒有任何用戶標了班級。", "en": "No users have a cohort set yet.", "th": "ยังไม่มีผู้ใช้ที่ตั้งค่ารุ่น/กลุ่มไว้"},
    "admin_msg_subject":       {"zh": "標題（可留空）", "en": "Subject (optional)", "th": "หัวข้อ (ไม่บังคับ)"},
    "admin_msg_body":          {"zh": "內容", "en": "Body", "th": "เนื้อหา"},
    "admin_msg_send":          {"zh": "發送", "en": "Send", "th": "ส่ง"},
    "admin_msg_sent":          {"zh": "已發送給 {n} 位用戶。", "en": "Sent to {n} user(s).", "th": "ส่งถึงผู้ใช้ {n} คนแล้ว"},
    "admin_msg_err_empty":     {"zh": "訊息內容不能空白。", "en": "Message body cannot be empty.", "th": "เนื้อหาข้อความห้ามว่าง"},
    "admin_msg_err_no_user":   {"zh": "找不到這個用戶。", "en": "User not found.", "th": "ไม่พบผู้ใช้รายนี้"},

    # ---- AI 工具展示頁 /ai-demo(260803 補譯:原本整頁繞過 t() 系統,完全沒有英/泰文)----
    "ai_demo_pagetitle": {"zh": "AI 工具展示", "en": "AI Tools Demo", "th": "สาธิตเครื่องมือ AI"},
    "ai_demo_h":         {"zh": "五個梵語 AI 工具（Modal 部署）", "en": "Five Sanskrit AI Tools (Modal deployment)", "th": "เครื่องมือ AI สันสกฤต 5 อย่าง (ติดตั้งบน Modal)"},
    "ai_demo_lede":      {"zh": "每個都是獨立部署在 Modal（按需 GPU）上的模型後端，本頁只是薄轉發。<b>當天第一次點擊某個工具時容器需要「冷啟動」，最長可能要等一兩分鐘</b>——看到「喚醒中」不是壞掉，請耐心等。之後同一個工具的呼叫會快很多。",
                          "en": "Each is an independently deployed model backend running on Modal (on-demand GPU) — this page is just a thin relay. <b>The first click on any tool each day triggers a “cold start” for its container, which can take up to a minute or two</b> — seeing “waking up” doesn't mean it's broken, just wait. Later calls to the same tool will be much faster.",
                          "th": "แต่ละอย่างเป็นแบ็กเอนด์โมเดลที่ติดตั้งแยกกันบน Modal (GPU ตามต้องการ) หน้านี้เป็นเพียงตัวส่งต่อบางๆ <b>การคลิกเครื่องมือใดๆ ครั้งแรกของวันต้อง “เริ่มต้นเย็น” (cold start) อาจใช้เวลานานถึงหนึ่งถึงสองนาที</b> — หากเห็น “กำลังปลุกโมเดล” ไม่ใช่ว่าเสีย โปรดรอสักครู่ การเรียกใช้เครื่องมือเดิมครั้งถัดไปจะเร็วขึ้นมาก"},

    "ai_demo_vagdhenu_h":    {"zh": "① Vāgdhenu — 梵語唱誦 TTS（推薦優先示範，音質最佳）", "en": "① Vāgdhenu — Sanskrit Chant TTS (demo first, best audio quality)", "th": "① Vāgdhenu — TTS สวดสันสกฤต (แนะนำสาธิตก่อน คุณภาพเสียงดีที่สุด)"},
    "ai_demo_vagdhenu_hint": {"zh": "輸入完整一頌梵語原文（IAST 或天城體），系統會自動偵測韻律（chandas）並誦讀。", "en": "Enter a complete Sanskrit verse (IAST or Devanāgarī); the system auto-detects the metre (chandas) and chants it.", "th": "ป้อนโศลกสันสกฤตฉบับเต็ม (IAST หรือเทวนาครี) ระบบจะตรวจจับฉันท์ (chandas) โดยอัตโนมัติแล้วสวดให้ฟัง"},
    "ai_demo_btn_chant":     {"zh": "誦讀", "en": "Chant", "th": "สวด"},

    "ai_demo_mitra_h":       {"zh": "② MITRA — 梵語 → 英語翻譯", "en": "② MITRA — Sanskrit → English Translation", "th": "② MITRA — แปลสันสกฤต → อังกฤษ"},
    "ai_demo_mitra_hint":    {"zh": "輸入 IAST 梵語句子。", "en": "Enter a Sanskrit sentence in IAST.", "th": "ป้อนประโยคสันสกฤตแบบ IAST"},
    "ai_demo_btn_translate": {"zh": "翻譯", "en": "Translate", "th": "แปล"},

    "ai_demo_byt5_h":      {"zh": "③ ByT5 — 梵語語法/切分/詞根分析", "en": "③ ByT5 — Sanskrit Grammar / Segmentation / Root Analysis", "th": "③ ByT5 — วิเคราะห์ไวยากรณ์/ตัดคำ/รากศัพท์สันสกฤต"},
    "ai_demo_byt5_hint":   {"zh": "輸入 IAST 梵語句子，輸出切分 + 詞根 + 詞法分析（segmentation-lemma-morphosyntax）。", "en": "Enter a Sanskrit sentence in IAST; outputs segmentation + root + morphosyntax analysis.", "th": "ป้อนประโยคสันสกฤตแบบ IAST ระบบจะแสดงผลตัดคำ + รากศัพท์ + วิเคราะห์ไวยากรณ์"},
    "ai_demo_btn_analyze": {"zh": "分析", "en": "Analyze", "th": "วิเคราะห์"},

    "ai_demo_ocr_h":         {"zh": "④ dots.ocr — 掃描書頁 OCR", "en": "④ dots.ocr — Scanned Page OCR", "th": "④ dots.ocr — OCR หน้าหนังสือสแกน"},
    "ai_demo_ocr_hint":      {"zh": "上傳一張書頁截圖/掃描圖（PNG/JPG，8MB 以內），逐字辨識輸出。", "en": "Upload a screenshot/scan of a book page (PNG/JPG, under 8MB) for character-by-character recognition.", "th": "อัปโหลดภาพหน้าหนังสือ (PNG/JPG ไม่เกิน 8MB) เพื่อรู้จำตัวอักษรทีละตัว"},
    "ai_demo_btn_recognize": {"zh": "辨識", "en": "Recognize", "th": "รู้จำ"},

    "ai_demo_matcha_h":        {"zh": "⑤ Matcha-TTS — 音素（IPA）誦讀", "en": "⑤ Matcha-TTS — Phoneme (IPA) Chant", "th": "⑤ Matcha-TTS — สวดจากหน่วยเสียง (IPA)"},
    "ai_demo_matcha_hint":     {"zh": "⚠ 這個模型直接吃 <b>IPA 音素</b>，不是梵語原文，站上沒有自動轉換管線接進去。下面提供一個確定性的 IAST→IPA 便利轉換按鈕（本機規則表，非 AI），轉換後可再手動微調再送出誦讀。",
                                "en": "⚠ This model takes <b>IPA phonemes</b> directly, not Sanskrit source text — there is no automatic conversion pipeline wired in. A deterministic IAST→IPA convenience button is provided below (a local rule table, not AI); fine-tune by hand after converting, then send it to chant.",
                                "th": "⚠ โมเดลนี้รับ <b>หน่วยเสียง IPA</b> โดยตรง ไม่ใช่ต้นฉบับสันสกฤต เว็บนี้ไม่มีท่อแปลงอัตโนมัติเชื่อมเข้าไป ด้านล่างมีปุ่มแปลง IAST→IPA แบบตายตัว (ใช้ตารางกฎในเครื่อง ไม่ใช่ AI) หลังแปลงแล้วปรับแต่งเองก่อนส่งไปสวดได้"},
    "ai_demo_btn_convert":     {"zh": "IAST → IPA", "en": "IAST → IPA", "th": "IAST → IPA"},
    "ai_demo_matcha_iparow":   {"zh": "送去 Matcha 的 IPA 字串：", "en": "IPA string sent to Matcha:", "th": "สตริง IPA ที่จะส่งให้ Matcha:"},

    "ai_demo_status_waking":         {"zh": "喚醒模型中，第一次可能要等 1-2 分鐘，請耐心等待…", "en": "Waking the model — the first call can take 1–2 minutes, please be patient…", "th": "กำลังปลุกโมเดล ครั้งแรกอาจใช้เวลา 1-2 นาที โปรดรอสักครู่…"},
    "ai_demo_status_done":           {"zh": "完成", "en": "Done", "th": "เสร็จ"},
    "ai_demo_status_request_failed": {"zh": "請求失敗：", "en": "Request failed: ", "th": "คำขอล้มเหลว: "},
    "ai_demo_err_need_sanskrit":     {"zh": "請輸入梵語原文", "en": "Please enter the Sanskrit source text", "th": "โปรดป้อนต้นฉบับสันสกฤต"},
    "ai_demo_err_need_sentence":     {"zh": "請輸入梵語句子", "en": "Please enter a Sanskrit sentence", "th": "โปรดป้อนประโยคสันสกฤต"},
    "ai_demo_err_need_image":        {"zh": "請先選一張圖片", "en": "Please choose an image first", "th": "โปรดเลือกรูปภาพก่อน"},
    "ai_demo_err_need_iast":         {"zh": "請輸入 IAST", "en": "Please enter IAST", "th": "โปรดป้อน IAST"},
    "ai_demo_err_need_ipa":          {"zh": "請輸入 IPA（或先用上面的按鈕轉換）", "en": "Please enter IPA (or convert using the button above)", "th": "โปรดป้อน IPA (หรือแปลงด้วยปุ่มด้านบนก่อน)"},
    "ai_demo_meta_vagdhenu":         {"zh": "韻律：{meter} · 時長 {dur}s · 取樣率 {sr}", "en": "Metre: {meter} · Duration {dur}s · Sample rate {sr}", "th": "ฉันท์: {meter} · ระยะเวลา {dur}s · อัตราสุ่มตัวอย่าง {sr}"},
    "ai_demo_meta_matcha":           {"zh": "時長 {dur}s · 取樣率 {sr}", "en": "Duration {dur}s · Sample rate {sr}", "th": "ระยะเวลา {dur}s · อัตราสุ่มตัวอย่าง {sr}"},

    # ---- admin.html 全頁翻譯補齊(260803)----
    "admin_only_kicker":         {"zh": "僅管理員可見", "en": "Admins only", "th": "เฉพาะผู้ดูแลระบบ"},
    "admin_page_title":          {"zh": "站點管理", "en": "Site administration", "th": "การจัดการเว็บไซต์"},
    "admin_vis_unit":            {"zh": "個板塊", "en": "sections", "th": "ส่วน"},
    "admin_users_h":             {"zh": "用戶", "en": "Users", "th": "ผู้ใช้"},
    "admin_users_unit":          {"zh": "人", "en": "users", "th": "คน"},
    "admin_th_username":         {"zh": "用戶名", "en": "Username", "th": "ชื่อผู้ใช้"},
    "admin_th_role":             {"zh": "角色", "en": "Role", "th": "บทบาท"},
    "admin_th_perm":             {"zh": "權限", "en": "Access", "th": "สิทธิ์การเข้าถึง"},
    "admin_th_cohort":           {"zh": "班級", "en": "Cohort", "th": "รุ่น/กลุ่ม"},
    "admin_th_status":           {"zh": "狀態", "en": "Status", "th": "สถานะ"},
    "admin_th_created":          {"zh": "註冊時間", "en": "Registered", "th": "วันที่ลงทะเบียน"},
    "admin_th_actions":          {"zh": "操作", "en": "Actions", "th": "การดำเนินการ"},
    "admin_badge_me":            {"zh": "我", "en": "Me", "th": "ฉัน"},
    "admin_badge_admin":         {"zh": "管理員", "en": "Admin", "th": "ผู้ดูแลระบบ"},
    "admin_badge_creator":       {"zh": "創始者", "en": "Creator", "th": "ผู้ก่อตั้ง"},
    "admin_badge_env_admin":     {"zh": "配置鎖定", "en": "Config-locked", "th": "ล็อกโดยการตั้งค่า"},
    "admin_env_admin_title":     {"zh": "此管理員由服務器 KOSA_ADMINS 白名單指定，後台按鈕改不了；要除名請改 kosa.env 並重啓。", "en": "This admin is designated by the server-side KOSA_ADMINS whitelist; the toggle here has no effect. To remove, edit kosa.env and restart.", "th": "ผู้ดูแลระบบรายนี้กำหนดโดยรายชื่อ KOSA_ADMINS ฝั่งเซิร์ฟเวอร์ ปุ่มในหน้านี้ไม่มีผล หากต้องการถอดถอนให้แก้ kosa.env แล้วรีสตาร์ต"},
    "admin_btn_make_admin":      {"zh": "設為管理員", "en": "Make admin", "th": "ตั้งเป็นผู้ดูแลระบบ"},
    "admin_btn_unmake_admin":    {"zh": "免去管理員", "en": "Remove admin", "th": "ถอดผู้ดูแลระบบ"},
    "admin_confirm_make_admin":  {"zh": "確定任命「{name}」為管理員？他將立即獲得後台全部站務能力（用戶管理、密碼重置、邀請碼、群發訊息）。", "en": "Make “{name}” an admin? They will immediately gain full admin abilities (user management, password resets, invite codes, broadcasts).", "th": "ยืนยันตั้ง “{name}” เป็นผู้ดูแลระบบ? เขาจะได้สิทธิ์ผู้ดูแลระบบทั้งหมดทันที (จัดการผู้ใช้ รีเซ็ตรหัสผ่าน รหัสเชิญ ส่งข้อความ)"},
    "admin_confirm_unmake_admin": {"zh": "確定免去「{name}」的管理員身分？其內容授權（如有）不受影響。", "en": "Remove “{name}” as admin? Their content grant (if any) is unaffected.", "th": "ยืนยันถอด “{name}” จากผู้ดูแลระบบ? สิทธิ์เนื้อหา (ถ้ามี) จะไม่ได้รับผลกระทบ"},
    "admin_badge_full":          {"zh": "完整", "en": "Full", "th": "เต็มรูปแบบ"},
    "admin_badge_restricted":    {"zh": "受限", "en": "Restricted", "th": "จำกัด"},
    "admin_badge_active":        {"zh": "正常", "en": "Active", "th": "ใช้งานได้"},
    "admin_badge_disabled":      {"zh": "已停用", "en": "Disabled", "th": "ปิดใช้งาน"},
    "admin_btn_enable":          {"zh": "啓用", "en": "Enable", "th": "เปิดใช้งาน"},
    "admin_btn_disable":         {"zh": "停用", "en": "Disable", "th": "ปิดใช้งาน"},
    "admin_btn_set_restricted":  {"zh": "設受限", "en": "Set restricted", "th": "ตั้งเป็นจำกัด"},
    "admin_btn_set_full":        {"zh": "給完整", "en": "Grant full access", "th": "ให้สิทธิ์เต็มรูปแบบ"},
    "admin_btn_edit_profile":    {"zh": "改資料", "en": "Edit profile", "th": "แก้ไขข้อมูล"},
    "admin_email_placeholder":   {"zh": "Email", "en": "Email", "th": "อีเมล"},
    "admin_btn_change_pw":       {"zh": "改密碼", "en": "Change password", "th": "เปลี่ยนรหัสผ่าน"},
    "admin_pw_placeholder":      {"zh": "新密碼（≥ 12 位）", "en": "New password (≥ 12 characters)", "th": "รหัสผ่านใหม่ (≥ 12 ตัวอักษร)"},
    "admin_btn_confirm":         {"zh": "確認", "en": "Confirm", "th": "ยืนยัน"},
    "admin_confirm_delete_user": {"zh": "確定刪除用戶「{name}」？此操作不可逆。", "en": "Delete user “{name}”? This cannot be undone.", "th": "ยืนยันลบผู้ใช้ “{name}” ใช่หรือไม่? การกระทำนี้ย้อนกลับไม่ได้"},
    "admin_btn_delete":          {"zh": "刪除", "en": "Delete", "th": "ลบ"},
    "admin_invites_h":           {"zh": "邀請碼", "en": "Invite codes", "th": "รหัสเชิญ"},
    "admin_unit_codes":          {"zh": "枚", "en": "codes", "th": "รหัส"},
    "admin_generate":            {"zh": "生成", "en": "Generate", "th": "สร้าง"},
    "admin_max_uses_label":      {"zh": "人數上限", "en": "Max uses", "th": "จำนวนผู้ใช้สูงสุด"},
    "admin_max_uses_title":      {"zh": "每碼可兌換人數；0 = 不限（班級碼，全班共用一枚）", "en": "How many people can redeem each code; 0 = unlimited (a cohort code shared by the whole class)", "th": "จำนวนคนที่แลกรหัสนี้ได้; 0 = ไม่จำกัด (รหัสประจำรุ่น ใช้ร่วมกันทั้งชั้น)"},
    "admin_expires_label":       {"zh": "有效天數", "en": "Valid for (days)", "th": "จำนวนวันที่ใช้ได้"},
    "admin_expires_title":       {"zh": "N 天後過期；0 = 不過期", "en": "Expires after N days; 0 = never expires", "th": "หมดอายุใน N วัน; 0 = ไม่หมดอายุ"},
    "admin_cohort_placeholder":  {"zh": "班級（可選，如 2026-1）", "en": "Cohort (optional, e.g. 2026-1)", "th": "รุ่น/กลุ่ม (ไม่บังคับ เช่น 2026-1)"},
    "admin_note_placeholder":    {"zh": "備注（可選）", "en": "Note (optional)", "th": "หมายเหตุ (ไม่บังคับ)"},
    "admin_invite_hint":         {"zh": "班級碼＝人數上限填 <b>0</b>（不限）、有效天數填如 <b>30</b>、班級填 <b>2026-1</b>：全班用同一枚碼自助註冊，逾期自動失效。個別碼＝人數上限填 <b>1</b>。", "en": "Cohort code = set max uses to <b>0</b> (unlimited), valid days to e.g. <b>30</b>, cohort to <b>2026-1</b>: the whole class self-registers with one shared code, which auto-expires afterwards. Individual code = set max uses to <b>1</b>.", "th": "รหัสประจำรุ่น = ใส่จำนวนผู้ใช้สูงสุด <b>0</b> (ไม่จำกัด), จำนวนวันที่ใช้ได้เช่น <b>30</b>, รุ่นเช่น <b>2026-1</b>: ทั้งรุ่นลงทะเบียนเองด้วยรหัสเดียวกัน และหมดอายุอัตโนมัติเมื่อครบกำหนด ส่วนรหัสรายบุคคล = ใส่จำนวนผู้ใช้สูงสุด <b>1</b>"},
    "admin_th_code":             {"zh": "邀請碼", "en": "Code", "th": "รหัสเชิญ"},
    "admin_th_note":             {"zh": "備注", "en": "Note", "th": "หมายเหตุ"},
    "admin_th_created_short":    {"zh": "創建", "en": "Created", "th": "สร้างเมื่อ"},
    "admin_th_uses":             {"zh": "已用 / 上限", "en": "Used / Max", "th": "ใช้ไปแล้ว / สูงสุด"},
    "admin_th_expires":          {"zh": "過期", "en": "Expires", "th": "หมดอายุ"},
    "admin_btn_revoke":          {"zh": "撤銷", "en": "Revoke", "th": "เพิกถอน"},
    "admin_confirm_revoke_invite": {"zh": "撤銷邀請碼 {code}？", "en": "Revoke invite code {code}?", "th": "เพิกถอนรหัสเชิญ {code} ใช่หรือไม่?"},
    "admin_no_invites":          {"zh": "暫無邀請碼，點上方「生成」按鈕創建。", "en": "No invite codes yet — click “Generate” above to create one.", "th": "ยังไม่มีรหัสเชิญ คลิกปุ่ม “สร้าง” ด้านบนเพื่อสร้าง"},

    # ---- 260803 翻譯掃描補漏 ----
    "reader_dict_remove_tip": {"zh": "點擊移除", "en": "click to remove", "th": "คลิกเพื่อเอาออก"},
    "reader_add_dicts_btn":   {"zh": "＋ 詞典", "en": "＋ Dictionaries", "th": "＋ พจนานุกรม"},
    "lw_queue_count":         {"zh": "（{n}）", "en": " ({n})", "th": " ({n})"},

    # ---- 受限內容標誌（列表頁；只有 creator/admin 看得到受限項目）----
    "restricted_badge": {"zh": "受限", "en": "Restricted", "th": "จำกัด"},
    "restricted_tip":   {"zh": "在版權內容，僅 creator／admin 可見",
                         "en": "In-copyright content, visible to creator/admin only",
                         "th": "เนื้อหามีลิขสิทธิ์ เห็นได้เฉพาะ creator/admin"},
    "restricted_note":  {"zh": "⚠ 標「受限」的項目是在版權內容，只有你（creator／admin）看得見；一般學生帳號與匿名訪客會直接收到 404。",
                         "en": "⚠ Items marked “Restricted” are in-copyright and visible only to creator/admin; students and anonymous visitors get a 404.",
                         "th": "⚠ รายการที่ทำเครื่องหมาย “จำกัด” เป็นเนื้อหามีลิขสิทธิ์ เห็นได้เฉพาะ creator/admin เท่านั้น ผู้ใช้ทั่วไปจะได้ 404"},

    # ---- 內容狀態報表 /reports/content ----
    "rep_pagetitle": {"zh": "內容版權狀態", "en": "Content Copyright Status", "th": "สถานะลิขสิทธิ์เนื้อหา"},
    "rep_h":         {"zh": "內容版權狀態報表", "en": "Content Copyright Status", "th": "รายงานสถานะลิขสิทธิ์เนื้อหา"},
    "rep_kicker":    {"zh": "creator／admin 專屬 · 動態生成", "en": "creator/admin only · generated live", "th": "เฉพาะ creator/admin · สร้างสด"},
    "rep_lede":      {"zh": "每次打開都重新掃描站上實際內容（詞典目錄、書庫目錄、膠囊庫編目）並對照 app/inventory.py 的版權清冊分類，不是靜態快照。內容增減後本頁自動跟着變；清冊裏查不到的新內容會落進最後的「未分類」區提醒補判。",
                      "en": "Rebuilt on every request from what is actually on the site (dictionary and book directories, capsule catalogue), classified against the copyright register in app/inventory.py. Not a static snapshot — anything added later that is missing from the register shows up in the “Unclassified” section below.",
                      "th": "สร้างใหม่ทุกครั้งจากเนื้อหาที่มีอยู่จริงบนเว็บไซต์ เทียบกับทะเบียนลิขสิทธิ์ใน app/inventory.py ไม่ใช่ภาพนิ่ง"},
    "rep_src":       {"zh": "分級依據＝版權審計 260709a（🔴RED／🟡AMBER／🟢GREEN 逐項判定），代碼側清冊在 app/inventory.py，鎖定清單由同一份清冊派生。",
                      "en": "Gradings come from the 260709a copyright audit; the code-side register is app/inventory.py, from which the lock lists are derived.",
                      "th": "การจัดระดับมาจากการตรวจสอบลิขสิทธิ์ 260709a; ทะเบียนฝั่งโค้ดอยู่ที่ app/inventory.py"},
    "rep_restricted_h":    {"zh": "① 有版權問題（已鎖定）", "en": "① Restricted (locked)", "th": "① มีปัญหาลิขสิทธิ์ (ล็อกแล้ว)"},
    "rep_restricted_lede": {"zh": "在版權、無許可。creator／admin 之外一律 404——不是 403、不是跳登錄頁，連存在性都不泄露。",
                            "en": "In-copyright, unlicensed. Everyone below creator/admin gets a 404 — not a 403, not a login redirect; even the existence is not disclosed.",
                            "th": "มีลิขสิทธิ์ ไม่มีใบอนุญาต ผู้ที่ไม่ใช่ creator/admin จะได้ 404"},
    "rep_clear_h":    {"zh": "② 完全沒問題", "en": "② Clear", "th": "② ไม่มีปัญหา"},
    "rep_clear_lede": {"zh": "公有領域（1929 前出版或作者歿逾 70 年），或開放授權且照原樣使用、義務已履行的第三方內容。帶黃色附註的表示義務尚未完全履行，別當成完全乾淨。",
                       "en": "Public domain (published before 1929, or author dead 70+ years), or openly licensed third-party material used as-is with obligations met. Rows with an amber note have outstanding obligations — not fully clean.",
                       "th": "สาธารณสมบัติ หรือเนื้อหาลิขสิทธิ์เปิดที่ปฏิบัติตามเงื่อนไขครบแล้ว แถวที่มีหมายเหตุสีเหลืองยังมีภาระค้างอยู่"},
    "rep_ai_h":    {"zh": "③ 我們自己生成的", "en": "③ Our own / AI-generated", "th": "③ ผลิตเอง / AI"},
    "rep_ai_lede": {"zh": "原創與 AI 改編內容——教材、AI 翻譯、AI 合成音頻、OCR 校理層。與第②類的差別是「這是我們自己做的東西，不是照搬第三方」，版權在我們手上。",
                    "en": "Original and AI-derived content — teaching material, AI translations, synthesised audio, the OCR editorial layer. Unlike ②, this is ours rather than someone else's, and we hold the rights.",
                    "th": "เนื้อหาต้นฉบับและที่ผลิตด้วย AI — สื่อการสอน คำแปล AI เสียงสังเคราะห์ ชั้นตรวจแก้ OCR"},
    "rep_unclassified_h":    {"zh": "④ 未分類（需補判）", "en": "④ Unclassified (needs a ruling)", "th": "④ ยังไม่จัดประเภท"},
    "rep_unclassified_lede": {"zh": "站上有、但版權清冊裏沒有的內容。出現在這裏＝新加了東西卻沒更新 app/inventory.py，請逐項補判後再讓學生看到。",
                              "en": "Present on the site but missing from the copyright register. Anything here means content was added without updating app/inventory.py — rule on it before students see it.",
                              "th": "มีอยู่บนเว็บไซต์แต่ไม่มีในทะเบียนลิขสิทธิ์ — ต้องตัดสินก่อนเปิดให้นักเรียนเห็น"},
    "rep_g_dicts":     {"zh": "詞典", "en": "Dictionaries", "th": "พจนานุกรม"},
    "rep_g_books":     {"zh": "OCR 整書", "en": "Full-text books (OCR)", "th": "หนังสือ OCR"},
    "rep_g_html":      {"zh": "HTML 學習版", "en": "HTML study editions", "th": "ฉบับเรียน HTML"},
    "rep_g_refs":      {"zh": "/refs 語義檢索語料", "en": "/refs search corpus", "th": "คลังค้นหา /refs"},
    "rep_g_capsule":   {"zh": "膠囊庫教材", "en": "Capsule library", "th": "คลังแคปซูล"},
    "rep_g_resources": {"zh": "資源與數據層", "en": "Resources & data layers", "th": "ทรัพยากรและชั้นข้อมูล"},
    "rep_th_item":  {"zh": "項目", "en": "Item", "th": "รายการ"},
    "rep_th_basis": {"zh": "依據", "en": "Basis", "th": "เหตุผล"},
    "rep_caveat":   {"zh": "待辦／注意", "en": "Outstanding", "th": "ค้างอยู่"},
    "rep_none":     {"zh": "（無）", "en": "(none)", "th": "(ไม่มี)"},
    "rep_stat_restricted":   {"zh": "受限項", "en": "Restricted", "th": "จำกัด"},
    "rep_stat_clear":        {"zh": "無問題", "en": "Clear", "th": "ไม่มีปัญหา"},
    "rep_stat_ai":           {"zh": "自製", "en": "Ours", "th": "ผลิตเอง"},
    "rep_stat_unclassified": {"zh": "未分類", "en": "Unclassified", "th": "ยังไม่จัด"},
    "rep_stat_caveat":       {"zh": "有待辦", "en": "With caveats", "th": "มีข้อค้าง"},
    "rep_refs_note": {"zh": "整個 /refs 板塊已鎖到 creator／admin 及經後台逐一授予內容權限的帳號（含 /api/refs-search、/api/refs-books 兩個 API）。其中 4 部本身已公有領域，是隨板塊一併鎖定，非因自身版權。",
                      "en": "The whole /refs section is locked to creator/admin and to accounts individually granted content access (including both APIs). Four of the ten are themselves public domain and are locked along with the section, not on their own account.",
                      "th": "ส่วน /refs ทั้งหมดถูกล็อกไว้สำหรับ creator/admin และบัญชีที่ได้รับสิทธิ์เข้าถึงเนื้อหาเป็นรายบุคคล"},

    # ---- ⑤ 磁碟與清冊落差（繞開 catalog 過濾的直掃對賬）----
    "rep_gap_h":    {"zh": "⑤ 磁碟與清冊落差", "en": "⑤ Disk vs register", "th": "⑤ ดิสก์เทียบทะเบียน"},
    "rep_gap_lede": {"zh": "上面四區的資料來自「已編目」的內容，所以連編目都沒有的東西在那裏是看不見的。這一區直接掃原始目錄（CONTENT_ROOT／DICT_ROOT），把磁碟上存在、但沒登記進 catalog.json 或 app/inventory.py 的 slug 列出來。列在這裏不等於有問題——技術性目錄（試點版、中間產物）本來就不該上架；這一區只負責讓「對不上賬」這件事本身看得見。",
                     "en": "The four sections above only see catalogued content, so anything missing from the catalogue is invisible there. This section scans the raw directories (CONTENT_ROOT / DICT_ROOT) directly and lists slugs that exist on disk but are absent from catalog.json or app/inventory.py. Being listed here is not by itself a problem — technical directories (pilots, intermediates) are not meant to be published; the point is simply to make the mismatch visible.",
                     "th": "สี่ส่วนด้านบนเห็นเฉพาะเนื้อหาที่ลงทะเบียนแล้ว ส่วนนี้สแกนไดเรกทอรีต้นทางโดยตรง และแสดง slug ที่มีอยู่บนดิสก์แต่ไม่มีใน catalog.json หรือ app/inventory.py การอยู่ในรายการนี้ไม่ได้แปลว่ามีปัญหาเสมอไป"},
    "rep_gap_none":   {"zh": "（磁碟與兩份登記完全對得上）", "en": "(disk matches both registers)", "th": "(ดิสก์ตรงกับทะเบียนทั้งสอง)"},
    "rep_gap_missing_root": {"zh": "⚠ 這個目錄在本機不存在，無法對賬。",
                             "en": "⚠ This directory does not exist on this host — nothing to reconcile.",
                             "th": "⚠ ไม่พบไดเรกทอรีนี้บนเครื่องนี้ จึงตรวจสอบไม่ได้"},
    "rep_gap_counts": {"zh": "掃到子目錄", "en": "Subdirectories scanned", "th": "ไดเรกทอรีย่อยที่สแกน"},
    "rep_gap_ondisk": {"zh": "其中像成品的", "en": "look publishable", "th": "ที่ดูเป็นฉบับสมบูรณ์"},
    "rep_gap_cat":    {"zh": "編目登記", "en": "in catalogue", "th": "ในสารบัญ"},
    "rep_gap_reg":    {"zh": "版權清冊登記", "en": "in copyright register", "th": "ในทะเบียนลิขสิทธิ์"},
    "rep_gap_th_slug":  {"zh": "磁碟上的 slug", "en": "Slug on disk", "th": "slug บนดิสก์"},
    "rep_gap_th_where": {"zh": "登記情況", "en": "Registration", "th": "การลงทะเบียน"},
    "rep_gap_yes": {"zh": "有", "en": "yes", "th": "มี"},
    "rep_gap_no":  {"zh": "沒有", "en": "no", "th": "ไม่มี"},
    "rep_gap_orphans": {"zh": "反向：登記了、但磁碟上找不到",
                        "en": "Reverse: registered but not found on disk",
                        "th": "ย้อนกลับ: ลงทะเบียนแล้วแต่ไม่พบบนดิสก์"},

    # ---- 內容可見性（管理面板 + 403）----
    "vis_h":       {"zh": "內容可見性", "en": "Content visibility", "th": "การเข้าถึงเนื้อหา"},
    "vis_lede":    {"zh": "設定哪些板塊所有登錄用戶都能看，哪些只給憑邀請碼註冊的用戶。未設的板塊默認「僅邀請碼」。管理員始終能看全部。",
                    "en": "Choose which sections every signed-in user can see, and which are only for invite-code users. Unset sections default to invite-only. Admins always see everything.",
                    "th": "เลือกว่าส่วนใดผู้ใช้ที่ล็อกอินทุกคนเห็นได้ และส่วนใดเฉพาะผู้ใช้ที่มีรหัสเชิญ ส่วนที่ยังไม่ตั้งค่าจะเป็นเฉพาะผู้มีรหัสเชิญ ผู้ดูแลเห็นทั้งหมดเสมอ"},
    "vis_public":  {"zh": "所有人", "en": "Everyone", "th": "ทุกคน"},
    "vis_members": {"zh": "僅邀請碼", "en": "Invite only", "th": "เฉพาะรหัสเชิญ"},
    "vis_section": {"zh": "板塊", "en": "Section", "th": "ส่วน"},
    "vis_who":     {"zh": "誰能看", "en": "Who can see", "th": "ใครเห็นได้"},
    "vis_save":    {"zh": "保存可見性設置", "en": "Save visibility", "th": "บันทึกการตั้งค่า"},
    "vis_saved":   {"zh": "內容可見性已更新。", "en": "Content visibility updated.", "th": "อัปเดตการเข้าถึงเนื้อหาแล้ว"},
    "forbidden_h": {"zh": "此內容僅向持邀請碼的用戶開放", "en": "This content is for invite-code members", "th": "เนื้อหานี้สำหรับผู้มีรหัสเชิญเท่านั้น"},
    "forbidden_msg": {"zh": "你的帳號目前只能訪問公開內容。如果老師給了你邀請碼，可以用它重新註冊一個帳號來解鎖，或聯繫管理員。",
                      "en": "Your account can currently access public content only. If your teacher gave you an invite code, register a new account with it to unlock, or contact the administrator.",
                      "th": "บัญชีของคุณเข้าถึงได้เฉพาะเนื้อหาสาธารณะ หากอาจารย์ให้รหัสเชิญ ลงทะเบียนบัญชีใหม่ด้วยรหัสนั้นเพื่อปลดล็อก หรือติดต่อผู้ดูแล"},
    "forbidden_back": {"zh": "← 返回", "en": "← Back", "th": "← กลับ"},
    "notfound_h": {"zh": "找不到這個頁面", "en": "Page not found", "th": "ไม่พบหน้านี้"},
    "notfound_msg": {"zh": "這個網址不存在，或你目前沒有權限查看。",
                     "en": "This page doesn't exist, or you don't currently have access to it.",
                     "th": "หน้านี้ไม่มีอยู่ หรือคุณยังไม่มีสิทธิ์เข้าถึง"},
    "notfound_back": {"zh": "← 回首頁", "en": "← Back to home", "th": "← กลับหน้าแรก"},
    "nav_prefs":        {"zh": "偏好設置", "en": "Preferences", "th": "ตั้งค่า"},
    "nav_modules":      {"zh": "AI 模組", "en": "AI Modules", "th": "โมดูล AI"},
    "logout":           {"zh": "登出", "en": "Log out", "th": "ออกจากระบบ"},

    # ---- 登錄/註冊錯誤消息 ----
    "err_bad_credentials":  {"zh": "用戶名或密碼錯誤。", "en": "Incorrect username or password.", "th": "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"},
    "err_username_format":  {"zh": "用戶名需 3–32 位，僅限字母、數字、下劃線、連字符。", "en": "Username must be 3–32 characters: letters, digits, underscore, hyphen.", "th": "ชื่อผู้ใช้ต้องมี 3–32 ตัวอักษร: ตัวอักษร ตัวเลข ขีดล่าง ยัติภังค์"},
    "err_password_short":   {"zh": "密碼至少 12 位。", "en": "Password must be at least 12 characters.", "th": "รหัสผ่านต้องมีอย่างน้อย 12 ตัวอักษร"},
    "err_password_common":  {"zh": "這個密碼太常見，容易被猜到，請換一個。", "en": "That password is too common and easy to guess — please choose another.", "th": "รหัสผ่านนี้พบได้ทั่วไปและเดาง่าย กรุณาเลือกรหัสผ่านอื่น"},
    "err_password_mismatch":{"zh": "兩次輸入的密碼不一致。", "en": "The two passwords do not match.", "th": "รหัสผ่านทั้งสองครั้งไม่ตรงกัน"},
    "err_username_taken":   {"zh": "該用戶名已被占用。", "en": "That username is already taken.", "th": "ชื่อผู้ใช้นี้ถูกใช้แล้ว"},
    "err_invite_invalid":   {"zh": "邀請碼無效。", "en": "Invalid invite code.", "th": "รหัสเชิญไม่ถูกต้อง"},
    "err_invite_used":      {"zh": "該邀請碼已用盡（達到人數上限）。", "en": "That invite code is used up (seat limit reached).", "th": "รหัสเชิญนี้ถูกใช้ครบจำนวนแล้ว"},
    "err_invite_expired":   {"zh": "該邀請碼已過期。", "en": "That invite code has expired.", "th": "รหัสเชิญนี้หมดอายุแล้ว"},

    # ---- 泰梵借詞 ----
    "lw_title":      {"zh": "泰-梵借詞表", "en": "Thai–Sanskrit Loanwords", "th": "คำยืมไทย–สันสกฤต"},
    "lw_intro":      {"zh": "泰語中的梵語借詞，附 IAST 轉寫、天城體與詞源。", "en": "Sanskrit loanwords in Thai, with IAST, Devanāgarī and etymology.", "th": "คำยืมสันสกฤตในภาษาไทย พร้อม IAST เทวนาครี และที่มา"},
    "lw_search":     {"zh": "搜索泰語 / IAST / 釋義…", "en": "Search Thai / IAST / gloss…", "th": "ค้นหา ไทย / IAST / ความหมาย…"},
    "lw_col_thai":   {"zh": "泰語詞", "en": "Thai", "th": "คำไทย"},
    "lw_col_skt":    {"zh": "梵語(泰文)", "en": "Skt (Thai script)", "th": "สันสกฤต (อักษรไทย)"},
    "lw_col_iast":   {"zh": "IAST", "en": "IAST", "th": "IAST"},
    "lw_col_dev":    {"zh": "天城體", "en": "Devanāgarī", "th": "เทวนาครี"},
    "lw_col_gloss":  {"zh": "釋義", "en": "Gloss", "th": "ความหมาย"},
    "lw_col_conf":   {"zh": "置信", "en": "Conf.", "th": "ความเชื่อมั่น"},
    "lw_total":      {"zh": "總計", "en": "total", "th": "ทั้งหมด"},
    "lw_download":   {"zh": "下載 CSV", "en": "Download CSV", "th": "ดาวน์โหลด CSV"},
    "lw_review_cta": {"zh": "進入人工校對", "en": "Open review workspace", "th": "ไปยังการตรวจทาน"},
    "lw_browse":     {"zh": "瀏覽全表", "en": "Browse table", "th": "ดูตารางทั้งหมด"},

    # ---- 校對工作頁 ----
    "rv_title":     {"zh": "泰-梵借詞 · 人工校對", "en": "Thai–Skt · Review Workspace", "th": "ตรวจทานคำยืมไทย–สันสกฤต"},
    "rv_intro":     {"zh": "機械與 AI 都拿不準的條目。請核對「梵語(泰文)」原形，確認 IAST 正確或修改。", "en": "Entries machine + AI were unsure about. Check the Thai-script Sanskrit form, then confirm or fix the IAST.", "th": "รายการที่เครื่องและ AI ไม่แน่ใจ โปรดตรวจรูปสันสกฤต (อักษรไทย) แล้วยืนยันหรือแก้ IAST"},
    "rv_progress":  {"zh": "已校", "en": "reviewed", "th": "ตรวจแล้ว"},
    "rv_only_todo": {"zh": "只看未校", "en": "Unreviewed only", "th": "เฉพาะที่ยังไม่ตรวจ"},
    "rv_show_all":  {"zh": "顯示全部", "en": "Show all", "th": "แสดงทั้งหมด"},
    "rv_correct":   {"zh": "✓ 正確", "en": "✓ Correct", "th": "✓ ถูกต้อง"},
    "rv_save":      {"zh": "保存修改", "en": "Save edit", "th": "บันทึกการแก้ไข"},
    "rv_iast_label":{"zh": "IAST 轉寫", "en": "IAST", "th": "IAST"},
    "rv_note_ph":   {"zh": "備註（可選）", "en": "Note (optional)", "th": "หมายเหตุ (ถ้ามี)"},
    "rv_saved":     {"zh": "已保存", "en": "Saved", "th": "บันทึกแล้ว"},
    "rv_done_badge":{"zh": "已校", "en": "done", "th": "เสร็จ"},
    "rv_export":    {"zh": "導出校對結果", "en": "Export reviews", "th": "ส่งออกผลการตรวจ"},
    "rv_empty":     {"zh": "沒有待校條目了 🎉", "en": "Nothing left to review 🎉", "th": "ไม่มีรายการให้ตรวจแล้ว 🎉"},
    "rv_meaning":   {"zh": "釋義", "en": "meaning", "th": "ความหมาย"},

    # ---- 通用單位 ----
    "unit_book":  {"zh": "本", "en": "books", "th": "เล่ม"},
    "unit_part":  {"zh": "部", "en": "titles", "th": "ชุด"},
    "unit_page":  {"zh": "頁", "en": "pp.", "th": "หน้า"},

    # ---- 分類標籤 ----
    "cat_STUDY": {"zh": "互動學習版", "en": "Interactive study editions", "th": "ฉบับเรียนแบบอินเทอร์แอ็กทีฟ"},
    "cat_A": {"zh": "核心教材與讀本", "en": "Core textbooks & readers", "th": "ตำราหลักและบทอ่าน"},
    "cat_B": {"zh": "Mayrhofer–Wackernagel 比較語法主線",
              "en": "Mayrhofer–Wackernagel comparative-grammar mainline",
              "th": "สายหลักไวยากรณ์เปรียบเทียบ Mayrhofer–Wackernagel"},
    "cat_D": {"zh": "已歸檔 · 獨立成果", "en": "Archived & standalone", "th": "จัดเก็บแล้ว · ผลงานเดี่ยว"},

    # ---- 詞典分組 ----
    "dgrp_SA-EN":    {"zh": "梵 → 英", "en": "Sanskrit → English", "th": "สันสกฤต → อังกฤษ"},
    "dgrp_SA-DE":    {"zh": "梵 → 德", "en": "Sanskrit → German", "th": "สันสกฤต → เยอรมัน"},
    "dgrp_SA-FR":    {"zh": "梵 → 法", "en": "Sanskrit → French", "th": "สันสกฤต → ฝรั่งเศส"},
    "dgrp_EN-SA":    {"zh": "英 → 梵", "en": "English → Sanskrit", "th": "อังกฤษ → สันสกฤต"},
    "dgrp_heritage": {"zh": "Héritage du Sanskrit（Huet）", "en": "Héritage du Sanskrit (Huet)", "th": "Héritage du Sanskrit (Huet)"},
    "dgrp_SA-multi": {"zh": "梵 → 多語", "en": "Sanskrit → multilingual", "th": "สันสกฤต → หลายภาษา"},
    "dgrp_kosha":    {"zh": "梵語古典辭書", "en": "Classical kośa lexicons", "th": "พจนานุกรมโบราณ (kośa)"},
    "dgrp_thai":     {"zh": "泰語 · 梵巴詞源", "en": "Thai · Skt/Pali etymology", "th": "ไทย · ที่มาบาลีสันสกฤต"},
    "dgrp_index":    {"zh": "索引 · 百科", "en": "Indexes & encyclopaedic", "th": "ดัชนี · สารานุกรม"},

    # ---- 登錄 ----
    "login_pagetitle": {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},
    "login_sub_suffix": {"zh": "登錄後查閱", "en": "sign in to browse", "th": "เข้าสู่ระบบเพื่อเข้าชม"},
    "f_username": {"zh": "用戶名", "en": "Username", "th": "ชื่อผู้ใช้"},
    "f_password": {"zh": "密碼", "en": "Password", "th": "รหัสผ่าน"},
    "btn_login":  {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},
    "foot_no_account": {"zh": "還沒有帳號？", "en": "No account yet? ", "th": "ยังไม่มีบัญชี? "},
    "link_register": {"zh": "註冊新帳號", "en": "Create an account", "th": "สร้างบัญชีใหม่"},

    # ---- 註冊 ----
    "reg_pagetitle": {"zh": "註冊", "en": "Register", "th": "ลงทะเบียน"},
    "reg_title": {"zh": "註冊帳號", "en": "Create an account", "th": "สร้างบัญชี"},
    "reg_first": {"zh": "這是第一個帳號，將成為管理員。",
                  "en": "This is the first account; it will become the administrator.",
                  "th": "นี่คือบัญชีแรก จะกลายเป็นผู้ดูแลระบบ"},
    "reg_open": {"zh": "免費註冊，開始學習。填寫電郵、用戶名和密碼即可，註冊後可使用閱讀庫、詞典、生詞本、詞形操練等全部工具。",
                 "en": "Sign up free to start learning. Enter your email, a username, and a password — that's it. Once registered you get the reading library, dictionaries, wordbook, drills, and all other tools.",
                 "th": "ลงทะเบียนฟรีเพื่อเริ่มเรียน กรอกอีเมล ชื่อผู้ใช้ และรหัสผ่าน เท่านี้ก็ใช้คลังบทอ่าน พจนานุกรม สมุดคำศัพท์ แบบฝึกผันคำ และเครื่องมือทั้งหมดได้"},
    "err_reg_unavailable": {"zh": "註冊暫時不可用，請稍後再試。", "en": "Registration is temporarily unavailable. Please try again later.", "th": "การลงทะเบียนไม่พร้อมใช้งานชั่วคราว กรุณาลองใหม่ภายหลัง"},
    "hint_username": {"zh": "3–32 位，字母、數字、下劃線、連字符。",
                      "en": "3–32 chars: letters, digits, underscore, hyphen.",
                      "th": "3–32 ตัวอักษร: ตัวอักษร ตัวเลข ขีดล่าง ยัติภังค์"},
    "hint_password": {"zh": "至少 12 位——用三四個隨機詞就很好用。", "en": "At least 12 characters — three or four random words work well.", "th": "อย่างน้อย 12 ตัวอักษร — ใช้คำสุ่มสามสี่คำก็เพียงพอ"},
    "f_password2": {"zh": "確認密碼", "en": "Confirm password", "th": "ยืนยันรหัสผ่าน"},
    "f_email": {"zh": "電郵", "en": "Email", "th": "อีเมล"},
    "hint_email": {"zh": "用於找回密碼與重要通知，不會公開或分享。",
                   "en": "Used for password recovery and important notices — never shown publicly or shared.",
                   "th": "ใช้สำหรับกู้รหัสผ่านและการแจ้งเตือนสำคัญ ไม่เปิดเผยหรือแชร์ต่อ"},
    "err_email_format": {"zh": "請輸入有效的電郵地址。", "en": "Please enter a valid email address.", "th": "กรุณากรอกอีเมลที่ถูกต้อง"},
    "err_email_taken": {"zh": "該電郵已被註冊。", "en": "That email is already registered.", "th": "อีเมลนี้ถูกลงทะเบียนแล้ว"},
    "btn_create": {"zh": "創建帳號", "en": "Create account", "th": "สร้างบัญชี"},
    "foot_have_account": {"zh": "已有帳號？", "en": "Already have an account? ", "th": "มีบัญชีอยู่แล้ว? "},
    "link_login": {"zh": "登錄", "en": "Sign in", "th": "เข้าสู่ระบบ"},

    # ---- 儀表盤 ----
    "dash_pagetitle": {"zh": "進度", "en": "Progress", "th": "ความคืบหน้า"},
    "updated_at": {"zh": "更新於", "en": "Updated", "th": "ปรับปรุงเมื่อ"},
    "pipeline_h": {"zh": "處理流水線", "en": "Processing pipeline", "th": "สายการผลิต"},
    "pipeline_meta": {"zh": "每本書都沿這五步推進", "en": "every book advances through these five steps", "th": "หนังสือทุกเล่มดำเนินไปตามห้าขั้นนี้"},
    "mainline_h": {"zh": "研究主線", "en": "Research mainline", "th": "สายหลักการวิจัย"},
    "matrix_h": {"zh": "書目矩陣", "en": "Book matrix", "th": "เมทริกซ์รายการหนังสือ"},
    "matrix_meta": {"zh": "已 OCR 完成、可在線閱讀的 {n} 本",
                    "en": "{n} books OCR-complete and readable online",
                    "th": "หนังสือ {n} เล่มที่ OCR เสร็จและอ่านออนไลน์ได้"},
    "issues_h": {"zh": "待處理 · 遺留問題", "en": "Pending · open issues", "th": "ค้างดำเนินการ · ปัญหาที่เหลือ"},

    # ---- 文獻庫 ----
    "lib_pagetitle": {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "lib_total": {"zh": "共 {n} 本", "en": "{n} books in total", "th": "ทั้งหมด {n} เล่ม"},
    "lib_h": {"zh": "文獻庫", "en": "Library", "th": "คลังเอกสาร"},
    "lib_lede": {"zh": "已校對 / OCR 完成、可在線閱讀的文本。點開任一本進入閱讀頁。",
                 "en": "Proofread / OCR-complete texts, readable online. Open any title to read.",
                 "th": "ตัวบทที่ตรวจทาน / OCR เสร็จ อ่านออนไลน์ได้ คลิกเล่มใดก็ได้เพื่ออ่าน"},

    # ---- 閱讀頁 ----
    "back_to_library": {"zh": "← 返回文獻庫", "en": "← Back to library", "th": "← กลับสู่คลังเอกสาร"},
    "toc": {"zh": "目錄", "en": "Contents", "th": "สารบัญ"},
    "dl_md_title": {"zh": "下載 Markdown 源文件", "en": "Download Markdown source", "th": "ดาวน์โหลดไฟล์ต้นฉบับ Markdown"},

    # ---- 詞典庫 ----
    "dict_pagetitle": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "dict_count": {"zh": "{n} 部", "en": "{n} titles", "th": "{n} ชุด"},
    "dict_h": {"zh": "詞典庫", "en": "Dictionaries", "th": "พจนานุกรม"},
    "dict_lede": {"zh": "MDict 格式，導入 GoldenDict-ng 等軟件離線使用。詞典檔案包含 .mdx、.mdd 及 CSS 樣式表。",
                  "en": "MDict format, for offline use in GoldenDict-ng and similar. Each download bundles .mdx, .mdd and the CSS stylesheet.",
                  "th": "รูปแบบ MDict สำหรับใช้ออฟไลน์ใน GoldenDict-ng และโปรแกรมอื่น ๆ แต่ละไฟล์รวม .mdx, .mdd และสไตล์ชีต CSS"},
    "font_h": {"zh": "配套字體", "en": "Companion fonts", "th": "ฟอนต์ประกอบ"},
    "font_note": {"zh": "字體已內嵌於每本詞典的 MDD 中，GoldenDict-ng 自動使用。如需在系統層面安裝（令其他應用也能正確渲染 IAST），可從此下載。",
                  "en": "Fonts are embedded in each dictionary's MDD and used automatically by GoldenDict-ng. To install them system-wide (so other apps render IAST correctly), download them here.",
                  "th": "ฟอนต์ฝังอยู่ใน MDD ของพจนานุกรมแต่ละเล่มและ GoldenDict-ng ใช้โดยอัตโนมัติ หากต้องการติดตั้งระดับระบบ (ให้แอปอื่นแสดง IAST ถูกต้อง) ดาวน์โหลดได้ที่นี่"},
    "font_weights": {"zh": "4 個字重（R / B / I / BI）", "en": "4 weights (R / B / I / BI)", "th": "4 น้ำหนัก (R / B / I / BI)"},
    "font_all": {"zh": "全部字體", "en": "All fonts", "th": "ฟอนต์ทั้งหมด"},
    "font_all_desc": {"zh": "三個字族共 12 個 .ttf 文件", "en": "Three families, 12 .ttf files", "th": "สามตระกูล รวม 12 ไฟล์ .ttf"},
    "th_dict": {"zh": "詞典", "en": "Dictionary", "th": "พจนานุกรม"},
    "th_author": {"zh": "作者", "en": "Author", "th": "ผู้แต่ง"},
    "th_year": {"zh": "年份", "en": "Year", "th": "ปี"},
    "th_dictfile": {"zh": "詞典檔案", "en": "Dictionary file", "th": "ไฟล์พจนานุกรม"},
    "th_source": {"zh": "源文件", "en": "Source file", "th": "ไฟล์ต้นฉบับ"},
    "dict_source_tip": {"zh": "MDict 鍵值源碼", "en": "MDict key-value source", "th": "ซอร์สคีย์-ค่า MDict"},
    "th_preview": {"zh": "預覽", "en": "Preview", "th": "ดูตัวอย่าง"},
    "preview_btn": {"zh": "預覽 nara", "en": "Preview nara", "th": "ดู nara"},
    "preview_title": {"zh": "詞條預覽", "en": "Entry preview", "th": "ตัวอย่างรายการ"},
    "preview_lede": {"zh": "下方爲該詞典中「nara（人）」一條的眞實渲染效果（與下載的 MDX 樣式一致）。",
                     "en": "Below is this dictionary's actual rendering of the entry “nara” (man) — identical to the downloaded MDX styling.",
                     "th": "ด้านล่างคือการแสดงผลจริงของรายการ “nara” (คน) ในพจนานุกรมนี้ ตรงกับสไตล์ของ MDX ที่ดาวน์โหลด"},
    "preview_fallback": {"zh": "本詞典無「nara」詞頭，改示首條「{w}」作樣式參考。",
                         "en": "This dictionary has no “nara” headword; showing its first entry “{w}” as a style sample instead.",
                         "th": "พจนานุกรมนี้ไม่มีหัวคำ “nara” จึงแสดงรายการแรก “{w}” เป็นตัวอย่างสไตล์แทน"},
    "preview_close": {"zh": "關閉", "en": "Close", "th": "ปิด"},

    # ---- 理念 / About ----
    "about_pagetitle": {"zh": "理念與方法", "en": "About & Method", "th": "แนวคิดและวิธีการ"},
    "about_h": {"zh": "理念與方法", "en": "About & Method", "th": "แนวคิดและวิธีการ"},
    "about_lede": {"zh": "本項目背後的方法論與理念——梵語教學、翻譯、OCR 數字化、文獻分流、可持續性、全文庫與線上閱讀庫。",
                   "en": "The methodology and ideas behind this project — Sanskrit teaching, translation, OCR digitisation, document triage, sustainability, text corpora and the online reading library.",
                   "th": "ระเบียบวิธีและแนวคิดเบื้องหลังโครงการนี้ — การสอนสันสกฤต การแปล การแปลงเป็นดิจิทัล การคัดแยกเอกสาร ความยั่งยืน คลังข้อความ และห้องอ่านออนไลน์"},
    "about_01": {"zh": "梵語教學專案", "en": "Sanskrit Teaching Project", "th": "โครงการสอนสันสกฤต"},
    "about_02": {"zh": "翻譯方案", "en": "How We Translate", "th": "วิธีการแปล"},
    "about_03": {"zh": "OCR 與數字化方案", "en": "OCR & Digitisation", "th": "แนวทาง OCR"},
    "about_04": {"zh": "OCR Triage 決策流程", "en": "OCR Triage Process", "th": "การคัดแยกงาน OCR"},
    "about_05": {"zh": "雲算力與可持續性", "en": "Compute & Sustainability", "th": "พลังประมวลผลและความยั่งยืน"},
    "about_06": {"zh": "梵語全文庫：來源與品質", "en": "Sanskrit Text Corpora: Sources & Quality", "th": "คลังข้อความสันสกฤต: แหล่งและคุณภาพ"},
    "about_07": {"zh": "線上梵語閱讀庫：架構與方法", "en": "Online Sanskrit Reading Library: Architecture & Method", "th": "ห้องอ่านสันสกฤตออนไลน์: สถาปัตยกรรมและวิธีการ"},
    "about_08": {"zh": "梵語語音與自託管模型", "en": "Sanskrit Speech and Self-Hosted Models", "th": "เสียงภาษาสันสกฤตและแบบจำลองโฮสต์ด้วยตนเอง"},
    "about_09": {"zh": "梵語詞形操練", "en": "Sanskrit Morphological Drill", "th": "แบบฝึกหัดรูปคำภาษาสันสกฤต"},

    # ---- Contact / 留言板 ----
    "contact_h": {"zh": "留言板 · 問題回報", "en": "Contact / Report a Problem", "th": "กระดานข้อความ / แจ้งปัญหา"},
    "contact_sub": {"zh": "網站哪裡壞了、慢了、看不懂——寫在這裡，全體登錄用戶可見，管理員會逐條處理。",
                    "en": "Anything broken, slow, or confusing — post it here. Visible to all logged-in users; the admin works through them in order.",
                    "th": "อะไรพัง ช้า หรือเข้าใจยาก — เขียนไว้ที่นี่ ผู้ใช้ที่เข้าสู่ระบบทุกคนมองเห็น ผู้ดูแลจะทยอยแก้ไข"},
    "contact_f_body": {"zh": "留言內容", "en": "Message", "th": "ข้อความ"},
    "contact_f_placeholder": {"zh": "例如：《薄伽梵歌》第 3 章第 5 頌的音頻播放不了……",
                              "en": "e.g. the audio button on Gītā 3.5 doesn't play…",
                              "th": "เช่น ปุ่มเล่นเสียงของ Gītā บทที่ 3 โศลก 5 กดไม่ทำงาน…"},
    "contact_btn_post": {"zh": "發布留言", "en": "Post", "th": "โพสต์"},
    "contact_empty": {"zh": "還沒有留言——第一個踩坑的人往往就是你。", "en": "No messages yet — someone has to be first.", "th": "ยังไม่มีข้อความ — เป็นคนแรกได้เลย"},
    "contact_posted": {"zh": "已發布，謝謝回報。", "en": "Posted — thanks for the report.", "th": "โพสต์แล้ว ขอบคุณที่แจ้ง"},
    "contact_err_empty": {"zh": "留言不能是空的。", "en": "Message can't be empty.", "th": "ข้อความห้ามว่าง"},
    "contact_err_generic": {"zh": "發布失敗，請稍後再試。", "en": "Couldn't post — please try again shortly.", "th": "โพสต์ไม่สำเร็จ โปรดลองใหม่อีกครั้ง"},
    "contact_btn_delete": {"zh": "刪除", "en": "Delete", "th": "ลบ"},
    "contact_confirm_delete": {"zh": "確定刪除這則留言？此操作不可逆。", "en": "Delete this message? This cannot be undone.", "th": "ยืนยันลบข้อความนี้? การกระทำนี้ย้อนกลับไม่ได้"},
    "contact_deleted": {"zh": "留言已刪除。", "en": "Message deleted.", "th": "ลบข้อความแล้ว"},

    # ---- Reader / 解析閱讀 ----
    "reader_lib_pre": {"zh": "不貼文本也可以——271 部金標語料就在站內：",
                       "en": "No need to paste — 271 gold-annotated texts live on this site:",
                       "th": "ไม่ต้องวางข้อความก็ได้ — ตัวบทมาตรฐานทอง 271 เรื่องอยู่ในเว็บนี้:"},
    "reader_lib_link": {"zh": "打開閱讀庫 →", "en": "open the Reading Library →", "th": "เปิดห้องอ่าน →"},
    "reader_dicts_label": {"zh": "詞典（可多選）：", "en": "Dictionaries (multi-select):", "th": "พจนานุกรม (เลือกได้หลายเล่ม):"},
    "reader_click_hint": {"zh": "↑ 點上方任一詞：浮卡顯示語法與所選各詞典的釋義；每條釋義右上「＋收」存入生詞本（生詞本見頂欄，可導出 Anki 卡組）。",
                          "en": "↑ Click any word above: a popup shows its grammar and glosses from your selected dictionaries; press “+ save” on a gloss to add it to your word bank (see the nav bar; exportable as an Anki deck).",
                          "th": "↑ คลิกคำใดก็ได้ด้านบน: การ์ดลอยจะแสดงไวยากรณ์และคำแปลจากพจนานุกรมที่เลือก กด «+ เก็บ» เพื่อบันทึกเข้าคลังคำ (ดูในแถบเมนู ส่งออกเป็นสำรับ Anki ได้)"},
    "reader_save": {"zh": "＋收", "en": "+ save", "th": "+ เก็บ"},
    "reader_saved": {"zh": "✓ 已收", "en": "✓ saved", "th": "✓ เก็บแล้ว"},
    "reader_pagetitle": {"zh": "解析閱讀", "en": "Reader", "th": "อ่านวิเคราะห์"},
    "reader_h": {"zh": "解析閱讀", "en": "Sanskrit Reader", "th": "เครื่องอ่านสันสกฤต"},
    "reader_lede": {"zh": "粘貼一段 IAST 轉寫的梵文，點任一詞即可查出其原形、變格／變位與各家詞典釋義。",
                    "en": "Paste a passage of IAST Sanskrit and click any word to see its lemma, inflection, and dictionary glosses.",
                    "th": "วางข้อความสันสกฤต (IAST) แล้วคลิกคำใดก็ได้เพื่อดูรูปเดิม การผันคำ และความหมายจากพจนานุกรม"},
    "reader_input_label": {"zh": "梵文段落（IAST）", "en": "Sanskrit passage (IAST)", "th": "ข้อความสันสกฤต (IAST)"},
    "reader_analyze_btn": {"zh": "解析", "en": "Analyse", "th": "วิเคราะห์"},
    "reader_sample_btn": {"zh": "示例", "en": "Sample", "th": "ตัวอย่าง"},
    "reader_clear_btn": {"zh": "清空", "en": "Clear", "th": "ล้าง"},
    "reader_hint": {"zh": "點擊下方任一詞 →", "en": "Click any word below →", "th": "คลิกคำด้านล่าง →"},
    "reader_panel_empty": {"zh": "點擊文中的詞查看分析。", "en": "Click a word in the text to see its analysis.", "th": "คลิกคำในข้อความเพื่อดูการวิเคราะห์"},
    "reader_lemma": {"zh": "原形", "en": "Lemma", "th": "รูปเดิม"},
    "reader_analysis": {"zh": "語法分析", "en": "Analysis", "th": "การวิเคราะห์"},
    "reader_senses": {"zh": "詞典釋義", "en": "Dictionary", "th": "พจนานุกรม"},
    "reader_none": {"zh": "未在變格／變位表中找到此形。可能是連寫 sandhi（試着空格拆開）、複合詞，或不在詞表內。",
                    "en": "Not found in the inflection tables. It may be sandhi-joined (try splitting), a compound, or out of vocabulary.",
                    "th": "ไม่พบในตารางการผันคำ อาจเป็นสนธิที่เชื่อมกัน (ลองแยกคำ) คำสมาส หรืออยู่นอกคลังคำ"},
    "reader_verbnote": {"zh": "涵蓋名詞變格與動詞變位（基本及使役／願望／强調變位）。不拆連寫 sandhi——複合連寫的詞請用空格分開後再點。",
                        "en": "Covers noun declension and verb conjugation (primary plus causative / desiderative / intensive). Sandhi is not split — separate run-together words with spaces before clicking.",
                        "th": "ครอบคลุมการผันนามและกริยา (ปฐม รวมทั้งเหตุ / ปรารถนา / ย้ำ) ไม่แยกสนธิ — โปรดเว้นวรรคคำที่เชื่อมกันก่อนคลิก"},

    # ---- 頁腳署名 ----
    "foot_by": {"zh": "創建與編纂", "en": "Created & compiled by", "th": "สร้างและเรียบเรียงโดย"},
    "foot_credits": {"zh": "引用與致謝", "en": "Cite & Credits", "th": "การอ้างอิงและกิตติกรรม"},
    "foot_lic_scope": {"zh": "原創部分", "en": "Original content", "th": "งานต้นฉบับ"},
    "foot_upstream": {
        "zh": "詞典數據經科隆數字梵語詞典（CDSL, CC BY-NC-SA 3.0）數字化；逐詞語法分析取自 Digital Corpus of Sanskrit（DCS, CC BY 4.0）；Héritage 詞典與語法引擎 © Gérard Huet（LGPLLR）。第三方文本、詞典、翻譯、音頻各依其自身許可——逐項見致謝頁。",
        "en": "Dictionary data digitised by the Cologne Digital Sanskrit Dictionaries (CDSL, CC BY-NC-SA 3.0); per-word grammatical analysis from the Digital Corpus of Sanskrit (DCS, CC BY 4.0); Héritage dictionary & grammatical engine © Gérard Huet (LGPLLR). Third-party texts, dictionaries, translations and audio remain under their own licences — itemised on the Credits page.",
        "th": "ข้อมูลพจนานุกรมแปลงเป็นดิจิทัลโดย Cologne Digital Sanskrit Dictionaries (CDSL, CC BY-NC-SA 3.0); การวิเคราะห์ไวยากรณ์ระดับคำจาก Digital Corpus of Sanskrit (DCS, CC BY 4.0); พจนานุกรมและเครื่องวิเคราะห์ Héritage © Gérard Huet (LGPLLR) ข้อความ พจนานุกรม คำแปล และเสียงจากภายนอกยังอยู่ภายใต้สัญญาอนุญาตของตน — ดูรายการในหน้ากิตติกรรม"},

    # ---- 引用與致謝頁 ----
    "credits_pagetitle": {"zh": "引用與致謝", "en": "Cite & Credits", "th": "การอ้างอิงและกิตติกรรม"},
    "credits_h": {"zh": "引用與致謝", "en": "Citation & Credits", "th": "การอ้างอิงและกิตติกรรม"},
    "credits_intro": {
        # 260804 修：原本這句把「MITRA」列進語法分析來源，但 MITRA（gemma-2-mitra）
        # 只做梵→英翻譯，完全沒有語法分析能力；真正做語法分析的是 ByT5
        # （dharmamitra/byt5-sanskrit-analyzers）。兩者同屬上游 Dharmamitra 研究
        # 專案（UC Berkeley BALab），這正是混淆的來源——站方文案不該延續這個混淆，
        # MITRA 移去下面翻譯那句，語法分析這句改列 ByT5。
        "zh": "本資源由 {a} 選編、數字化與翻譯，匯集公有領域梵語辭書、OCR 校理的文獻、開放語料與語法分析（DCS、Héritage、ByT5、CBETA、SuttaCentral 等），輔以 MITRA 機器翻譯、以及自製教學膠囊與合成音頻。下方 colophon 逐項列出每個第三方來源及其許可。",
        "en": "This resource is compiled, digitised and translated by {a}, bringing together public-domain Sanskrit lexica, OCR-edited texts, open corpora and grammatical analysis (DCS, Héritage, ByT5, CBETA, SuttaCentral, etc.), MITRA machine translation, and original teaching capsules and synthesised audio. The colophon below itemises every third-party source and its licence.",
        "th": "ทรัพยากรนี้เรียบเรียง แปลงเป็นดิจิทัล และแปลโดย {a} รวบรวมพจนานุกรมสันสกฤตสาธารณสมบัติ ข้อความที่ปรับแก้ด้วย OCR คลังข้อความและการวิเคราะห์ไวยากรณ์แบบเปิด (DCS, Héritage, ByT5, CBETA, SuttaCentral ฯลฯ) ร่วมกับการแปลด้วยเครื่อง MITRA และแคปซูลการสอนและเสียงสังเคราะห์ที่จัดทำเอง โดยรายการด้านล่างระบุแหล่งที่มาภายนอกแต่ละรายการพร้อมสัญญาอนุญาต"},
    "credits_cite_h": {"zh": "如何引用本資源", "en": "How to cite this resource", "th": "วิธีอ้างอิงทรัพยากรนี้"},
    "credits_cite_note": {
        "zh": "若您在研究或教學中使用了本站，敬請按下列格式引用：",
        "en": "If you use this site in research or teaching, please cite it as follows:",
        "th": "หากท่านใช้เว็บไซต์นี้ในการวิจัยหรือการสอน โปรดอ้างอิงตามรูปแบบต่อไปนี้:"},
    "credits_sources_h": {"zh": "來源與致謝", "en": "Sources & acknowledgements", "th": "แหล่งที่มาและกิตติกรรมประกาศ"},
    "credits_src_cdsl": {
        "zh": "梵英／梵德／梵法等辭書（Monier-Williams、Apte、Böhtlingk-Roth 等）的數字化文本來自科隆數字梵語詞典（Cologne Digital Sanskrit Dictionaries, CDSL，科隆大學）。",
        "en": "The digitised texts of the Sanskrit–English/German/French lexica (Monier-Williams, Apte, Böhtlingk-Roth, etc.) come from the Cologne Digital Sanskrit Dictionaries (CDSL), Universität zu Köln.",
        "th": "ข้อความดิจิทัลของพจนานุกรมสันสกฤต–อังกฤษ/เยอรมัน/ฝรั่งเศส (Monier-Williams, Apte, Böhtlingk-Roth ฯลฯ) มาจาก Cologne Digital Sanskrit Dictionaries (CDSL) มหาวิทยาลัยโคโลญ"},
    "credits_src_heritage": {
        "zh": "Héritage du Sanskrit 梵語詞典，以及變格／變位語法引擎，係 Gérard Huet（sanskrit.inria.fr）之作品。本站的英、泰、中譯本爲在其基礎上的派生翻譯。",
        "en": "The Héritage du Sanskrit dictionary and the declension/conjugation grammatical engine are the work of Gérard Huet (sanskrit.inria.fr). The English, Thai and Chinese versions here are derivative translations built upon it.",
        "th": "พจนานุกรม Héritage du Sanskrit และเครื่องวิเคราะห์การผันนาม/กริยา เป็นผลงานของ Gérard Huet (sanskrit.inria.fr) ฉบับภาษาอังกฤษ ไทย และจีนในที่นี้เป็นงานแปลต่อยอด"},
    "credits_src_public": {
        "zh": "各部源辭書（19 世紀至 20 世紀初）本身屬公有領域學術成果，其原作者已標注於詞典庫各條目。",
        "en": "The source lexica themselves (19th to early 20th century) are public-domain scholarship; their original authors are credited on each entry in the dictionary library.",
        "th": "ตัวพจนานุกรมต้นฉบับ (คริสต์ศตวรรษที่ 19 ถึงต้นศตวรรษที่ 20) เป็นผลงานวิชาการสาธารณสมบัติ ผู้แต่งดั้งเดิมระบุไว้ในแต่ละรายการของคลังพจนานุกรม"},
    "credits_colophon_h": {"zh": "逐項來源與許可", "en": "Full source & licence manifest", "th": "รายการแหล่งที่มาและสัญญาอนุญาตทั้งหมด"},
    "credits_colophon_note": {
        "zh": "下列各項各依其自身許可，未被本站原創許可重新許可；標「須署名／相同方式共享／非商業／禁改」者請按其條款使用。",
        "en": "Each item below stays under its own licence and is not re-licensed by this site’s own terms; where an item is marked attribution / ShareAlike / NonCommercial / NoDerivatives, honour those terms.",
        "th": "แต่ละรายการด้านล่างอยู่ภายใต้สัญญาอนุญาตของตนเอง มิได้ถูกอนุญาตใหม่ด้วยเงื่อนไขของเว็บนี้; หากระบุ ต้องให้เครดิต/แบ่งปันแบบเดียวกัน/ไม่เชิงพาณิชย์/ห้ามดัดแปลง โปรดปฏิบัติตามนั้น"},
    "credits_grp_dict": {"zh": "詞典與辭書", "en": "Dictionaries & lexica", "th": "พจนานุกรมและอภิธาน"},
    "credits_grp_corpus": {"zh": "語料與語法分析", "en": "Corpus & grammatical analysis", "th": "คลังข้อความและการวิเคราะห์ไวยากรณ์"},
    "credits_kale_note": {
        "zh": "作者身故後才出版（標題頁署「Late」），已於泰國（歿後 50 年）、印度（60 年）等法域進入公有領域；本站的泰語闡述以 Kale 的分節為引用骨架自行撰寫，非其散文之翻譯。",
        "en": "Published posthumously (title page reads “Late”); public domain in Thailand (life+50), India (life+60), and similar jurisdictions. The Thai exposition here uses Kale's section numbering as a citation scaffold and is an original composition, not a translation of his prose.",
        "th": "ตีพิมพ์หลังผู้แต่งถึงแก่กรรม (หน้าปกระบุ “Late”) เป็นสาธารณสมบัติแล้วในไทย (50 ปีหลังมรณกรรม) อินเดีย (60 ปี) และเขตอำนาจศาลที่คล้ายกัน เนื้อหาภาษาไทยในที่นี้ใช้เลขมาตราของ Kale เป็นโครงอ้างอิง เป็นงานเรียบเรียงต้นฉบับ ไม่ใช่การแปลร้อยแก้วของเขา",
    },
    "credits_grp_trans": {"zh": "翻譯與對齊語料", "en": "Translations & parallel corpora", "th": "คำแปลและคลังข้อความคู่ขนาน"},
    "credits_grp_mmk": {"zh": "中論（MMK）閱讀", "en": "Mūlamadhyamakakārikā reading", "th": "การอ่านมูลมัธยมกการิกา"},
    "credits_grp_audio": {"zh": "音頻", "en": "Audio", "th": "เสียง"},
    "credits_grp_fonts": {"zh": "字體", "en": "Fonts", "th": "แบบอักษร"},
    "credits_grp_tools": {"zh": "工具與衍生數據", "en": "Tools & derived data", "th": "เครื่องมือและข้อมูลอนุพันธ์"},
    "credits_grp_restricted": {"zh": "受限 / 保留版権材料", "en": "Restricted / all-rights-reserved", "th": "วัสดุจำกัดสิทธิ์ / สงวนลิขสิทธิ์"},
    "credits_restricted_note": {
        "zh": "以下材料仍屬其作者與出版社版権，未經開放許可；僅對註冊用戶限量檢索／有限訪問，不提供再分發，各歸其權利人。",
        "en": "The materials below remain the copyright of their authors and publishers with no open licence; they are offered only as limited search / access to registered users, are not redistributed, and are credited to their rights-holders.",
        "th": "วัสดุด้านล่างยังเป็นลิขสิทธิ์ของผู้แต่งและสำนักพิมพ์ ไม่มีสัญญาอนุญาตแบบเปิด; ให้บริการเฉพาะการค้นหา/การเข้าถึงแบบจำกัดแก่ผู้ลงทะเบียนเท่านั้น ไม่มีการเผยแพร่ซ้ำ และให้เครดิตแก่เจ้าของสิทธิ์"},
    "credits_license_h": {"zh": "許可協議", "en": "Licence", "th": "สัญญาอนุญาต"},
    "credits_license_note": {
        "zh": "本站的原創部分（網站、OCR 校理文本、多語翻譯）以 {lic} 協議發佈：可自由分享與改作，唯須署名、不得商用、衍生作品須採用相同協議。上游材料（CDSL、Héritage 等）仍受其各自許可約束。",
        "en": "The original parts of this site (the website, OCR-edited texts, multilingual translations) are released under {lic}: free to share and adapt, with attribution, non-commercially, and derivatives under the same licence. Upstream materials (CDSL, Héritage, etc.) remain under their own licences.",
        "th": "ส่วนที่เป็นงานต้นฉบับของเว็บไซต์นี้ (ตัวเว็บ ข้อความ OCR คำแปลหลายภาษา) เผยแพร่ภายใต้ {lic}: แบ่งปันและดัดแปลงได้ โดยต้องให้เครดิต ไม่ใช่เชิงพาณิชย์ และงานต่อยอดต้องใช้สัญญาเดียวกัน ส่วนวัสดุต้นทาง (CDSL, Héritage ฯลฯ) ยังอยู่ภายใต้สัญญาของตน"},
    "credits_back": {"zh": "← 返回", "en": "← Back", "th": "← กลับ"},

    # ---- AI 模組（260811 Phase 2）：templates/modules.html 靜態殼層字串。
    # 動態渲染的清單項目/表單內文字（含錯誤訊息、按鈕態）走頁面自己的 JS 端
    # T 字典（同 static/reader/read.html 既有做法：AI 面板高頻互動內容用
    # 客戶端 T，不是每個狀態切換都跑一趟 Jinja），這裡只收伺服器渲染一次的殼。
    "modules_h1": {"zh": "AI 模組", "en": "AI Modules", "th": "โมดูล AI"},
    "modules_hint": {
        "zh": "模組＝一段指令＋一或多位 AI 參與者。建一個模組，之後就能在閱讀器裡一鍵對當前段落或範圍觸發它——單人模組像一次翻譯／討論，多人模組就是一場圓桌。",
        "en": "A module is an instruction plus one or more AI participants. Once created, trigger it with one click from the reader against the current passage or scope — a single-participant module behaves like a translate/discuss action, a multi-participant one is a roundtable.",
        "th": "โมดูลคือคำสั่งบวกกับผู้ร่วมสนทนา AI หนึ่งคนขึ้นไป เมื่อสร้างแล้วสามารถกดใช้งานได้ทันทีจากตัวอ่านกับข้อความหรือขอบเขตปัจจุบัน — โมดูลผู้ร่วมคนเดียวทำงานเหมือนการแปล/อภิปราย ส่วนหลายคนก็คือโต๊ะกลม"},
    "modules_new_btn": {"zh": "＋ 新增模組", "en": "＋ New module", "th": "＋ สร้างโมดูลใหม่"},
}


# ---- 簡體中文合併（260814）----
# i18n_hans.py 由 scripts/gen_zh_hans.py 生成，不手寫、不進 git diff 手改。
# 缺這個檔案（尚未跑過生成腳本）時吞掉 ImportError：STRINGS/STATUS 裡的每一項
# 就只是沒有 "hans" 欄位，t()/status_label() 既有的容錯會自動退回繁體 zh。
try:
    from .i18n_hans import STRINGS_HANS, STATUS_HANS
    for _k, _v in STRINGS_HANS.items():
        if _k in STRINGS:
            STRINGS[_k]["hans"] = _v
    for _k, _v in STATUS_HANS.items():
        if _k in STATUS:
            STATUS[_k]["hans"] = _v
    del _k, _v
except ImportError:
    pass
