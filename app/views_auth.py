"""註冊 / 登錄 / 登出。

註冊開放自助（2026-07-09 起改為電郵註冊，不再用邀請碼）。

⚠ 2026-08-01 安全修復：本文件曾對每個自助註冊者寫死 `full_access=1`
（外加「首個註冊者自動成為管理員」）。站點開放註冊、無郵箱驗證，等於任何陌生人
10 秒就能拿到與站長相同的完整存取權。**現在註冊一律不寫任何權限位**——新帳號
就是 student。站務權限（admin）改由 app/roles.py 按 creator 帳號名＋CORPUS_ADMINS
白名單按需計算，users.is_admin 那一列對授權永久無效，寫什麼都不提權。
開放註冊本身按用戶要求保留不變。

⚠ 2026-08-03 起 `users.full_access` 重新有效了（管理員在後台逐一授予的**內容**
權限，見 app/roles.py 頂部）。**本文件因此是紅線**：註冊路徑必須永遠顯式寫
`full_access=0`。當年的漏洞就是這一行寫成了 1；那個洞的形狀不是「有這一列」，
而是「一條匿名路徑能寫這一列」。誰要在註冊流程裏碰這個參數，先讀 roles.py。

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

# 新帳號註冊成功後自動寫入的第一封站內信。純站方自訂文案（非 i18n key），
# 站長要改文字直接改這兩個常量即可，不用碰 i18n.py。
_WELCOME_SUBJECT = "歡迎 · Welcome · ยินดีต้อนรับ"
_WELCOME_BODY = (
    "歡迎加入 kośa!有任何問題,可以在「聯絡/回報」留言板告訴我。\n\n"
    "Welcome to kośa! If you run into any issues, feel free to leave a note on the Contact board.\n\n"
    "ยินดีต้อนรับสู่ kośa! หากมีปัญหาใดๆ สามารถแจ้งได้ที่กระดานข้อความ Contact"
)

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

        # 新帳號一律 student：不寫 is_admin、不寫 full_access（顯式傳 0，別依賴默認）。
        # ⚠ full_access=0 這個參數在 2026-08-03 之後是**承重**的，不是裝飾——
        # 它現在真的決定看不看得到在版權內容。要提站務權限只有一條路：改 corpus.env
        # 的 CORPUS_ADMINS 並重啓；要提內容權限只有一條路：後台由管理員逐一授予。
        uid = db.create_user(conn, username, auth.hash_password(password), email=email,
                             is_admin=0, full_access=0)
        db.create_message(conn, uid, _WELCOME_SUBJECT, _WELCOME_BODY)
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
