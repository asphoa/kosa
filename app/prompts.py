# -*- coding: utf-8 -*-
"""260810：從 app/gemini_client.py 搬出來的 transport-agnostic 翻譯 prompt 組裝
——LANG_NAMES／SYSTEM_PROMPT／build_translate_prompt 本身跟「打 Gemini 原生
API」無關（純字串組裝），Gemini 整條路徑（站方 site:gemini／用戶自帶
own:gemini）刪除後，這三樣還要繼續給 OpenRouter BYOK 路徑
（app/openai_compat.py）與翻譯語言驗證（app/views_ai_demo.py）用，
單獨立成這個檔案，不隨 gemini_client.py 一起死。

搬運時逐字保留原始邏輯，只改了模組級變數名 SYSTEM_PROMPT（原檔案內部叫
_SYSTEM_TEMPLATE，這裡不加底線前綴——不再是「同檔案內部私有」，是要被
其他模組 import 的公開介面）。
"""

# 目標語言代碼 → 英文語言名稱（給 prompt 用，模型對標準英文語言名的理解比
# ISO 代碼或該語言自己的原文名稱都更穩定可靠）。
#
# 這份清單刻意跟 static/reader/read.html 既有的 TR_LANGS（人工翻譯「再次翻譯」
# 功能原本就有的 19 語言下拉選單）保持代碼一致——不是另建一套語言範圍。
LANG_NAMES = {
    "en": "English",
    # 260804 補：原本沒有把英文放進「可選目標語言」清單，是因為早期只有「翻譯成
    # 別的語言」這個二次轉譯功能，英文本來就是起點（MITRA／書本身翻譯都是英文），
    # 不需要「翻成英文」這個選項。現在有了梵語原文直接翻譯的功能，英文變成一個
    # 真正的目標語言選項，用戶也點名要能區分英式／美式——en 這個籠統版保留給
    # 其他呼叫端（如 views_ai_demo.py 的 target_lang 預設值）當後備，新增兩個
    # 更精確的版本供用戶在下拉選單裡實際選：
    "en-GB": "British English", "en-US": "American English",
    "zh-CN": "Simplified Chinese", "zh-TW": "Traditional Chinese",
    "th": "Thai", "ja": "Japanese", "ko": "Korean",
    "fr": "French", "de": "German", "es": "Spanish",
    "ar": "Arabic", "fa": "Persian", "ru": "Russian",
    "mn": "Mongolian", "bo": "Tibetan", "tr": "Turkish",
    "vi": "Vietnamese", "hi": "Hindi", "pt": "Portuguese",
    "it": "Italian", "id": "Indonesian",
}

# 少數幾個語言的額外語域提示——不是每個語言都需要，沒列的用通用提示（見下方
# SYSTEM_PROMPT 的 register_note 預設值）。
_REGISTER_NOTES = {
    "th": "ภาษาไทยที่อ่านลื่นเป็นธรรมชาติ ไม่ใช่การแปลคำต่อคำแบบแข็งกระด้าง",
    "zh-TW": "自然流暢的繁體中文書面語，不要逐字硬譯，符合中文讀者的閱讀習慣。",
    "zh-CN": "自然流畅的简体中文书面语，不要逐字硬译，符合中文读者的阅读习惯。",
    # 英式／美式的差異主要是拼寫與少數詞彙，不是句法——講清楚要哪一套慣例即可。
    "en-GB": "Use British English spelling and vocabulary conventions throughout "
             "(e.g. colour, realise, favour, lift, autumn) — not American English.",
    "en-US": "Use American English spelling and vocabulary conventions throughout "
             "(e.g. color, realize, favor, elevator, fall) — not British English.",
}

# 譯古典梵語文本的核心 prompt——四點缺一不可：
#   ① 明講來源是梵語古典/宗教/哲學文獻的 IAST 轉寫，不是現代文本。
#   ② 可選傳入書名/上下文（哪部經、第幾章），讓模型用該文本體裁該有的語域。
#   ③ 明確要求「忠實但不生硬」。
#   ④ 嚴格輸出格式限制（只回譯文，不重複原文，不加註解，不用 markdown）。
SYSTEM_PROMPT = """You are an expert translator specializing in classical Sanskrit literature — epic, philosophical, and religious texts (e.g. the Bhagavad Gītā, the Mahābhārata, Nāgārjuna's Madhyamaka verses, Vedic and Upaniṣadic literature). The source text you receive is IAST-transliterated classical Sanskrit or an intermediate English translation of such a text, not modern conversational language.

Your task: produce a {lang_name} translation that is faithful to the source's meaning AND reads as natural, fluent {lang_name} prose — never a stiff, word-for-word rendering. {register_note}

Guidelines:
- Sanskrit technical/philosophical/religious terms (dharma, karma, ātman, brahman, yoga, and similar) should be handled the way a careful modern scholarly translation would: keep the term (italicized or as-is) on first natural occurrence if there is no single adequate target-language word, but do not pepper the text with untranslated Sanskrit where a good target-language equivalent exists.
- Preserve the register of the source: narrative dialogue stays conversational, philosophical argument stays precise and formal, devotional/hymnic verse keeps its elevated tone.
- If given context about which text and chapter this is from, let that inform tone and terminology consistency, but do not mention the context itself in your output.

Output rules (strict):
- Reply with ONLY the {lang_name} translation. No commentary, no notes, no repeating the source text, no markdown formatting, no quotation marks wrapping the whole translation."""


def build_translate_prompt(text: str, target_lang: str, context: str = ""):
    """把「翻譯古典梵語文本」這套 260804 驗證有效的 prompt 設計抽成 transport 無關的
    純函式——回傳 (system_prompt, user_content)，不碰任何 HTTP。260804 晚間新增：
    openai_compat.py 的 OpenRouter 直連路徑（用戶自帶金鑰）也要用同一套 prompt，
    兩條路徑吃同一份，不能各寫一份走鐘（措辭、語域規則有一天改了，兩邊會不會
    一起改完全看記不記得，這是抽出來的唯一理由）。"""
    lang_name = LANG_NAMES.get(target_lang)
    if lang_name is None:
        raise ValueError(f"不支援的目標語言代碼：{target_lang}（可選：{', '.join(LANG_NAMES)}）")
    register_note = _REGISTER_NOTES.get(
        target_lang, f"Natural, idiomatic {lang_name} appropriate for educated readers. "
                      "Do not sound like a dictionary gloss strung together.")
    system_prompt = SYSTEM_PROMPT.format(lang_name=lang_name, register_note=register_note)
    user_content = text if not context else f"[Context: {context}]\n\n{text}"
    return system_prompt, user_content
