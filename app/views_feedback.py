# -*- coding: utf-8 -*-
"""私密反饋提交端點（260804d S1）——全站浮動膠囊打這裡。跟 /contact 的公開板
是兩回事：這裡是私訊站方，只有本人與 admin 看得到；收件匣（/admin/inbox）
把這裡跟既有的 contact_messages 匯流成一個列表，見 views_admin.py。"""
import json

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db
from .ratelimit import client_ip, rate_ok

bp = Blueprint("feedback", __name__)

_WINDOW = 600
_MAX = 20
_BODY_MAX = 2000
_ATTACHMENT_MAX = 64 * 1024
_SCREENSHOT_MAX = 1800 * 1024  # base64 後上限,約對應原圖 1.3MB 左右

# 截圖只收這三種確定不可執行腳本的點陣格式。⚠ 關鍵是把 svg+xml 排除在外：SVG 是
# XML 文件、可以內嵌 <script>,而 templates/admin_inbox.html 把這個欄位同時渲染成
# <a href> 與 <img src>——<img> 裡的 SVG 腳本不會執行,但管理員點開那個 <a href>
# 就是在後台同源環境直接開一份使用者可控的 SVG 文件。用白名單而不是「排除 svg」
# 黑名單,是因為 data:image/* 之下還有 svg+xml 以外的可疑型別(如 image/svg,
# 各家瀏覽器對別名的寬容度不一),白名單才不用追着新型別跑。
_SCREENSHOT_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/webp;base64,",
)


def _safe_page_path(raw: str) -> str:
    r"""反饋帶的來源頁路徑——只接受站內相對路徑,其餘一律丟棄(回空字串)。

    ⚠ 這是 260807 修掉的一個真實可利用漏洞:原本只做長度截斷就存進 DB,而
    templates/admin_inbox.html 渲染成 `<a href="{{ r['page_path'] }}">`。任何登入
    使用者(含學生)送一條 `javascript:...` 的 page_path,管理員在後台點開這條連結
    就會在**管理後台的同源環境**執行送出者寫的腳本——可以讀走畫面上的 CSRF token、
    代打 toggle-admin 之類的管理端點。Jinja 的自動轉義擋不住這種:它防的是把值當
    HTML 標記注入,而這裡的值是規規矩矩地待在屬性裡,問題出在**協議**本身。

    三條檢查各有各要擋的東西,少一條都不夠:
      ① 必須以 `/` 開頭 —— 這一條就排除了所有帶 scheme 的 URI(javascript:、
         data:、vbscript:),因為 scheme 不可能出現在 `/` 後面還被當成 scheme。
      ② 不含 `:` —— 冗餘的第二道(有 ① 就已經夠),留着是因為成本為零,而且讓
         意圖對讀碼的人一目了然。
      ③ 不以 `//`(或 `/\`)開頭 —— ① ② 都放行的一個漏網之魚:`//evil.com` 是
         合法的**協議相對 URL**,不含冒號、以 `/` 開頭,但瀏覽器會把它當成
         `https://evil.com` 導出站外。這不是腳本執行,但是後台裡一條看起來像站內
         連結、實則把管理員送到外站的釣魚跳板,一併擋掉。

    丟棄而不是整個請求回 400:反饋內容本身仍然該收下——使用者可能是舊版前端、
    或某個沒帶 pathname 的呼叫路徑,不該因為一個附帶欄位就吃掉他寫的正文。
    """
    p = (raw or "").strip()[:500]
    if not p.startswith("/"):
        return ""
    if ":" in p:
        return ""
    if p.startswith("//") or p.startswith("/\\"):
        return ""
    return p


@bp.before_request
def _raise_body_limit_for_screenshot():
    # 全站 MAX_CONTENT_LENGTH=1MB(app/__init__.py),但反饋帶的近似截圖(base64
    # JPEG)常超過——只在這條路由放寬,同 views_ai_demo.py 的 OCR 端點先例。
    if request.endpoint == "feedback.api_feedback":
        request.max_content_length = 3 * 1024 * 1024


@bp.route("/api/feedback", methods=["POST"])
@login_required
def api_feedback():
    data = request.get_json(silent=True) or {}
    honeypot = (data.get("hp_note") or "").strip()
    # 命名空間前綴不能省——限流器現在是全站共用的一張表,見 ratelimit.py 頂部說明。
    if honeypot or not rate_ok(f"feedback:{client_ip()}", _MAX, _WINDOW):
        return jsonify({"error": "請稍後再試"}), 429
    body = (data.get("body") or "").strip()[:_BODY_MAX]
    if not body:
        return jsonify({"error": "請輸入內容"}), 400
    page_path = _safe_page_path(data.get("page_path"))
    page_title = (data.get("page_title") or "").strip()[:300]
    context_kind = (data.get("context_kind") or "general").strip()
    if context_kind not in ("general", "content", "ai_thread"):
        context_kind = "general"
    context_ref = data.get("context_ref")
    context_ref_json = json.dumps(context_ref, ensure_ascii=False) if context_ref else None
    attachment = data.get("attachment")
    attachment_json = None
    if attachment:
        attachment_json = json.dumps(attachment, ensure_ascii=False)
        if len(attachment_json) > _ATTACHMENT_MAX:
            return jsonify({"error": "附件過大"}), 400
    screenshot = (data.get("screenshot") or "").strip()
    if screenshot:
        # 260807 收緊:原本只檢查前綴是 data:image/,這放行了 data:image/svg+xml——
        # SVG 可以內嵌 <script>,而後台把這欄位渲染成 <a href>(點開即在後台同源
        # 執行)。改成明確白名單,見 _SCREENSHOT_PREFIXES。前端送的是
        # toDataURL('image/jpeg', 0.5)(static/js/feedback.js),在白名單內。
        if not screenshot.startswith(_SCREENSHOT_PREFIXES):
            screenshot = ""  # 不是白名單內的點陣圖 data URI 就丟棄,不猜測、不硬塞
        elif len(screenshot) > _SCREENSHOT_MAX:
            screenshot = ""  # 前端已經壓縮過,超限就整個不存(不做伺服器端二次壓縮)
    share_ok = bool(data.get("share_ok"))
    in_reply_to = data.get("in_reply_to")
    try:
        in_reply_to = int(in_reply_to) if in_reply_to else None
    except (TypeError, ValueError):
        in_reply_to = None

    conn = db.get_db()
    with conn:
        db.create_feedback(
            conn, g.user["id"], g.user["username"], body,
            page_path=page_path, page_title=page_title,
            context_kind=context_kind, context_ref=context_ref_json,
            attachment=attachment_json, share_ok=share_ok, in_reply_to=in_reply_to,
            screenshot=screenshot or None,
        )
    conn.close()
    return jsonify({"ok": True})
