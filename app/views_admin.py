"""管理後台：用戶管理、密碼重置、邀請碼管理。僅 admin 層（creator + 白名單）可訪問。

⚠ creator 帳戶（config.CREATOR_USERNAME）在本後台**不可被任何人操作**——
不能刪除、不能停用、不能重置密碼。這是防鎖死的安全閥：admin 白名單是環境變量驅動的，
萬一某個 admin 誤操作或被盜，creator 仍能登錄進來收拾。見 app/roles.py。
"""
from datetime import datetime, timezone, timedelta
from flask import Blueprint, render_template, redirect, url_for, request, flash, g
from . import db, access, roles
from .auth import admin_required, hash_password, valid_email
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
    # 用**實際生效**的判斷覆蓋資料庫旗標，免得後台顯示與真實授權不符。
    #  - is_admin：一律取 roles.is_admin()（白名單算出來的），users.is_admin 那一列
    #    對授權永久無效，照它畫會騙人。
    #  - full_access：2026-08-03 起這一列真的有作用了，所以**不能**再照抄 is_admin
    #    （舊寫法 d["full_access"] = d["is_admin"] 會把管理員逐一授予的權限藏起來，
    #    後台就看不出到底授了誰）。取 has_restricted_access＝admin ∪ 逐一授權。
    users = []
    for u in users_raw:
        d = dict(u)
        d["role"] = roles.role_of(u)
        d["is_admin"] = 1 if roles.is_admin(u) else 0
        d["full_access"] = 1 if roles.has_restricted_access(u) else 0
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
    cohorts = db.list_cohorts(conn)
    conn.close()
    sections = [{"key": k, "label": t(label),
                 "visibility": stored_vis.get(k, access.DEFAULT_VISIBILITY)}
                for k, label in access.SECTIONS]
    return render_template("admin.html", users=users, invites=invites,
                           current_uid=g.user["id"], sections=sections, cohorts=cohorts)


@bp.route("/message/new", methods=["POST"])
@admin_required
def new_message():
    target = request.form.get("target", "user")
    subject = (request.form.get("subject") or "").strip() or None
    body = (request.form.get("body") or "").strip()
    if not body:
        flash(t("admin_msg_err_empty"), "error")
        return redirect(url_for("admin.index") + "#messages")

    conn = db.get_db()
    if target == "user":
        try:
            uid = int(request.form.get("user_id", ""))
        except (TypeError, ValueError):
            uid = None
        row = db.get_user_by_id(conn, uid) if uid is not None else None
        if not row:
            conn.close()
            flash(t("admin_msg_err_no_user"), "error")
            return redirect(url_for("admin.index") + "#messages")
        with conn:
            db.create_message(conn, uid, subject, body)
        n = 1
    elif target == "cohort":
        cohort = (request.form.get("cohort") or "").strip()
        uids = db.user_ids_by_cohort(conn, cohort) if cohort else []
        with conn:
            db.broadcast_message(conn, uids, subject, body)
        n = len(uids)
    else:  # 'all'
        uids = db.all_user_ids(conn)
        with conn:
            db.broadcast_message(conn, uids, subject, body)
        n = len(uids)
    conn.close()
    flash(t("admin_msg_sent").replace("{n}", str(n)), "info")
    return redirect(url_for("admin.index") + "#messages")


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
    """給／收某帳號的**內容**授權（users.full_access）。全站唯一的該列寫入路徑。

    2026-08-01～08-03 之間這裏是個空殼（只 flash 一句「已停用」不寫庫），因為當時
    整列被判定為漏洞遺留。08-03 重新啓用：漏洞在於**寫入路徑是匿名自助註冊**，
    不在於這一列存在；本路由掛 @admin_required，是可信寫入路徑。完整論證見
    app/roles.py 頂部。

    授予的是「看得到在版權內容」，**不含任何站務能力**——被授權者進 /admin、
    /reports/content 一樣 404（那兩處走 is_admin()，未放寬）。

    ⚠ 08-03 晚起，本旗標的內容視野也包含 `/refs` 參考書語義檢索：那一整塊都是在版權
    參考書的正文片段，屬內容不屬站務，故改判 has_restricted_access（見 views_refs.py
    頂部）。也就是說按下這顆按鈕，對方會多出一個導航入口——這是預期行為。
    """
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    if row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))
    # admin（含 creator）的內容權限來自 CORPUS_ADMINS，與這一列無關。允許在這裏
    # 翻他們的旗標只會製造兩個問題：後台顯示與實際授權不符；以及日後把某人移出
    # 白名單時，殘留的 full_access=1 讓他悄悄保住版權內容。故直接拒絕。
    if roles.is_admin(row):
        conn.close()
        flash("管理員的權限由 CORPUS_ADMINS 白名單決定，此開關對其無效。", "error")
        return redirect(url_for("admin.index"))
    with conn:
        db.toggle_full_access(conn, uid)
    granted = not roles.has_content_grant(row)   # row 是改動前的快照
    conn.close()
    flash(f"已{'授予' if granted else '取消'}用戶 {row['username']} 的完整內容權限"
          f"（僅內容，不含後台）。", "info")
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


@bp.route("/user/<int:uid>/update-profile", methods=["POST"])
@admin_required
def update_profile(uid):
    """改 email／cohort。這兩個是純資料欄位，不涉及權限判定（is_admin/full_access
    另有各自的專用寫入路徑），故沒有 creator 保護：任何 admin 都能改任何人（含 creator
    自己）的這兩欄，改壞了也頂多是聯絡方式或班級標籤錯，不會動到誰能登進後台。
    """
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    if row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))

    email = (request.form.get("email") or "").strip() or None
    cohort = (request.form.get("cohort") or "").strip() or None

    if email is not None and not valid_email(email):
        conn.close()
        flash("Email 格式不對。", "error")
        return redirect(url_for("admin.index"))
    if email is not None:
        existing = db.get_user_by_email(conn, email)
        if existing is not None and existing["id"] != uid:
            conn.close()
            flash(f"Email {email} 已被用戶 {existing['username']} 使用。", "error")
            return redirect(url_for("admin.index"))

    with conn:
        db.update_profile(conn, uid, email, cohort)
    conn.close()
    flash(f"用戶 {row['username']} 的資料已更新。", "info")
    return redirect(url_for("admin.index"))
