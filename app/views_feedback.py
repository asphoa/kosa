# -*- coding: utf-8 -*-
"""私密反饋提交端點（260804d S1）——全站浮動膠囊打這裡。跟 /contact 的公開板
是兩回事：這裡是私訊站方，只有本人與 admin 看得到；收件匣（/admin/inbox）
把這裡跟既有的 contact_messages 匯流成一個列表，見 views_admin.py。"""
import json
import threading
import time

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db

bp = Blueprint("feedback", __name__)

_LOCK = threading.Lock()
_HITS: dict = {}
_WINDOW = 600
_MAX = 20
_BODY_MAX = 2000
_ATTACHMENT_MAX = 64 * 1024
_SCREENSHOT_MAX = 1800 * 1024  # base64 後上限,約對應原圖 1.3MB 左右


@bp.before_request
def _raise_body_limit_for_screenshot():
    # 全站 MAX_CONTENT_LENGTH=1MB(app/__init__.py),但反饋帶的近似截圖(base64
    # JPEG)常超過——只在這條路由放寬,同 views_ai_demo.py 的 OCR 端點先例。
    if request.endpoint == "feedback.api_feedback":
        request.max_content_length = 3 * 1024 * 1024


def _client_ip() -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or "?"


def _rate_ok(ip: str) -> bool:
    now = time.time()
    with _LOCK:
        hits = [ts for ts in _HITS.get(ip, []) if now - ts < _WINDOW]
        if len(hits) >= _MAX:
            _HITS[ip] = hits
            return False
        hits.append(now)
        _HITS[ip] = hits
        return True


@bp.route("/api/feedback", methods=["POST"])
@login_required
def api_feedback():
    data = request.get_json(silent=True) or {}
    honeypot = (data.get("hp_note") or "").strip()
    if honeypot or not _rate_ok(_client_ip()):
        return jsonify({"error": "請稍後再試"}), 429
    body = (data.get("body") or "").strip()[:_BODY_MAX]
    if not body:
        return jsonify({"error": "請輸入內容"}), 400
    page_path = (data.get("page_path") or "").strip()[:500]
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
        if not screenshot.startswith("data:image/"):
            screenshot = ""  # 不是圖片 data URI 就丟棄,不猜測、不硬塞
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
