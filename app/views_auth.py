"""註冊 / 登錄 / 登出。

註冊開放自助（2026-07-09 起改為電郵註冊，不再用邀請碼）。

⚠ 2026-08-01 安全修復：本文件曾對每個自助註冊者寫死 `full_access=1`
（外加「首個註冊者自動成為管理員」）。站點開放註冊、無郵箱驗證，等於任何陌生人
10 秒就能拿到與站長相同的完整存取權。**現在註冊一律不寫任何權限位**——新帳號
就是 student。站務權限（admin）改由 app/roles.py 按 creator 帳號名＋KOSA_ADMINS
白名單按需計算。開放註冊本身按用戶要求保留不變。
（2026-08-04 起 users.is_admin 也重新生效了——但唯一寫入路徑是後台
@creator_required 的任免路由，見 roles.py 頂部；**註冊路徑對兩個權限位
一律顯式寫 0 的紅線不變**，且從同日起連「白名單身份」都不許註冊，見下。）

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

# ---- 註冊／登入防濫用（進程內，夠用；waitress 單進程多線程，用鎖護 dict）----
_REG_LOCK = threading.Lock()
_REG_HITS: dict[str, list[float]] = {}   # "reg:<ip>" / "login:<ip>" -> 最近嘗試時間戳
_REG_WINDOW = 600      # 統計窗口（秒）＝10 分鐘
_REG_MAX = 60          # 每 key 每窗口最多嘗試數；60 遠超一個班的量，只擋機器人洪水


def _client_ip() -> str:
    """取真實客戶端 IP。

    ⚠ 2026-08-04 安全體檢修復：原實現取 X-Forwarded-For **首**元素。Caddy 反代
    是把真客戶端 IP **追加**在該頭末尾——首元素是客戶端自己隨手放進請求頭的、
    任意可偽造的字串，攻擊者每個請求換一個假 IP 即可讓每 IP 限流形同虛設。
    取**最後一跳**（Caddy 追加的那個）才是反代實際看到的對端地址；
    本地直連無此頭，照舊回退 remote_addr。
    """
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[-1].strip()
    return request.remote_addr or "?"


def _over_limit(key: str) -> bool:
    """只查不記：該 key 是否已超限。與 _record_hit 拆開，是為了讓登入限流可以
    「只數失敗」——成功登入不記帳，全班同一 NAT 正常上課永遠不會撞限。"""
    now = time.time()
    with _REG_LOCK:
        hits = [ts for ts in _REG_HITS.get(key, []) if now - ts < _REG_WINDOW]
        _REG_HITS[key] = hits
        return len(hits) >= _REG_MAX


def _record_hit(key: str) -> None:
    with _REG_LOCK:
        _REG_HITS.setdefault(key, []).append(time.time())


def _rate_ok(ip: str) -> bool:
    """註冊用：查＋記一步到位（註冊每次嘗試都記，不分成敗——原語義不變）。"""
    key = f"reg:{ip}"
    if _over_limit(key):
        return False
    _record_hit(key)
    return True


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        # 2026-08-04 安全體檢：登入原本**沒有任何**暴力破解防護（限流只掛在註冊上），
        # 對着 /login 無限次試密碼是通的。復用註冊的限流器、但**只記失敗**：
        # 成功登入不記帳，全班共用校園 NAT 同時上課不受影響；只有失敗流水
        # （猜密碼的形狀）會在 10 分鐘窗口內積滿 60 次然後被擋。
        # 超限時回的仍是通用錯誤文案，不向攻擊者確認「是限流擋的你」。
        ip = _client_ip()
        if _over_limit(f"login:{ip}"):
            flash(t("err_bad_credentials"), "error")
            return render_template("login.html")
        conn = db.get_db()
        user = db.get_user_by_name(conn, username)
        conn.close()
        if user and user["is_active"] and auth.verify_password(password, user["password_hash"]):
            # 登入追蹤：最後登入時間＋累計次數。只記成功，且刻意另開一條連接——
            # 上面讀完就 close 了，密碼雜湊驗證（慢）不該一路佔着資料庫連接。
            _c = db.get_db()
            with _c:
                db.record_login(_c, user["id"])
            _c.close()
            session.clear()
            session["uid"] = user["id"]
            nxt = request.args.get("next") or url_for("main.dashboard")
            # 只接受站內**相對**路徑。單判 startswith("/") 攔不住 "//evil.com"——
            # 那是「協議相對 URL」，瀏覽器會照當前協議跳去外站（開放重定向，
            # 可用於釣魚：登錄鏈接看着是本站的，登完卻落在仿冒頁上）。
            # "/\..." 在部分瀏覽器同樣被規範化成外站，一併攔。260804 安全體檢修復。
            if not nxt.startswith("/") or nxt[1:2] in ("/", "\\"):
                nxt = url_for("main.dashboard")
            return redirect(nxt)
        _record_hit(f"login:{ip}")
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
        # ⚠ 2026-08-04 安全體檢：不得註冊「白名單身份」。roles.is_admin() 按
        # username **或 email** 比對 KOSA_ADMINS，而註冊既開放又不驗證郵箱所有權——
        # 若名單裏的身份先於本人註冊寫進了 env（例如站長先加了老師的郵箱、老師還沒
        # 來註冊），任何陌生人搶注該 username/email 即**直接成為 admin**。creator
        # username 同理（空庫上搶注 KOSA_CREATOR 即成為 creator；僅空庫首帳號豁免，
        # 那正是 creator 自己 bootstrap 的路）。一律回「已被使用」，不泄露真實原因。
        # 運維面注意：這意味着「先進白名單、後註冊」的順序行不通了——請讓對方先
        # 註冊好帳號，再由 creator 在後台任命（或再寫進 env）。
        elif ((username.lower() == config.CREATOR_USERNAME and not first_user)
              or username.lower() in config.ADMIN_WHITELIST):
            error = t("err_username_taken")
        elif email.lower() in config.ADMIN_WHITELIST:
            error = t("err_email_taken")
        elif db.get_user_by_name(conn, username):
            error = t("err_username_taken")
        elif db.get_user_by_email(conn, email):
            error = t("err_email_taken")

        if error:
            conn.close()
            flash(error, "error")
            return render_template("register.html", first_user=first_user)

        # 新帳號一律 student：不寫 is_admin、不寫 full_access（顯式傳 0，別依賴默認）。
        # ⚠ 這兩個 0 在 2026-08-03／08-04 之後都是**承重**的，不是裝飾——
        # full_access 決定看不看得到在版權內容，is_admin 決定進不進得了後台。
        # 要提站務權限：creator 在後台任免（或改 kosa.env 的 KOSA_ADMINS 並重啓）；
        # 要提內容權限：後台由管理員逐一授予。註冊路徑永遠一個位都不提。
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
