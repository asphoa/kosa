"""管理後台：用戶管理、密碼重置、邀請碼管理。僅 admin 層（creator + 白名單）可訪問。

⚠ creator 帳戶（config.CREATOR_USERNAME）在本後台**不可被任何人操作**——
不能刪除、不能停用、不能重置密碼。這是防鎖死的安全閥：admin 白名單是環境變量驅動的，
萬一某個 admin 誤操作或被盜，creator 仍能登錄進來收拾。見 app/roles.py。

2026-08-04（第二輪）：admin **這一層之間互不干涉**
------------------------------------------------
創始者定的規矩：admin 這個角色要能做的是三件事——看得到站內全部內容、調動
worker/student 的權限、邀請新用戶；**不包含**「動另一個 admin 的帳號」。

所以帳號管理類操作（刪除／停用／重置密碼／任免 admin）一旦**操作目標本身是
admin**，就只有 creator 能做；admin 對 student/worker 目標的操作完全不變。

這與上一輪 `toggle_admin` 收給 creator 是同一條論證的延伸。當時堵的是「兩個
admin 互相授權、繞開 creator 擴權」的**共謀鏈**；但只堵授權是不夠的——若
admin A 能重置 admin B 的密碼，A 就能直接接管 B 的帳號，「不能互授」形同虛設；
能停用／刪除 B，則是單方面把對方踢出這一層。**能毀掉同層的人，和能任命同層的
人，是同一種權力**，兩者要一起收才自洽。收完之後 admin 之間真正做到了互不影響，
creator 是唯一能管 admin 帳號本身的人。

實現：五條路由（刪除／停用／重置密碼／任免 admin／改資料）共用 `_guard_target()`，
不各寫各的——各寫各的必然出現「改一次要改五遍、漏一處就是一個洞」，而漏掉的
那處不會有任何症狀。`update_profile` 為什麼也算在內（email 是身份串、不是純
資料），見那個函式自己的說明。
"""
from datetime import datetime, timezone, timedelta
from flask import Blueprint, render_template, redirect, url_for, request, flash, g
from . import db, access, config, roles, auth
from .auth import admin_required, hash_password, valid_email
from .roles import creator_required
from .i18n import t

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _guard_target(row, verb: str):
    """帳號管理類操作的統一目標檢查。可以動 → 回 None；不可以 → 回一個 redirect。

    四條路由（delete_user / toggle_active / reset_password / toggle_admin）共用
    這一個函式，理由見本文件頂部：判斷散在四處遲早會漏，而漏掉的那處不報錯。

    兩條規則，順序不可調換：

      ① **目標是 creator → 任何人都不能動**（含 creator 本人走這條路徑）。
         這是既有的防鎖死安全閥，原樣保留。
      ② **目標是 admin → 只有 creator 能動**（2026-08-04 第二輪新增）。
         admin 對 admin 的帳號操作一律拒絕：能重置對方密碼＝能接管對方帳號，
         能停用／刪除＝能單方面把對方踢出這一層，兩者都等於「在 admin 這一層
         上互相影響」。目標是 student／worker 時本函式不攔，行為與加它之前
         逐字節一致。

    ⚠ 判 admin 用 `roles.is_admin()`，即 creator ∪ env 白名單 ∪ 資料庫任命
    三源合流的結果——**不要**改成只看資料庫那一列。env 白名單裏的 admin 同樣
    受這條保護；只看一列會讓「配置鎖定」的那批人反而可以被別的 admin 刪掉。

    `verb` 只用於提示文案（「刪除」「停用」…），不參與判斷。
    """
    if row is None:
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))
    if roles.is_creator(row):
        flash(f"creator 帳戶受保護，不可{verb}。", "error")
        return redirect(url_for("admin.index"))
    if roles.is_admin(row) and not roles.is_creator(g.user):
        flash(f"對方是管理員，只有創始者能{verb}管理員的帳戶。", "error")
        return redirect(url_for("admin.index"))
    return None


@bp.route("/")
@admin_required
def index():
    conn = db.get_db()
    users_raw = db.list_users(conn)
    # 用**實際生效**的判斷覆蓋資料庫旗標，免得後台顯示與真實授權不符。
    #  - is_admin：一律取 roles.is_admin()——2026-08-04 起＝creator ∪ env 白名單
    #    ∪ 資料庫任命三源合流，照單一欄位畫都會騙人，必須取合流後的結果。
    #  - full_access：2026-08-03 起這一列真的有作用了，所以**不能**再照抄 is_admin
    #    （舊寫法 d["full_access"] = d["is_admin"] 會把管理員逐一授予的權限藏起來，
    #    後台就看不出到底授了誰）。取 has_restricted_access＝admin ∪ 逐一授權。
    #  - is_env_admin / is_db_admin：任免按鈕要用——env 白名單的 admin 資格
    #    「配置鎖定」，按鈕對其無效，模板須據此改渲染 badge 而非按鈕。
    users = []
    for u in users_raw:
        d = dict(u)
        d["role"] = roles.role_of(u)
        d["is_admin"] = 1 if roles.is_admin(u) else 0
        d["full_access"] = 1 if roles.has_restricted_access(u) else 0
        d["is_creator"] = roles.is_creator(u)
        d["is_env_admin"] = roles.is_env_admin(u)
        d["is_db_admin"] = roles.is_db_admin(u)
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
    bad = _guard_target(row, "刪除")
    if bad is not None:
        conn.close()
        return bad
    username = row["username"]
    with conn:
        # ⚠ db.delete_user() 不只刪 kosa.db 一張表——它同時清 discussions.db 的
        # 孤兒資料與磁碟上的用戶文庫檔案，三處缺一就是永久殘留。細節見該函式。
        db.delete_user(conn, uid)
        db.log_admin_action(conn, g.user["id"], g.user["username"],
                            "delete_user", f"刪除用戶 {username}(uid={uid})")
    conn.close()
    flash(f"用戶 {username} 已刪除（含討論記錄與已上傳文獻）。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/toggle-active", methods=["POST"])
@admin_required
def toggle_active(uid):
    if uid == g.user["id"]:
        flash("不能停用自己的帳號。", "error")
        return redirect(url_for("admin.index"))
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    bad = _guard_target(row, "停用")
    if bad is not None:
        conn.close()
        return bad
    disabled = bool(row["is_active"])   # row 是改動前的快照：本來啓用 → 這次是停用
    with conn:
        db.toggle_active(conn, uid)
        db.log_admin_action(
            conn, g.user["id"], g.user["username"], "toggle_active",
            f"{'停用' if disabled else '啓用'}用戶 {row['username']}(uid={uid})")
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
    # admin（含 creator）的內容權限來自 KOSA_ADMINS，與這一列無關。允許在這裏
    # 翻他們的旗標只會製造兩個問題：後台顯示與實際授權不符；以及日後把某人移出
    # 白名單時，殘留的 full_access=1 讓他悄悄保住版權內容。故直接拒絕。
    if roles.is_admin(row):
        conn.close()
        flash("管理員的權限由 KOSA_ADMINS 白名單決定，此開關對其無效。", "error")
        return redirect(url_for("admin.index"))
    granted = not roles.has_content_grant(row)   # row 是改動前的快照
    with conn:
        db.toggle_full_access(conn, uid)
        db.log_admin_action(
            conn, g.user["id"], g.user["username"], "toggle_access",
            f"{'授予' if granted else '取消'}用戶 {row['username']}(uid={uid}) 的完整內容權限")
    conn.close()
    flash(f"已{'授予' if granted else '取消'}用戶 {row['username']} 的完整內容權限"
          f"（僅內容，不含後台）。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/toggle-admin", methods=["POST"])
@creator_required
def toggle_admin(uid):
    """任免 admin（寫 users.is_admin）。全站唯一的該列寫入路徑，**僅 creator** 可按。

    這是 2026-08-04 重新啓用 users.is_admin 的那條「單一受保護寫入路徑」——
    完整安全論證（與 2026-08-01 匿名註冊寫權限位那個漏洞的逐條差別）見
    app/roles.py 頂部同日一節，改本函式前先讀完那五條。

    為什麼掛 @creator_required 而不是比照 toggle_access 掛 @admin_required：
    full_access 只發內容鑰匙，admin 發的是後台鑰匙（用戶管理、密碼重置、群發），
    若 admin 也能任免 admin，兩個 admin 即可互相授權、繞開 creator 擴權；
    收在 creator 一人手裏，權責根保持單一。要放寬只需換掉本行裝飾器（單點），
    但先過一遍 roles.py 頂部第②條的共謀鏈論證。

    三類對象直接拒絕（前兩類走共用的 `_guard_target`，第三類是本路由特有）：
      ① 不存在的 uid、以及 creator 自己——creator 是絕對保護，與
        delete_user/toggle_active/reset_password 一脈相承：任何人（本路由裏即
        creator 本人）都不能動 creator 的權限位，也防止 creator 誤把自己寫進
        一個無意義的狀態。`_guard_target` 的第②條規則（目標是 admin 則只有
        creator 能動）在這裏恒滿足——本路由已掛 @creator_required，操作者必是
        creator；把降級一個現任 admin 這件事放行正是本路由的用途。
      ② env 白名單（KOSA_ADMINS）命中者——其資格「配置鎖定」在服務器 env，
        資料庫這一列對他無效；靜默翻列會造成「後台看着像收回了、實際還是 admin」
        的假象，必須明着拒絕並告知去改 env。
    """
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    bad = _guard_target(row, "任免")
    if bad is not None:
        conn.close()
        return bad
    if roles.is_env_admin(row):
        conn.close()
        flash(f"用戶 {row['username']} 在 KOSA_ADMINS 配置白名單裏（配置鎖定），"
              f"此開關對其無效；要除名請改服務器 kosa.env 並重啓。", "error")
        return redirect(url_for("admin.index"))
    granted = not roles.is_db_admin(row)   # row 是改動前的快照
    with conn:
        db.toggle_admin(conn, uid)
        db.log_admin_action(
            conn, g.user["id"], g.user["username"], "toggle_admin",
            f"{'任命' if granted else '免去'}用戶 {row['username']}(uid={uid}) 的管理員身分")
    conn.close()
    flash(f"已{'任命' if granted else '免去'}用戶 {row['username']} 的管理員身分"
          f"（{'即時生效，含後台全部站務能力' if granted else '即時生效，其內容授權（full_access）不受影響'}）。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/reset-password", methods=["POST"])
@admin_required
def reset_password(uid):
    new_pw = request.form.get("new_password", "")
    # 260807：長度門檻改跟 views_auth.py 註冊路徑同一份規則（auth.MIN_PASSWORD_LEN
    # /auth.is_common_password），別讓兩個「密碼夠不夠強」的判斷各自維護、悄悄
    # 走鐘——這正是這次審查另外抓到的 make_students.py 密碼雜湊重複實作同一個
    # 錯誤形狀。
    if len(new_pw) < auth.MIN_PASSWORD_LEN:
        flash(f"新密碼至少 {auth.MIN_PASSWORD_LEN} 位。", "error")
        return redirect(url_for("admin.index"))
    if auth.is_common_password(new_pw):
        flash("這個密碼太常見，容易被猜到，請換一個。", "error")
        return redirect(url_for("admin.index"))
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    # 改自己的密碼永遠允許——`_guard_target` 攔的是「動別人的帳號」，
    # 而 creator／admin 給自己改密碼是自助行為，不是互相影響。這條特例本來
    # 就在（原寫法是 `is_creator(row) and uid != g.user["id"]`），這裏只是把它
    # 提前成一個明確的分支，好讓下面統一走共用守衛。
    if uid != g.user["id"]:
        bad = _guard_target(row, "重置密碼")
        if bad is not None:
            conn.close()
            return bad
    elif row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))
    with conn:
        db.set_password(conn, uid, hash_password(new_pw))
        # 改自己的密碼也記——這條路徑同時服務「自助改密」與「重置別人的密碼」，
        # 分開判斷只會多一個會漏的分支；target_desc 本身已寫清楚對象是誰。
        db.log_admin_action(
            conn, g.user["id"], g.user["username"], "reset_password",
            f"重置用戶 {row['username']}(uid={uid}) 的密碼"
            + ("（本人自助）" if uid == g.user["id"] else ""))
    conn.close()
    flash(f"用戶 {row['username']} 的密碼已重置。", "info")
    return redirect(url_for("admin.index"))


@bp.route("/user/<int:uid>/update-profile", methods=["POST"])
@admin_required
def update_profile(uid):
    """改 email／cohort。

    ⚠ 2026-08-04 第二輪：本路由**一併收進** admin 互不干涉的範圍（`_guard_target`）。

    原本的註釋說這兩欄「是純資料欄位、不涉及權限判定」——**這句話是錯的**，
    而且錯得不明顯，所以寫下來：`roles.is_admin()` 比對 KOSA_ADMINS 白名單時
    認 username **或 email**。於是 email 根本不是純資料，它是一個身份串：

      · 往上：把某人的 email 改成白名單裏的地址 → 對方當場變成 admin。
        （這個方向上一輪已經堵了，見下面的白名單校驗。）
      · 往下：某個 admin 的資格若來自白名單命中他的 **email**，那麼另一個 admin
        只要把他的 email 改掉，就**靜默地把他降級了**——一條看起來只是在改
        聯絡方式的路由，實際效果等同「停用對方的管理員身分」。

    第二個方向正是創始者說的「在 admin 這一層上互相影響」，且比刪號更隱蔽
    （後台列表上對方仍在，只是角色欄悄悄從管理員變成了 —）。所以標準與
    刪號／改密碼一致：**目標是 admin 就只有 creator 能改**；改自己不受限
    （自助行為）；目標是 student／worker 完全照舊。
    """
    conn = db.get_db()
    row = db.get_user_by_id(conn, uid)
    if uid != g.user["id"]:
        bad = _guard_target(row, "修改")
        if bad is not None:
            conn.close()
            return bad
    elif row is None:
        conn.close()
        flash("用戶不存在。", "error")
        return redirect(url_for("admin.index"))

    email = (request.form.get("email") or "").strip() or None
    cohort = (request.form.get("cohort") or "").strip() or None

    if email is not None and not valid_email(email):
        conn.close()
        flash("Email 格式不對。", "error")
        return redirect(url_for("admin.index"))
    # ⚠ 2026-08-04 安全體檢補的口子：roles.is_admin() 按 username **或 email** 比對
    # KOSA_ADMINS 白名單，而 email 是本路由可寫的「純資料」欄——把任何用戶的 email
    # 改成白名單裏的地址，等於當場把他變成 admin。任免 admin 是本輪剛決定只留給
    # creator 的能力（見 toggle_admin），不能讓任何 admin 從這條「改資料」路徑繞回來。
    # 對 creator 也一樣攔：這條路徑就不該碰得到 admin 資格，creator 要任免請走正門。
    if email is not None and email.lower() in config.ADMIN_WHITELIST:
        conn.close()
        flash(f"Email {email} 在 KOSA_ADMINS 管理員白名單裏，改上去等於授予後台權限，"
              f"已拒絕。任免管理員請用專門的任免按鈕。", "error")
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


# ---- 收件匣（260804d S1）：匯流私密反饋（feedback）與公開板（contact_messages）----

@bp.route("/inbox")
@admin_required
def inbox():
    status = request.args.get("status", "open")
    conn = db.get_db()
    fb_rows = db.list_feedback(conn, status=status)
    # 公開板沒有獨立的「按狀態篩選」查詢（量小，應用層濾）；status 欄位由
    # migrate() 冪等 ALTER 補上，預設 'open'。
    cm_rows = [r for r in db.list_contact_messages(conn)
               if status == "all" or (r["status"] or "open") == status]
    conn.close()
    items = (
        [{"kind": "feedback", "row": r} for r in fb_rows] +
        [{"kind": "contact", "row": r} for r in cm_rows]
    )
    items.sort(key=lambda x: x["row"]["created_at"] if x["kind"] == "feedback" else x["row"]["created_at"], reverse=True)
    return render_template("admin_inbox.html", items=items, status=status)


@bp.route("/inbox/<int:fb_id>/status", methods=["POST"])
@admin_required
def inbox_status(fb_id):
    new_status = request.form.get("status", "read")
    source = request.form.get("source", "feedback")
    conn = db.get_db()
    with conn:
        if source == "contact":
            db.mark_contact_message_status(conn, fb_id, new_status)
        else:
            db.mark_feedback_status(conn, fb_id, new_status, g.user["id"])
    conn.close()
    return redirect(url_for("admin.inbox", status=request.args.get("status", "open")))


@bp.route("/inbox/<int:fb_id>/reply", methods=["POST"])
@admin_required
def inbox_reply(fb_id):
    """回覆橋（260804d §3.3）：寫一條既有站內信給原發件用戶，原反饋標 resolved。"""
    body = (request.form.get("body") or "").strip()
    conn = db.get_db()
    fb = db.get_feedback(conn, fb_id)
    if not fb or not fb["user_id"] or not body:
        conn.close()
        flash("回覆失敗：找不到原反饋或收件人已註銷帳號。", "error")
        return redirect(url_for("admin.inbox"))
    excerpt = (fb["body"] or "")[:80]
    subject = f"Re: {excerpt}"
    reply_body = f"> {excerpt}\n\n{body}"
    with conn:
        db.create_message(conn, fb["user_id"], subject, reply_body)
        db.reply_feedback(conn, fb_id, g.user["id"], None)
    conn.close()
    flash("已回覆，對方會在站內信看到。", "info")
    return redirect(url_for("admin.inbox"))


@bp.route("/sources")
@admin_required
def sources():
    """260806b §9.1 第 2 件：應通知刪除通道的後台工具——只給元數據（標題/大小/
    日期/擁有者），不讀內容（見 db.list_all_user_sources_admin 的說明）。"""
    conn = db.get_db()
    rows = db.list_all_user_sources_admin(conn)
    conn.close()
    return render_template("admin_sources.html", sources=rows)


@bp.route("/sources/<int:source_id>/delete", methods=["POST"])
@admin_required
def delete_source(source_id):
    from . import user_sources as us
    conn = db.get_db()
    row = db.get_user_source_admin(conn, source_id)
    if not row:
        conn.close()
        flash("找不到這份文獻（可能已被刪除）。", "error")
        return redirect(url_for("admin.sources"))
    owner_id = row["user_id"]
    owner = db.get_user_by_id(conn, owner_id)
    # 260807 安全審查：這裡原本沒有任何對象檢查，跟 delete_user/toggle_active/
    # reset_password/toggle_admin 四條「規矩只寫了一半」——一個管理員能刪掉另一個
    # 管理員（甚至 creator 自己）私人上傳的文獻,即使帳號層面的操作彼此互相動不了。
    # 補上跟那四條一樣的 _guard_target,取「能毀掉同層的人＝能任命同層的人，兩者
    # 是同一種權力，一起收」這條既有原則,把它從只覆蓋帳號延伸到覆蓋內容。
    # 目前站上 KOSA_ADMINS 是空白名單、資料庫任命的 admin 也還沒有第二人，這個
    # 缺口暫時沒有第二個管理員可以拿來利用——這裡先把設計原則對齊，不用等真的
    # 出現第二個管理員才補。owner 為 None（帳號已被刪但文獻孤兒殘留）時
    # _guard_target 的「用戶不存在」分支會擋下，維護者可用其他管道另行處理孤兒檔。
    bad = _guard_target(owner, "刪除")
    if bad is not None:
        conn.close()
        return bad
    owner_name = owner["username"] if owner else "?"
    with conn:
        db.delete_user_source_admin(conn, source_id)
        # 這是本後台唯一「動別人私人資料」的操作，最需要留痕：管理員只看得到
        # 元數據就按了刪除，事後至少要查得出是誰、刪的是哪一份、屬於誰。
        db.log_admin_action(
            conn, g.user["id"], g.user["username"], "delete_source",
            f"刪除文獻 #{source_id}（{row['title']}，擁有者 {owner_name} uid={owner_id}）")
    conn.close()
    # 260806b §8.3：物理刪檔即時執行，跟用戶自己刪除走同一份邏輯——不能後台軟刪
    # 完就以為結束了，原件還躺在磁碟上就是沒真的下架。
    us.delete_source_files(owner_id, source_id)
    flash("已刪除。", "info")
    return redirect(url_for("admin.sources"))


@bp.route("/audit-log")
@admin_required
def audit_log():
    """管理員操作審計：誰、何時、對誰、做了什麼（最近 200 筆，倒序）。

    只讀，沒有任何刪除/編輯入口——審計記錄能被管理員自己抹掉的話就不是審計了。
    （真要清理只能上伺服器直接動庫；這是刻意的摩擦。）"""
    conn = db.get_db()
    entries = db.list_admin_audit_log(conn, limit=200)
    conn.close()
    return render_template("admin_audit_log.html", entries=entries)
