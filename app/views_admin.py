"""管理後台：用戶管理、密碼重置、邀請碼管理。僅 admin 層（creator + 白名單）可訪問。

⚠ creator 帳戶（config.CREATOR_USERNAME）在本後台**不可被任何人操作**——
不能刪除、不能停用、不能重置密碼。這是防鎖死的安全閥：admin 白名單是環境變量驅動的，
萬一某個 admin 誤操作或被盜，creator 仍能登錄進來收拾。見 app/roles.py。
"""
from datetime import datetime, timezone, timedelta
from flask import Blueprint, render_template, redirect, url_for, request, flash, g
from . import db, access, roles
from .auth import admin_required, hash_password
from .i18n import t

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _is_creator_uid(conn, uid) -> bool:
    row = db.get_user_by_id(conn, uid)
    return row is not None and roles.is_creator(row)


@bp.route("/")
@admin_required
def index():
    conn = db.get_db()
    users_raw = db.list_users(conn)
    # 用**實際生效**的角色覆蓋資料庫裏那兩個已失效的旗標，免得後台顯示與真實授權不符
    # （舊面板照 is_admin/full_access 畫，而那兩列現在對授權毫無作用）。
    users = []
    for u in users_raw:
        d = dict(u)
        d["role"] = roles.role_of(u)
        d["is_admin"] = 1 if roles.is_admin(u) else 0
        d["full_access"] = d["is_admin"]
        d["is_creator"] = roles.is_creator(u)
        users.append(d)
    invites_raw = db.list_invites(conn)
    user_map = {u["id"]: u["username"] for u in users}
    invites = []
    for inv in invites_raw:
        inv_dict = dict(inv)
        inv_dict["used_by_name"] = user_map.get(inv_dict["used_by"]) if inv_dict["used_by"] else None
        invites.append(inv_dict)
    stored_vis = db.get_section_visibility(conn)
    conn.close()
    sections = [{"key": k, "label": t(label),
                 "visibility": stored_vis.get(k, access.DEFAULT_VISIBILITY)}
                for k, label in access.SECTIONS]
    return render_template("admin.html", users=users, invites=invites,
                           current_uid=g.user["id"], sections=sections)


@bp.route("/visibility", methods=["POST"])
@admin_required
def save_visibility():
    """保存每個板塊的可見性：表單 vis_<key>=public|members。缺省視為 members。"""
    conn = db.get_db()
    with conn:
        for key, _ in access.SECTIONS:
            v = request.form.get(f"vis_{key}")
            db.set_section_visibility(conn, key, "public" if v == "public" else "members")
    conn.close()
    flash(t("vis_saved"), "info")
    return redirect(url_for("admin.index") + "#visibility")


@bp.route("/invite/new", methods=["POST"])
@admin_required
def new_invite():
    try:
        count = max(1, min(20, int(request.form.get("count", 1))))
    except (ValueError, TypeError):
        count = 1
    note = request.form.get("note", "").strip() or None
    cohort = request.form.get("cohort", "").strip() or None
    # 每碼可兌換人數：0 或空 = 不限（班級碼）；≥1 = 限額
    try:
        max_uses = max(0, int(request.form.get("max_uses", 1)))
    except (ValueError, TypeError):
        max_uses = 1
    # 有效天數：>0 則 N 天後過期；0 / 空 = 不過期
    expires_at = None
    try:
        days = int(request.form.get("expires_days", 0))
    except (ValueError, TypeError):
        days = 0
    if days > 0:
        expires_at = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
    conn = db.get_db()
    codes = []
    with conn:
        for _ in range(count):
            code = db.gen_invite_code()
            db.create_invite(conn, code, note, max_uses=max_uses,
                             expires_at=expires_at, cohort=cohort)
            codes.append(code)
    conn.close()
    kind = "班級碼（不限人數）" if max_uses == 0 else f"限 {max_uses} 人"
    flash(f"已生成 {count} 枚邀請碼 · {kind}：{', '.join(codes)}", "info")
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
    if roles.is_creator(row):
        conn.close()
        flash("creator 帳戶受保護，不可刪除。", "error")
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
    if _is_creator_uid(conn, uid):
        conn.close()
        flash("creator 帳戶受保護，不可停用。", "error")
        return redirect(url_for("admin.index"))
    with conn:
        db.toggle_active(conn, uid)
    conn.close()
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/toggle-access", methods=["POST"])
@admin_required
def toggle_access(uid):
    """⚠ 2026-08-01 起**已失效**，保留只為不讓後台舊表單按鈕 404。

    users.full_access 這一列對授權不再有任何作用（權限改由 CORPUS_ADMINS
    白名單按需計算，見 app/roles.py）。真去翻這個旗標只會造成「後台顯示已授權、
    實際沒授權」的錯覺，比不做還糟，所以這裏乾脆不寫庫，只提示正確做法。
    """
    flash("此開關已停用。授權改為白名單制：編輯 /opt/corpus/corpus.env 的 "
          "CORPUS_ADMINS 後 systemctl restart corpus-site。", "error")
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
    if roles.is_creator(row) and uid != g.user["id"]:
        conn.close()
        flash("creator 帳戶受保護，其他人不可重置其密碼。", "error")
        return redirect(url_for("admin.index"))
    with conn:
        db.set_password(conn, uid, hash_password(new_pw))
    conn.close()
    flash(f"用戶 {row['username']} 的密碼已重置。", "info")
    return redirect(url_for("admin.index"))
