"""Contact / 問題回報留言板：登錄用戶可留言報告站點問題，公開列表按時間倒序給全體登錄用戶看。
防濫用：同 views_auth 的兩道——表單蜜罐隱藏欄 + 每 IP 輕量限流（各檔獨立限流器，互不共用狀態）。
"""
import time
import threading
from flask import Blueprint, render_template, request, redirect, url_for, flash, g
from . import db
from .auth import login_required, admin_required
from .i18n import t

bp = Blueprint("contact", __name__)

_LOCK = threading.Lock()
_HITS: dict[str, list[float]] = {}   # ip -> 最近發帖時間戳
_WINDOW = 600     # 10 分鐘
_MAX = 20         # 每 IP 每窗口最多 20 條，遠超正常手速，只攔腳本洪水

_BODY_MAX = 2000  # 單條留言字數上限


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


@bp.route("/contact", methods=["GET", "POST"])
@login_required
def board():
    if request.method == "POST":
        honeypot = (request.form.get("hp_note_2y") or "").strip()
        body = (request.form.get("body") or "").strip()
        if honeypot or not _rate_ok(_client_ip()):
            flash(t("contact_err_generic"), "error")
            return redirect(url_for("contact.board"))
        if not body:
            flash(t("contact_err_empty"), "error")
            return redirect(url_for("contact.board"))
        body = body[:_BODY_MAX]
        conn = db.get_db()
        with conn:
            db.create_contact_message(conn, g.user["id"], g.user["username"], body)
        conn.close()
        flash(t("contact_posted"), "info")
        return redirect(url_for("contact.board"))

    conn = db.get_db()
    msgs = db.list_contact_messages(conn)
    conn.close()
    return render_template("contact.html", msgs=msgs)


@bp.route("/contact/<int:msg_id>/delete", methods=["POST"])
@admin_required
def delete_message(msg_id):
    conn = db.get_db()
    with conn:
        db.delete_contact_message(conn, msg_id)
    conn.close()
    flash(t("contact_deleted"), "info")
    return redirect(url_for("contact.board"))
