# -*- coding: utf-8 -*-
"""AI 工具展示頁（/ai-demo）——五個部署在 Modal 上的獨立 API 後端的薄轉發 UI。

260803 為隔天現場演示趕工：dots.ocr(掃描OCR) / ByT5(梵語語法分析) / MITRA(梵→英翻譯) /
Matcha-TTS(音素輸入誦讀) / Vāgdhenu(梵語原文誦讀，音質更佳，推薦優先展示)。

⚠ 260803 補：原本刻意不加 @login_required（現場演示不要求聽衆登入），上線後被
指出「未提出過要完全公開」——這批 Modal 端點按 GPU 用量計費，永久掛在導航裡對
匿名訪客開放會有被打爆的風險。現在全部加回 @login_required，登入用戶都能看，
不進 access.py 的分級板塊目錄（不用像受限內容那樣連存在都要隱藏,只是要先登入）。

後端做的事：把「冷啟動要等」這件事吃掉，前端只管轉圈等。
  - dots.ocr 是 @modal.app.server 型態：沒有熱容器時直接回 503，要自己輪詢重試。
  - 其餘三個是 @modal.asgi_app()：Modal 自己排隊等擴容，這裏只需要把 timeout 開夠寬。
"""
import base64
import json
import time
import urllib.error
import urllib.request

from flask import Blueprint, render_template, request, jsonify, g

from .auth import login_required
from .iast2ipa import iast2ipa
from . import ai_cache
from . import typhoon_client
from . import gemini_client
from . import openai_compat
from . import gemini_byok
from . import model_catalog
from . import discussions

bp = Blueprint("ai_demo", __name__)

# ---------------------------------------------------------------------------
# 每日配額（260807 補）
#
# 在此之前這批端點只有 @login_required,沒有任何用量上限——任何一個學生寫個迴圈
# 就能把後端資源刷乾。兩種後果不一樣,但都是真的:
#   · Modal 上的四個 GPU 後端(dots.ocr / ByT5 / MITRA / Matcha / Vāgdhenu)按 GPU
#     秒數實際計費,刷的是站方的錢。
#   · api_translate_gemini 與 api_tts_cloud 走 gemini_client,而 llm_chat._key()
#     就是 `return gemini_client._key()`——**跟 /ai-demo/api/discuss 共用同一把**
#     個人免費層金鑰(~/.gemini_key)。刷爆這兩個端點會連帶讓全站的 AI 討論功能
#     一起 429。這是加配額最急的理由。
#   (api_translate_th 走 typhoon_client,金鑰 ~/.typhoon_key,是獨立的一把。)
#
# 沿用 discussions.py 既有的 daily_usage 那一套(DEFAULT_DAILY_QUOTA=30),不另開
# 一個配額系統:對使用者來說「今天還剩幾次 AI」本來就該是一個數字,而不是討論一個
# 額度、朗讀另一個額度。
#
# 權重口徑——既有的參照是 views_discuss/views_actions/views_roundtable 的
# 「範圍類型」表(頌=1、章=2,見 260806a §4.1),那是按「模型一次要吃多少上下文」
# 計的。這裡的端點沒有範圍概念,改用一條對這批端點真正成立的判準:
#
#   **結果會不會落進 ai_cache 給後來的人共用。**
#
# 會落快取的(api_translate / api_translate_th / api_translate_gemini /
# api_vagdhenu,帶 book+i 時),第一個讀者付的那一次是替所有後來的讀者付的——同一頌
# 第二個人來讀是零成本(而且下面的實作在快取命中時完全不扣額)。這種攤提掉的成本
# 算 1。
#
# 不會落快取的(api_ocr / api_matcha / api_tts_cloud,以及 api_analyze),每一次呼叫
# 都是一次獨立的、不會被重用的後端計算,算 2。api_analyze 是例外中的例外:雖然不
# 快取,但 ByT5 是個小模型、吃的是 2000 字以內的純文字,成本量級跟一次翻譯相當,
# 給 1。
#
# 這跟派工說明裡「OCR 算文字操作給 1、GPU 類給 2」的建議有兩處刻意不同,理由如下:
#   · api_ocr 給 2 而非 1:dots.ocr 是跑在 GPU 上的視覺模型,吃的是最大 8MB 的整頁
#     圖,而且 _post_json_with_retry 為了戳醒冷啟動最長會佔用 280 秒——它是這批
#     端點裡單次最貴的一個,不是「文字操作」。
#   · api_vagdhenu 給 1 而非 2:它雖然是 GPU 語音合成,但**結果會存成 wav 落盤**
#     (ai_cache.put_audio),而且 read.html 的「整章朗讀」批次會逐句呼叫它。給 2
#     的話一章 15 頌就直接把 30 的額度歸零,把一個正常的閱讀動作變成配額事故;
#     給 1 至少讓一章走得完,且第二個讀者完全不再消耗。
# 兩處都不是「怎樣都行」的取捨,若日後 Modal 帳單顯示 Vāgdhenu 才是大頭,改的是
# 這張表,不是散在八個函式裡的數字。
# ---------------------------------------------------------------------------
_W_CACHED = 1     # 結果進 ai_cache,成本由後續讀者攤提
_W_UNCACHED = 2   # 每次呼叫都是一次性的後端計算


def _quota_block():
    """配額檢查。放行回 None;用盡則回傳一個可以直接 `return` 的 (response, 429)。

    連線用完就關(仿本檔其餘寫法與 views_actions.py 的 dconn 收尾)。這裡刻意每次
    自己開關一個短連線、而不是把連線一路傳到 _quota_bump,是因為這批端點的每個
    函式都有五六條 return 路徑(參數錯、快取命中、後端 502...),把一個要手動關的
    連線穿過去,漏關只是遲早的事。SQLite 開關連線很便宜,拿它換「不可能漏關」。
    """
    conn = discussions.get_conn()
    try:
        if discussions.remaining_today(conn, g.user["id"]) <= 0:
            return jsonify({
                "error": "QUOTA_EXCEEDED",
                "message": "今日 AI 額度已用盡，明日重置。",
            }), 429
    finally:
        conn.close()
    return None


def _quota_bump(by=1) -> int:
    """計入用量,回傳扣完後的剩餘額度。只在後端**真的被呼叫成功**之後才叫——
    快取命中、參數錯、後端 502 都不扣(使用者沒拿到東西就不該付錢)。"""
    conn = discussions.get_conn()
    try:
        discussions.bump_usage(conn, g.user["id"], by=by)
        return discussions.remaining_today(conn, g.user["id"])
    finally:
        conn.close()


@bp.before_request
def _raise_body_limit_for_ocr():
    # 全站 MAX_CONTENT_LENGTH=1MB（app/__init__.py），但掃描書頁截圖常超過 1MB；
    # 只在 OCR 這一條路由放寬到 8MB，其餘路由維持原上限不動。必須在 before_request
    # 設（Flask 3.1 支援逐請求覆寫），body 一旦開始解析就來不及了。
    if request.endpoint == "ai_demo.api_ocr":
        request.max_content_length = 8 * 1024 * 1024

DOTS_OCR_URL = "https://asphoa--dots-ocr-server-server.us-east.modal.direct/v1/chat/completions"
BYT5_URL = "https://asphoa--byt5-sanskrit-server-byt5server-web.modal.run/analyze"
MITRA_URL = "https://asphoa--mitra-translate-server-mitraserver-web.modal.run/translate"
MATCHA_URL = "https://asphoa--matcha-sanskrit-server-matchaserver-web.modal.run/synthesize"
VAGDHENU_URL = "https://asphoa--vagdhenu-tts-server-vagdhenuserver-web.modal.run/synthesize"

DEFAULT_OCR_PROMPT = "Extract all text from this image exactly as printed. Output plain text only, no commentary."


def _post_json(url, body, timeout=200):
    """一般型後端（asgi_app）：Modal 自己排隊等擴容，只需要把 timeout 開夠寬。"""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json_with_retry(url, body, timeout=60, cold_start_wait=280):
    """dots.ocr 專用：@modal.app.server 型態沒熱容器時直接回 503，要自己輪詢重試觸發冷啟動。"""
    data = json.dumps(body).encode("utf-8")
    deadline = time.monotonic() + cold_start_wait
    last_exc = None
    while time.monotonic() < deadline:
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 503:
                time.sleep(5)
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last_exc = e
            time.sleep(5)
    raise RuntimeError(f"服務在 {cold_start_wait}s 內沒有就緒") from last_exc


@bp.route("/ai-demo")
@login_required
def page():
    return render_template("ai_demo.html")


@bp.route("/ai-demo/api/ocr", methods=["POST"])
@login_required
def api_ocr():
    f = request.files.get("image")
    if not f or not f.filename:
        return jsonify({"error": "沒有收到圖片"}), 400
    img_bytes = f.read()
    if len(img_bytes) > 8 * 1024 * 1024:
        return jsonify({"error": "圖片超過 8MB 上限"}), 400
    blocked = _quota_block()
    if blocked:
        return blocked
    b64 = base64.b64encode(img_bytes).decode("ascii")
    mime = f.mimetype or "image/png"
    prompt = (request.form.get("prompt") or DEFAULT_OCR_PROMPT).strip()[:2000]
    body = {
        "model": "model",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ],
        }],
        "temperature": 0,
        "max_tokens": 4000,
    }
    try:
        out = _post_json_with_retry(DOTS_OCR_URL, body)
        text = out["choices"][0]["message"]["content"]
    except Exception as e:
        return jsonify({"error": f"dots.ocr 呼叫失敗：{e.__class__.__name__}: {e}"}), 502
    return jsonify({"text": text, "remaining_today": _quota_bump(_W_UNCACHED)})


@bp.route("/ai-demo/api/analyze", methods=["POST"])
@login_required
def api_analyze():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請輸入梵語句子（IAST）"}), 400
    blocked = _quota_block()
    if blocked:
        return blocked
    try:
        out = _post_json(BYT5_URL, {
            "texts": [text],
            "mode": "segmentation-lemma-morphosyntax",
        })
        result = out["results"][0]
    except Exception as e:
        return jsonify({"error": f"ByT5 呼叫失敗：{e.__class__.__name__}: {e}"}), 502
    return jsonify({"result": result, "remaining_today": _quota_bump(_W_CACHED)})


@bp.route("/ai-demo/api/translate", methods=["POST"])
@login_required
def api_translate():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請輸入梵語句子（IAST）"}), 400
    # book/i 由 reader (read.html) 帶：TID（書 id）+ 該句在 DATA 陣列裡的索引，
    # 兩者合起來是穩定鍵；沒帶（例如舊頁面快取、或 /ai-demo 展示頁本身的自由輸入框）
    # 就不快取，走原本每次都打 Modal 的路徑。force=true（regenerate 按鈕）略過查快取，
    # 但生成完仍會覆蓋寫回快取，讓下一個讀者也拿到新結果。
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        sent_i = None
    force = bool(data.get("force"))
    cacheable = bool(book and sent_i is not None)

    # 快取命中不計配額,也不做配額檢查:沒有打任何後端,成本為零,額度用盡的人
    # 仍該讀得到別人已經生成過的譯文(整章批次因此不會在快取暖起來後還一直扣額)。
    if cacheable and not force:
        cached = ai_cache.get_translation(book, sent_i, text)
        if cached is not None:
            return jsonify({"translation": cached, "cached": True})

    blocked = _quota_block()
    if blocked:
        return blocked

    try:
        out = _post_json(MITRA_URL, {"text": text, "target_language": "English"})
        translation = out["translation"]
    except Exception as e:
        return jsonify({"error": f"MITRA 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation)
    return jsonify({"translation": translation, "cached": False,
                    "remaining_today": _quota_bump(_W_CACHED)})


@bp.route("/ai-demo/api/translate_th", methods=["POST"])
@login_required
def api_translate_th():
    """英→泰第二段翻譯（Typhoon）。260804 為 Reading Library 泰語功能新增。
    text 可以是書本身既有的英譯（v.tr），也可以是 MITRA 剛翻出來的英文——
    呼叫端自己決定丟哪段英文進來，這裡不管來源，只管英→泰。
    快取鍵沿用 (book, i)，但用獨立的 engine='typhoon_th'，跟 MITRA 的
    engine='mitra_en' 互不覆蓋（見 ai_cache.py）；text_hash 是對「傳進來的這段
    英文」算的，所以書本身英譯跟 MITRA 英譯即使用同一個 (book,i) 也不會混用
    到彼此的快取——上游英文換了，hash 對不上，自動當未命中重新生成。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請提供要翻譯的英文文字"}), 400
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        sent_i = None
    force = bool(data.get("force"))
    cacheable = bool(book and sent_i is not None)

    if cacheable and not force:
        cached = ai_cache.get_translation(book, sent_i, text, engine="typhoon_th")
        if cached is not None:
            return jsonify({"translation": cached, "cached": True})

    blocked = _quota_block()
    if blocked:
        return blocked

    try:
        translation = typhoon_client.translate_to_thai(text)
    except Exception as e:
        return jsonify({"error": f"Typhoon 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation, engine="typhoon_th")
    return jsonify({"translation": translation, "cached": False,
                    "remaining_today": _quota_bump(_W_CACHED)})


@bp.route("/ai-demo/api/translate_gemini", methods=["POST"])
@login_required
def api_translate_gemini():
    """Gemini 翻譯——260804 用戶實測比較後要求接入，取代/補充 Typhoon 在古典文本上
    偏生硬的問題。一個端點服務全部語言方向（en/th/zh），target_lang 決定輸出語言。

    text 可以是梵語原文（IAST），也可以是 MITRA/書本身已有的英譯再轉譯——跟
    api_translate_th 一樣不管來源，只管「翻成 target_lang」。context 可選，
    傳書名/章節資訊給 gemini_client 調語域用（見該檔案 SYSTEM_PROMPT 的說明）。

    快取鍵沿用 (book, i)，engine=f"gemini_{target_lang}"，跟 mitra_en/typhoon_th
    互不覆蓋（見 ai_cache.py 的 (book_id, sent_i, engine) 主鍵設計）。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請提供要翻譯的文字"}), 400
    # 語言代碼跟 read.html 的 TR_LANGS 一致（大小寫敏感，如 zh-CN/zh-TW），
    # 不能像 target_lang.lower() 那樣統一轉小寫，否則 zh-CN/zh-TW 會撞在一起。
    target_lang = (data.get("target_lang") or "en").strip()
    if target_lang not in gemini_client.LANG_NAMES:
        return jsonify({"error": f"不支援的目標語言：{target_lang}"}), 400
    context = (data.get("context") or "").strip()[:200]
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        sent_i = None
    force = bool(data.get("force"))
    engine = f"gemini_{target_lang}"
    cacheable = bool(book and sent_i is not None)

    if cacheable and not force:
        cached = ai_cache.get_translation(book, sent_i, text, engine=engine)
        if cached is not None:
            return jsonify({"translation": cached, "cached": True})

    # ⚠ 這一條打的是站方那把 ~/.gemini_key,跟 /ai-demo/api/discuss 是同一把
    # (llm_chat._key() 直接 return gemini_client._key())——沒有這道檢查,刷這個
    # 端點就能把全站 AI 討論一起打掛。
    blocked = _quota_block()
    if blocked:
        return blocked

    try:
        translation = gemini_client.translate(text, target_lang, context=context)
    except Exception as e:
        return jsonify({"error": f"Gemini 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation, engine=engine)
    return jsonify({"translation": translation, "cached": False,
                    "remaining_today": _quota_bump(_W_CACHED)})


@bp.route("/ai-demo/api/prepare_or_translate", methods=["POST"])
@login_required
def api_prepare_or_translate():
    """「用戶自帶 OpenRouter 金鑰」翻譯路徑的第一步——只組裝請求，不呼叫任何 AI。
    260804 晚間安全裁決（見 Obsidian 40_網站與平台/260804c §5）：金鑰只存瀏覽器
    （OAuth PKCE 換回來的），伺服器完全不經手金鑰明文，所以這裡**不可能**代打
    OpenRouter API——回傳的是給前端 fetch() 直接用的 {url, model, body}，
    Authorization header 由前端自己用 localStorage 裡的金鑰加上去。

    不走 ai_cache（那是站方共享翻譯的快取，用戶自己的金鑰、自己的模型選擇，
    每次都是這個用戶自己付錢，快取與否是前端的事，不是伺服器該管的）。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請提供要翻譯的文字"}), 400
    target_lang = (data.get("target_lang") or "en").strip()
    if target_lang not in gemini_client.LANG_NAMES:
        return jsonify({"error": f"不支援的目標語言：{target_lang}"}), 400
    context = (data.get("context") or "").strip()[:200]
    model_id = (data.get("model") or "").strip()[:200] or None
    try:
        spec = openai_compat.prepare_translate_request(
            text, target_lang, context=context, model_id=model_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(spec)


@bp.route("/ai-demo/api/prepare_own_translate", methods=["POST"])
@login_required
def api_prepare_own_translate():
    """260805c：「用戶自帶 Gemini 免費層金鑰」翻譯路徑的第一步——跟上面的
    OpenRouter 版是同一個安全模型（伺服器不碰金鑰），差別只是回傳 Gemini
    generateContent 形狀而非 OpenAI chat/completions 形狀。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請提供要翻譯的文字"}), 400
    target_lang = (data.get("target_lang") or "en").strip()
    if target_lang not in gemini_client.LANG_NAMES:
        return jsonify({"error": f"不支援的目標語言：{target_lang}"}), 400
    context = (data.get("context") or "").strip()[:200]
    spec = gemini_byok.prepare_own_translate_request(text, target_lang, context=context)
    return jsonify(spec)


@bp.route("/ai-demo/api/models", methods=["GET"])
@login_required
def api_models():
    """給 /preferences 三層模型選擇器用的模型目錄——瘦身版（不含 raw JSON 那些
    benchmark/description 大欄位，前端本地過濾用不到）。260804f §2 線框設計。"""
    models = model_catalog.list_models()
    slim = [
        {
            "id": m["id"], "name": m["name"], "context_length": m["context_length"],
            "prompt_price": m["prompt_price"], "completion_price": m["completion_price"],
            "is_free": bool(m["is_free"]),
        }
        for m in models
    ]
    return jsonify({"models": slim, "sync": model_catalog.sync_status()})


@bp.route("/ai-demo/api/iast2ipa", methods=["POST"])
@login_required
def api_iast2ipa():
    """Matcha 面板的便利按鈕：IAST → IPA（本機確定性表，不是 Modal 呼叫）。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:500]
    if not text:
        return jsonify({"error": "請輸入 IAST 文字"}), 400
    try:
        return jsonify({"ipa": iast2ipa(text)})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@bp.route("/ai-demo/api/tts_cloud", methods=["POST"])
@login_required
def api_tts_cloud():
    """260805 補：AI 討論面板的進階朗讀——瀏覽器 speechSynthesis 唸起來生硬，
    用戶要求換雲端 TTS。用站方自己的 Gemini 免費金鑰（零計費，不是新服務、
    不用另申請）。不快取：每則 AI 回覆文字都不同，沒有重用意義（跟 Vāgdhenu/
    MITRA 那種「同一頌重複播放」的快取場景不同）。"""
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請提供要朗讀的文字"}), 400
    # 同 api_translate_gemini:共用站方那把 Gemini 金鑰。而且這條路徑刻意不快取
    # (見上方 docstring),每次都是一次真實呼叫,故算 _W_UNCACHED。
    blocked = _quota_block()
    if blocked:
        return blocked
    try:
        wav_bytes = gemini_client.synthesize_speech(text)
        b64 = base64.b64encode(wav_bytes).decode("ascii")
    except Exception as e:
        return jsonify({"error": f"雲端朗讀失敗：{e.__class__.__name__}: {e}"}), 502
    return jsonify({"audio_wav_base64": b64,
                    "remaining_today": _quota_bump(_W_UNCACHED)})


@bp.route("/ai-demo/api/matcha", methods=["POST"])
@login_required
def api_matcha():
    data = request.get_json(silent=True) or {}
    ipa = (data.get("ipa") or "").strip()[:500]
    if not ipa:
        return jsonify({"error": "請輸入 IPA 音素字串"}), 400
    blocked = _quota_block()
    if blocked:
        return blocked
    try:
        out = _post_json(MATCHA_URL, {"ipa": ipa, "length_scale": 1.3}, timeout=200)
        resp = {
            "audio_wav_base64": out["audio_wav_base64"],
            "sample_rate": out.get("sample_rate"),
            "duration_s": out.get("duration_s"),
        }
    except Exception as e:
        return jsonify({"error": f"Matcha-TTS 呼叫失敗：{e.__class__.__name__}: {e}"}), 502
    resp["remaining_today"] = _quota_bump(_W_UNCACHED)
    return jsonify(resp)


@bp.route("/ai-demo/api/vagdhenu", methods=["POST"])
@login_required
def api_vagdhenu():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:1000]
    if not text:
        return jsonify({"error": "請輸入完整的一頌梵語原文（IAST 或天城體）"}), 400
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        sent_i = None
    force = bool(data.get("force"))
    cacheable = bool(book and sent_i is not None)

    if cacheable and not force:
        cached = ai_cache.get_audio(book, sent_i, text)
        if cached:
            return jsonify({
                "audio_url": "/static/reader/" + cached["audio_path"],
                "sample_rate": cached["sample_rate"],
                "duration_sec": cached["duration_sec"],
                "meter_used": cached["meter_used"],
                "cached": True,
            })

    # 快取命中(上面那條 return)一樣不檢查、不計額——read.html 的「整章朗讀」
    # 批次是逐句呼叫這裡的,第二次聽同一章必須是零消耗,否則配額會被重聽吃光。
    blocked = _quota_block()
    if blocked:
        return blocked

    try:
        out = _post_json(VAGDHENU_URL, {
            "text": text, "meter": None, "seed": 60, "speed": None,
        }, timeout=200)
    except Exception as e:
        return jsonify({"error": f"Vāgdhenu 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    b64 = out.get("audio_wav_base64")
    sample_rate = out.get("sample_rate")
    duration_sec = out.get("duration_sec")
    meter_used = out.get("meter_used")
    resp = {
        "sample_rate": sample_rate,
        "duration_sec": duration_sec,
        "meter_used": meter_used,
        "cached": False,
        "remaining_today": _quota_bump(_W_CACHED),
    }
    if cacheable and b64:
        # 首次生成：解碼成真正的 WAV 落盤（不再永久用 base64-in-JSON 供應），
        # 回一個一般靜態檔 URL；瀏覽器可原生快取，之後同一句也不必再繞 Flask/JSON。
        try:
            wav_bytes = base64.b64decode(b64)
            rel = ai_cache.put_audio(book, sent_i, text, wav_bytes,
                                      sample_rate, duration_sec, meter_used)
            resp["audio_url"] = "/static/reader/" + rel
        except Exception:
            resp["audio_wav_base64"] = b64  # 落盤失敗則退回舊行為，至少仍可播放
    else:
        resp["audio_wav_base64"] = b64
    return jsonify(resp)
