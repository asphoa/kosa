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

from flask import Blueprint, render_template, request, jsonify

from .auth import login_required
from .iast2ipa import iast2ipa
from . import ai_cache
from . import typhoon_client
from . import gemini_client
from . import openai_compat
from . import gemini_byok
from . import model_catalog

bp = Blueprint("ai_demo", __name__)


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
        return jsonify({"text": text})
    except Exception as e:
        return jsonify({"error": f"dots.ocr 呼叫失敗：{e.__class__.__name__}: {e}"}), 502


@bp.route("/ai-demo/api/analyze", methods=["POST"])
@login_required
def api_analyze():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:2000]
    if not text:
        return jsonify({"error": "請輸入梵語句子（IAST）"}), 400
    try:
        out = _post_json(BYT5_URL, {
            "texts": [text],
            "mode": "segmentation-lemma-morphosyntax",
        })
        return jsonify({"result": out["results"][0]})
    except Exception as e:
        return jsonify({"error": f"ByT5 呼叫失敗：{e.__class__.__name__}: {e}"}), 502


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

    if cacheable and not force:
        cached = ai_cache.get_translation(book, sent_i, text)
        if cached is not None:
            return jsonify({"translation": cached, "cached": True})

    try:
        out = _post_json(MITRA_URL, {"text": text, "target_language": "English"})
        translation = out["translation"]
    except Exception as e:
        return jsonify({"error": f"MITRA 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation)
    return jsonify({"translation": translation, "cached": False})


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

    try:
        translation = typhoon_client.translate_to_thai(text)
    except Exception as e:
        return jsonify({"error": f"Typhoon 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation, engine="typhoon_th")
    return jsonify({"translation": translation, "cached": False})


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

    try:
        translation = gemini_client.translate(text, target_lang, context=context)
    except Exception as e:
        return jsonify({"error": f"Gemini 呼叫失敗：{e.__class__.__name__}: {e}"}), 502

    if cacheable:
        ai_cache.put_translation(book, sent_i, text, translation, engine=engine)
    return jsonify({"translation": translation, "cached": False})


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
    try:
        wav_bytes = gemini_client.synthesize_speech(text)
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        return jsonify({"audio_wav_base64": b64})
    except Exception as e:
        return jsonify({"error": f"雲端朗讀失敗：{e.__class__.__name__}: {e}"}), 502


@bp.route("/ai-demo/api/matcha", methods=["POST"])
@login_required
def api_matcha():
    data = request.get_json(silent=True) or {}
    ipa = (data.get("ipa") or "").strip()[:500]
    if not ipa:
        return jsonify({"error": "請輸入 IPA 音素字串"}), 400
    try:
        out = _post_json(MATCHA_URL, {"ipa": ipa, "length_scale": 1.3}, timeout=200)
        return jsonify({
            "audio_wav_base64": out["audio_wav_base64"],
            "sample_rate": out.get("sample_rate"),
            "duration_s": out.get("duration_s"),
        })
    except Exception as e:
        return jsonify({"error": f"Matcha-TTS 呼叫失敗：{e.__class__.__name__}: {e}"}), 502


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
