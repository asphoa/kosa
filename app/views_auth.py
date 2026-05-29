"""註冊 / 登錄 / 登出。註冊需有效邀請碼（首個用戶自動成為管理員，免邀請碼）。"""
from flask import (Blueprint, render_template, request, redirect, url_for,
                   session, flash, g)
from . import db, auth

bp = Blueprint("auth", __name__)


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
        flash("用戶名或密碼錯誤。", "error")
    return render_template("login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    conn = db.get_db()
    first_user = db.count_users(conn) == 0
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        invite = (request.form.get("invite") or "").strip()

        error = None
        if not auth.valid_username(username):
            error = "用戶名需 3–32 位，僅限字母、數字、下劃線、連字符。"
        elif len(password) < 8:
            error = "密碼至少 8 位。"
        elif password != password2:
            error = "兩次輸入的密碼不一致。"
        elif db.get_user_by_name(conn, username):
            error = "該用戶名已被占用。"
        elif not first_user:
            inv = db.get_invite(conn, invite)
            if inv is None:
                error = "邀請碼無效。"
            elif inv["used_by"] is not None:
                error = "該邀請碼已被使用。"

        if error:
            conn.close()
            flash(error, "error")
            return render_template("register.html", first_user=first_user)

        uid = db.create_user(conn, username, auth.hash_password(password),
                             is_admin=1 if first_user else 0)
        if not first_user:
            db.redeem_invite(conn, invite, uid)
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
