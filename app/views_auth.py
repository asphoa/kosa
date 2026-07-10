"""註冊 / 登錄 / 登出。

註冊開放自助（2026-07-09 起改為電郵註冊，不再用邀請碼）：
首個註冊者自動成為管理員；線上已有管理員，故後續皆普通用戶。
所有自助註冊用戶一律 full_access=1（不再按有無邀請碼分受限／完整）。
防濫用兩道：表單蜜罐隱藏欄（機器人會填、真人看不見）+ 每 IP 輕量限流
（限額寬到一個班共用校園 NAT 同時註冊也不會被擋，只攔腳本洪水）。
邀請碼機制（invites 表、/admin 管理頁、cohort 歸班）仍保留在庫裏供將來需要時使用，
只是不再是註冊流程的一部分。
"""
import time
import threading
from flask import (Blueprint, render_template, request, redirect, url_for,
                   session, flash, g)
from . import db, auth, config
from .i18n import t

bp = Blueprint("auth", __name__)

# ---- 註冊防濫用（進程內，夠用；waitress 單進程多線程，用鎖護 dict）----
_REG_LOCK = threading.Lock()
_REG_HITS: dict[str, list[float]] = {}   # ip -> 最近註冊嘗試時間戳
_REG_WINDOW = 600      # 統計窗口（秒）＝10 分鐘
_REG_MAX = 60          # 每 IP 每窗口最多嘗試數；60 遠超一個班的量，只擋機器人洪水


def _client_ip() -> str:
    """取真實客戶端 IP：生產在 Caddy 反代後，真 IP 在 X-Forwarded-For 首跳。"""
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or "?"


def _rate_ok(ip: str) -> bool:
    now = time.time()
    with _REG_LOCK:
        hits = [ts for ts in _REG_HITS.get(ip, []) if now - ts < _REG_WINDOW]
        if len(hits) >= _REG_MAX:
            _REG_HITS[ip] = hits
            return False
        hits.append(now)
        _REG_HITS[ip] = hits
        return True


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        conn = db.get_db()
        user = db.get_user_by_name(conn, username)
        conn.close()
        if user and user["is_active"] and auth.verify_password(password, user["password_hash"]):
            session.clear()
            session["uid"] = user["id"]
            nxt = request.args.get("next") or url_for("main.dashboard")
            if not nxt.startswith("/"):
                nxt = url_for("main.dashboard")
            return redirect(nxt)
        flash(t("err_bad_credentials"), "error")
    return render_template("login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    conn = db.get_db()
    first_user = db.count_users(conn) == 0
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        honeypot = (request.form.get("hp_field_9x") or "").strip()   # 蜜罐：真人看不見，機器人常填

        # 蜜罐命中 / 超限：一律回通用錯誤，不透露具體機制
        if honeypot or not _rate_ok(_client_ip()):
            conn.close()
            flash(t("err_reg_unavailable"), "error")
            return render_template("register.html", first_user=first_user)

        error = None
        if not auth.valid_username(username):
            error = t("err_username_format")
        elif not auth.valid_email(email):
            error = t("err_email_format")
        elif len(password) < 8:
            error = t("err_password_short")
        elif password != password2:
            error = t("err_password_mismatch")
        elif db.get_user_by_name(conn, username):
            error = t("err_username_taken")
        elif db.get_user_by_email(conn, email):
            error = t("err_email_taken")

        if error:
            conn.close()
            flash(error, "error")
            return render_template("register.html", first_user=first_user)

        # 電郵註冊：不再有邀請碼分級，人人 full_access=1（管理員身份仍只給首個用戶）。
        uid = db.create_user(conn, username, auth.hash_password(password), email=email,
                             is_admin=1 if first_user else 0, full_access=1)
        conn.commit()
        conn.close()
        session.clear()
        session["uid"] = uid
        return redirect(url_for("main.dashboard"))

    conn.close()
    return render_template("register.html", first_user=first_user)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
