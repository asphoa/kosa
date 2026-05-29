"""管理後台：用戶管理、密碼重置、邀請碼管理。僅管理員可訪問。"""
from flask import Blueprint, render_template, redirect, url_for, request, flash, g
from . import db
from .auth import admin_required, hash_password

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@admin_required
def index():
    conn = db.get_db()
    users_raw = db.list_users(conn)
    users = [dict(u) for u in users_raw]
    invites_raw = db.list_invites(conn)
    user_map = {u["id"]: u["username"] for u in users}
    invites = []
    for inv in invites_raw:
        inv_dict = dict(inv)
        inv_dict["used_by_name"] = user_map.get(inv_dict["used_by"]) if inv_dict["used_by"] else None
        invites.append(inv_dict)
    conn.close()
    return render_template("admin.html", users=users, invites=invites, current_uid=g.user["id"])


@bp.route("/invite/new", methods=["POST"])
@admin_required
def new_invite():
    try:
        count = max(1, min(20, int(request.form.get("count", 1))))
    except (ValueError, TypeError):
        count = 1
    note = request.form.get("note", "").strip() or None
    conn = db.get_db()
    codes = []
    with conn:
        for _ in range(count):
            code = db.gen_invite_code()
            db.create_invite(conn, code, note)
            codes.append(code)
    conn.close()
    flash(f"已生成 {count} 枚邀請碼：{', '.join(codes)}", "info")
    return redirect(url_for("admin.index"))


@bp.route("/invite/<code>/revoke", methods=["POST"])
@admin_required
def revoke_invite(code):
    conn = db.get_db()
    with conn:
        db.revoke_invite(conn, code)
    conn.close()
    flash(f"邀請碼 {code} 已撤銷。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/delete", methods=["POST"])
@admin_required
def delete_user(uid):
    if uid == g.user["id"]:
        flash("不能刪除自己的帳號。", "error")
        return redirect(url_for("admin.index"))
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    if row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))
    username = row["username"]
    with conn:
        db.delete_user(conn, uid)
    conn.close()
    flash(f"用戶 {username} 已刪除。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/toggle-active", methods=["POST"])
@admin_required
def toggle_active(uid):
    if uid == g.user["id"]:
        flash("不能停用自己的帳號。", "error")
        return redirect(url_for("admin.index"))
    conn = db.get_db()
    with conn:
        db.toggle_active(conn, uid)
    conn.close()
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/reset-password", methods=["POST"])
@admin_required
def reset_password(uid):
    new_pw = request.form.get("new_password", "")
    if len(new_pw) < 8:
        flash("新密碼至少 8 位。", "error")
        return redirect(url_for("admin.index"))
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    if row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))
    with conn:
        db.set_password(conn, uid, hash_password(new_pw))
    conn.close()
    flash(f"用戶 {row['username']} 的密碼已重置。", "info")
    return redirect(url_for("admin.index"))
