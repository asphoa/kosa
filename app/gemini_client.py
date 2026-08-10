# -*- coding: utf-8 -*-
"""Gemini 翻譯薄封裝——260804 用戶實測比較後認為 Gemini 譯古典梵語文本明顯優於
Typhoon（Typhoon 譯泰語時對古典/宗教文本常譯得生硬或走樣），要求接進站內「隨便
哪裡都能翻譯」。

跟 typhoon_client.py／MITRA（views_ai_demo.py 的 _post_json(MITRA_URL,...)）不同：
Gemini 不是專用翻譯模型，是通用 LLM，靠 prompt 撐翻譯品質，故本檔案花了篇幅在
SYSTEM_PROMPT 上——這是這次「充分利用 Gemini」的核心，不是隨手一行「幫我翻譯」。

一個函式服務全部語言方向（en/th/zh），呼叫端傳 target_lang 決定輸出語言，不用
像 MITRA（只做→英）+ Typhoon（只做英→泰）那樣為每個方向另開一個模型/端點。

金鑰：翻譯（translate）260807 起改走 Vertex AI 服務帳戶（見下方 _vertex_token()），
不再用免費層 AI Studio key——站方共用免費額度太緊張，改用計費但有 spend cap 硬上限
保護的 Vertex 通道（kosa-gemini-flash 項目，服務帳戶 kosa-vertex-flash，金鑰存
KOSA_VERTEX_SA_KEY 環境變數指向的路徑，本機預設 ~/Claude/.config/kosa_vertex_sa_key.json）。
TTS（synthesize_speech）暫時還留在舊的 ~/.gemini_key 免費層路徑，沒有一併搬——
這是 260807 刻意的範圍選擇，不是漏改：只提供 Flash-Lite 翻譯，TTS 要不要也搬
到 Vertex 是後續另外的決定。260808 追加：llm_chat._generate（討論／自訂動作／
圓桌，站方自身金鑰的路徑）跟著 translate() 一起搬去 Vertex OAuth——這兩個是
唯一該用 VERTEX_GENERATE_URL 的呼叫端。gemini_byok.py（用戶自帶免費層金鑰）
永遠只能用 AISTUDIO_GENERATE_URL：學生自己的 AI Studio key 沒有任何路徑能認證
站方的 Vertex 項目。這兩個常數故意分開命名、不共用一個 BASE_URL——79e7d10 曾經
只搬 translate() 卻留著同名 BASE_URL 給另外兩個呼叫端用舊的 ?key= 認證，兩者當場
兜不起來（Vertex 端點不接受 ?key=），站方 AI 討論與 BYOK 全部 403，直到 260808
才被發現。同名共用一個「看似還在用」的常數，是這次事故的根本原因，不是巧合。

模型：260804 實測比較過（見同日 Obsidian 260804b 選型記錄），這把 key 目前只能打
*-latest 別名，具名版本（gemini-2.0-flash 系列、gemini-2.5-pro 系列）不是 404
「新用戶不可用」就是 429 quota exceeded，不是臨時限流，是這把免費 key 的固有限制。
兩個能打通的裡面，`gemini-flash-latest`（無 lite）預設會燒一大截 token 在看不見的
「思考」步驟上（同一句翻譯量測到 379 token，且在 maxOutputTokens=300 時被腰斬成半句
沒翻完）；`gemini-flash-lite-latest` 同一句只要 115 token、完整translate、品質肉眼
判斷沒有明顯下降。故選 lite 版本，以後額度告急要再省，`gemini-2.0-flash-lite`／
`gemini-1.5-flash` 這類更舊更小的版本理論上更省，但目前這把 key 打不通（429），
只能等額度規則變動或換一把 key 再測。
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

_KEY_PATH = Path(os.path.expanduser("~/.gemini_key"))  # TTS 仍用這把，見上方檔案說明
MODEL = "gemini-flash-lite-latest"

# ── Vertex AI 認證（translate() 專用，260807）───────────────────────────────
# 跟 AI Studio 的 `?key=` 認證不同，Vertex 要用服務帳戶換一個短效 OAuth token，
# 每次呼叫帶 Authorization: Bearer <token>。google-auth 的 Credentials 物件會
# 自己記住 token 有沒有過期，_vertex_token() 只在真的過期時才 refresh，不用
# 自己管快取邏輯。
VERTEX_PROJECT = os.environ.get("KOSA_VERTEX_PROJECT", "kosa-gemini-flash")
VERTEX_REGION = os.environ.get("KOSA_VERTEX_REGION", "global")
VERTEX_SA_KEY_PATH = Path(os.environ.get(
    "KOSA_VERTEX_SA_KEY", os.path.expanduser("~/Claude/.config/kosa_vertex_sa_key.json")))

# Bearer token 認證（_vertex_token()）；translate() 與 llm_chat._generate 專用。
VERTEX_GENERATE_URL = (f"https://aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT}"
                        f"/locations/{VERTEX_REGION}/publishers/google/models/{MODEL}:generateContent")

# ?key= 認證；只給 gemini_byok.py（用戶自帶免費層金鑰）用——見上方檔案說明。
AISTUDIO_GENERATE_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"

_vertex_creds = None  # 模組級快取，第一次呼叫才讀金鑰檔／建 Credentials 物件


def _vertex_token() -> str:
    global _vertex_creds
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    if _vertex_creds is None:
        if not VERTEX_SA_KEY_PATH.exists():
            raise RuntimeError(f"找不到 Vertex 服務帳戶金鑰檔：{VERTEX_SA_KEY_PATH}")
        _vertex_creds = service_account.Credentials.from_service_account_file(
            str(VERTEX_SA_KEY_PATH), scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _vertex_creds.valid:
        _vertex_creds.refresh(Request())
    return _vertex_creds.token

# 目標語言代碼 → 英文語言名稱（給 prompt 用，Gemini 對標準英文語言名的理解比
# ISO 代碼或該語言自己的原文名稱都更穩定可靠）。
#
# 這份清單刻意跟 static/reader/read.html 既有的 TR_LANGS（人工翻譯「再次翻譯」
# 功能原本就有的 19 語言下拉選單）保持代碼一致——不是另建一套語言範圍。Gemini
# 本身沒有像 Google Translate 那樣「支援語言清單」這種固定 API 可查；它是通用 LLM，
# 理論上能嘗試任何叫得出名字的語言，只是各語言在訓練資料裡的量不同、品質會有落差。
# 與其去猜「Gemini 支援幾種」，不如直接沿用這份已經按用戶學術興趣（藏文/蒙文都在內）
# 篩過的清單——夠用，且前端已有現成 UI，不用另建一套選擇器。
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
# _SYSTEM_TEMPLATE 的 register_note 預設值）。
_REGISTER_NOTES = {
    "th": "ภาษาไทยที่อ่านลื่นเป็นธรรมชาติ ไม่ใช่การแปลคำต่อคำแบบแข็งกระด้าง",
    "zh-TW": "自然流暢的繁體中文書面語，不要逐字硬譯，符合中文讀者的閱讀習慣。",
    "zh-CN": "自然流畅的简体中文书面语，不要逐字硬译，符合中文读者的阅读习惯。",
    # 英式／美式的差異主要是拼寫與少數詞彙，不是句法——講清楚要哪一套慣例即可，
    # Gemini 對這兩套規範的掌握是穩定的（不是碰運氣的噱頭功能）。
    "en-GB": "Use British English spelling and vocabulary conventions throughout "
             "(e.g. colour, realise, favour, lift, autumn) — not American English.",
    "en-US": "Use American English spelling and vocabulary conventions throughout "
             "(e.g. color, realize, favor, elevator, fall) — not British English.",
}

# 這是這次接入的重點：Gemini 譯古典梵語文本效果好，關鍵是給對背景，而不是
# 丟一句「翻譯這個」。四點缺一不可：
#   ① 明講來源是梵語古典/宗教/哲學文獻的 IAST 轉寫，不是現代文本——碰到 dharma/
#      karma/ātman/brahman 這類術語時，模型才知道要當專門術語處理，不是普通英文詞。
#   ② 可選傳入書名/上下文（哪部經、第幾章），讓模型用該文本體裁該有的語域
#      （敘事體 vs 哲學論辯體 vs 頌讚體）而不是統一用一種腔調。
#   ③ 明確要求「忠實但不生硬」——這正是用戶說 Typhoon 输的地方：怕漏義而逐字硬翻，
#      读起来不像人话。
#   ④ 嚴格輸出格式限制（只回譯文，不重複原文，不加註解，不用 markdown）——
#      這條沿用 typhoon_client.py 已驗證有效的做法，避免模型「順便」解釋自己在幹嘛。
_SYSTEM_TEMPLATE = """You are an expert translator specializing in classical Sanskrit literature — epic, philosophical, and religious texts (e.g. the Bhagavad Gītā, the Mahābhārata, Nāgārjuna's Madhyamaka verses, Vedic and Upaniṣadic literature). The source text you receive is IAST-transliterated classical Sanskrit or an intermediate English translation of such a text, not modern conversational language.

Your task: produce a {lang_name} translation that is faithful to the source's meaning AND reads as natural, fluent {lang_name} prose — never a stiff, word-for-word rendering. {register_note}

Guidelines:
- Sanskrit technical/philosophical/religious terms (dharma, karma, ātman, brahman, yoga, and similar) should be handled the way a careful modern scholarly translation would: keep the term (italicized or as-is) on first natural occurrence if there is no single adequate target-language word, but do not pepper the text with untranslated Sanskrit where a good target-language equivalent exists.
- Preserve the register of the source: narrative dialogue stays conversational, philosophical argument stays precise and formal, devotional/hymnic verse keeps its elevated tone.
- If given context about which text and chapter this is from, let that inform tone and terminology consistency, but do not mention the context itself in your output.

Output rules (strict):
- Reply with ONLY the {lang_name} translation. No commentary, no notes, no repeating the source text, no markdown formatting, no quotation marks wrapping the whole translation."""


def _key() -> str:
    if not _KEY_PATH.exists():
        raise RuntimeError(f"找不到 Gemini 金鑰檔：{_KEY_PATH}")
    return _KEY_PATH.read_text().strip()


# ── 截斷偵測（260808）────────────────────────────────────────────────────────
# 本檔案第 25-28 行那段註解自己就記著這個坑真實發生過一次：`gemini-flash-latest`
# 在 maxOutputTokens=300 時「被腰斬成半句沒翻完」。當時的處置是把上限調高，
# **沒有偵測截斷本身**——於是上限只是把同一個 bug 推遠了一點，沒有關掉它。
# 只要輸入夠長，任何上限都會再被撞到，而撞到的時候原本的程式碼會做同一件事：
# 半句話非空 → 判定成功 → 當成完整答案往下游送（存進 discussions.db、或更糟，
# 存進全站共享的 ai_cache）。
#
# 本站兩種回應形狀，兩套欄位，都要查：
#   · Gemini 原生 generateContent（本檔案 + llm_chat.py + byok.js 的 own:gemini
#     路徑）→ candidates[0].finishReason，截斷值 'MAX_TOKENS'（正常結束是 'STOP'）
#   · OpenAI／OpenRouter chat/completions（byok.js 的 or:* 路徑）
#     → choices[0].finish_reason，截斷值 'length'
# 這裡只管前者；後者在 static/reader/byok.js（金鑰只在瀏覽器，伺服器打不到）。
#
# ⚠ 注意 finishReason 缺席時**不能**當成截斷——串流未完成、舊版 API、某些
# 代理都可能不填這個欄位。這裡只在明確等於截斷值時才判定，寧可漏報也不誤報：
# 誤報會把好的回覆擋在門外，那是一種新的、同樣糟糕的靜默失敗。
GEMINI_TRUNCATED_REASONS = {"MAX_TOKENS"}


def gemini_finish_reason(payload: dict) -> str:
    """從 Gemini 原生回應取 candidates[0].finishReason；取不到回 ''（未知，非截斷）。"""
    try:
        return (payload.get("candidates") or [{}])[0].get("finishReason") or ""
    except (AttributeError, IndexError, TypeError):
        return ""


def gemini_is_truncated(payload: dict) -> bool:
    """這份 Gemini 回應是不是被 maxOutputTokens 腰斬了。"""
    return gemini_finish_reason(payload).upper() in GEMINI_TRUNCATED_REASONS


class TruncatedReply(RuntimeError):
    """回覆撞到輸出長度上限被截斷。

    刻意是 RuntimeError 的子類：既有呼叫端全部寫的是 `except RuntimeError`
    （views_discuss / views_actions / views_roundtable）或 `except Exception`
    （views_ai_demo），不改它們也會被接住轉成 502，不會有哪條路徑漏接後變成
    500 白畫面。要分開處理的呼叫端才需要認這個型別。"""

    def __init__(self, partial_text: str = "", detail: str = ""):
        self.partial_text = partial_text
        super().__init__(detail or "TRUNCATED: 回覆撞到輸出長度上限被截斷")


def build_translate_prompt(text: str, target_lang: str, context: str = ""):
    """把「翻譯古典梵語文本」這套 260804 驗證有效的 prompt 設計抽成 transport 無關的
    純函式——回傳 (system_prompt, user_content)，不碰任何 HTTP。原本只有 translate()
    自己用（打 Gemini 原生 API），260804 晚間新增：openai_compat.py 的 OpenRouter
    直連路徑（用戶自帶金鑰）也要用同一套 prompt，兩條路徑吃同一份，不能各寫一份
    走鐘（措辭、語域規則有一天改了，两邊會不會一起改完全看記不記得，這是抽出來的
    唯一理由）。"""
    lang_name = LANG_NAMES.get(target_lang)
    if lang_name is None:
        raise ValueError(f"不支援的目標語言代碼：{target_lang}（可選：{', '.join(LANG_NAMES)}）")
    register_note = _REGISTER_NOTES.get(
        target_lang, f"Natural, idiomatic {lang_name} appropriate for educated readers. "
                      "Do not sound like a dictionary gloss strung together.")
    system_prompt = _SYSTEM_TEMPLATE.format(lang_name=lang_name, register_note=register_note)
    user_content = text if not context else f"[Context: {context}]\n\n{text}"
    return system_prompt, user_content


def translate(text: str, target_lang: str, context: str = "", timeout: int = 60) -> str:
    """text → target_lang（見 LANG_NAMES 的代碼，跟 read.html 的 TR_LANGS 一致）。
    context 是可選的書名/章節提示（例如 "Bhagavad Gītā, chapter 2"），僅用來調
    語域，不會出現在輸出裡。失敗時拋出例外，由呼叫端統一轉成 502 回應
    （沿用 typhoon_client.py 的做法）。"""
    system_prompt, user_content = build_translate_prompt(text, target_lang, context)

    body = json.dumps({
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_content}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 2000},
    }).encode("utf-8")
    req = urllib.request.Request(
        VERTEX_GENERATE_URL, data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {_vertex_token()}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from e
    try:
        text_out = out["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError) as e:
        # 常見成因：safety block（候選被過濾掉）——古典宗教文本偶爾會踩到，
        # finishReason 通常會是 'SAFETY' 或 'RECITATION'，把它帶進錯誤訊息方便排查。
        reason = (out.get("candidates") or [{}])[0].get("finishReason", "unknown")
        raise RuntimeError(f"Gemini 未返回可用譯文（finishReason={reason}）") from e

    # 260808：截斷＝失敗，這條路徑**拒收**，不是標記後放行。
    #
    # 為什麼翻譯跟討論處置不同（討論是標記後保留，見 llm_chat._generate）：
    # 這個回傳值會被 views_ai_demo.api_translate_gemini 寫進 **ai_cache——全站
    # 共享、按 (book, sent_i, engine) 建鍵的快取**。一份半句話的譯文一旦進去，
    # 之後每一個讀到這一頌的學生都會拿到它，而他們沒有一個人看得到「這是截斷的」
    # 這件事：警告只在觸發截斷的那一次請求現場，快取命中的人只拿到 translation
    # 字串。共享的東西不准是降級品——這是 CLAUDE.md「降級輸出只能放在不同的容器」
    # 那條在本站的具體落點。拋例外的副作用也剛好是對的：put_translation 不會被
    # 呼叫（不入快取）、_quota_bump 不會被呼叫（用戶不為失敗的呼叫扣額度）。
    if gemini_is_truncated(out):
        raise TruncatedReply(
            partial_text=text_out,
            detail=f"譯文撞到輸出長度上限被截斷（finishReason=MAX_TOKENS，"
                   f"maxOutputTokens=2000，已產出 {len(text_out)} 字符）；"
                   f"未寫入共享快取，請縮短原文後重試",
        )
    return text_out


# 260805 補：進階雲端朗讀——瀏覽器原生 speechSynthesis（討論面板 L0 方案）唸起來
# 生硬,用戶明確要求換成雲端 TTS。用同一把 Gemini 金鑰(零計費、免另申請),不是新
# 服務。260805 當天查證：官方端點/欄位名經 WebSearch 交叉核對過(第一次 WebFetch
# 給的端點是編的,已發現並丟棄,見同日 Obsidian 記錄)——generateContent 本體端點
# 不變,只是 generationConfig 換成 responseModalities:['AUDIO']。
TTS_MODEL = "gemini-2.5-flash-preview-tts"
TTS_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{TTS_MODEL}:generateContent"
TTS_VOICE = "Kore"  # 30 選項之一；Kore 是官方文件範例的預設音色


def _pcm_to_wav(pcm_bytes: bytes, sample_rate=24000, channels=1, sample_width=2) -> bytes:
    """Gemini TTS 回傳的是裸 PCM（24kHz/16bit/單聲道），瀏覽器 <audio> 標籤不能
    直接播放裸 PCM，要包一層 WAV 檔頭。標準庫 wave 模組就地組裝，不需要額外依賴。"""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(sample_width)
        w.setframerate(sample_rate)
        w.writeframes(pcm_bytes)
    return buf.getvalue()


def synthesize_speech(text: str, timeout: int = 60) -> bytes:
    """text → WAV bytes（已包好檔頭，前端可直接當 <audio src> 用）。失敗時拋出
    例外，呼叫端決定要不要回退瀏覽器 speechSynthesis（討論面板的既有 L0 路徑，
    不因為這個新功能失敗就整個朗讀不可用）。"""
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": TTS_VOICE}}},
        },
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{TTS_URL}?key={_key()}", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from e
    try:
        b64 = out["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    except (KeyError, IndexError) as e:
        reason = (out.get("candidates") or [{}])[0].get("finishReason", "unknown")
        raise RuntimeError(f"Gemini 未返回可用音頻（finishReason={reason}）") from e
    # 260808：音頻是三條路徑裡最沒辦法「標記」的一種——文字可以在結尾附一行警告，
    # 一段唸到一半斷掉的梵語音檔聽起來就只是唸完了。而 views_ai_demo.api_vagdhenu／
    # 朗讀路徑會把它 ai_cache.put_audio 落盤成共享靜態檔。所以這裡同 translate()：
    # 拒收，讓呼叫端退回瀏覽器原生 speechSynthesis（既有 L0 路徑，見 docstring）
    # ——退回是「換一個容器」，不是把殘檔冒充成正常音頻。
    if gemini_is_truncated(out):
        raise TruncatedReply(detail="TTS 音頻撞到輸出長度上限被截斷"
                                    "（finishReason=MAX_TOKENS）；未落盤快取")
    import base64
    return _pcm_to_wav(base64.b64decode(b64))
