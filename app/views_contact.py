"""Contact / 問題回報留言板：登錄用戶可留言報告站點問題，公開列表按時間倒序給全體登錄用戶看。
防濫用：同 views_auth 的兩道——表單蜜罐隱藏欄 + 每 IP 輕量限流。

260807：限流實作搬到 app/ratelimit.py 與 views_feedback.py 共用（原本兩邊各抄一份
逐字相同的 `_rate_ok`）。「各檔獨立限流器，互不共用狀態」這個原有語義沒有變——現在
靠 key 的 `contact:` 命名空間前綴維持，不再靠各自持有一個字典。
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, g
from . import db
from .auth import login_required, admin_required
from .i18n import t
from .ratelimit import client_ip, rate_ok

bp = Blueprint("contact", __name__)

_WINDOW = 600     # 10 分鐘
_MAX = 20         # 每 IP 每窗口最多 20 條，遠超正常手速，只攔腳本洪水

_BODY_MAX = 2000  # 單條留言字數上限


@bp.route("/contact", methods=["GET", "POST"])
@login_required
def board():
    if request.method == "POST":
        honeypot = (request.form.get("hp_note_2y") or "").strip()
        body = (request.form.get("body") or "").strip()
        if honeypot or not rate_ok(f"contact:{client_ip()}", _MAX, _WINDOW):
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
