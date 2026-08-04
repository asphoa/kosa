"""站方 → 用戶私訊收件匣：註冊歡迎信 + 後台手動發送的訊息，登錄用戶各自只看得到
寄給自己的那些（不是公開留言板，見 views_contact.py 的方向相反）。

進站頁面即視為已讀：開啟 /messages 當下,把「開啟前」尚未讀的那批記下來（供模板標
「新」),再整批標成已讀。不做逐條已讀勾選,MVP 夠用。
"""
from flask import Blueprint, render_template, g
from . import db
from .auth import login_required

bp = Blueprint("messages", __name__)


@bp.route("/messages")
@login_required
def inbox():
    conn = db.get_db()
    unread_ids = set(db.unread_message_ids(conn, g.user["id"]))
    msgs = db.list_messages(conn, g.user["id"])
    with conn:
        db.mark_messages_read(conn, g.user["id"], list(unread_ids))
    conn.close()
    return render_template("messages.html", msgs=msgs, unread_ids=unread_ids)
