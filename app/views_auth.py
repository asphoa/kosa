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
from .ratelimit import client_ip

bp = Blueprint("auth", __name__)

# 260807 安全審查 S3：登入時間側信道防護。固定的一份 scrypt 雜湊（跟真實帳號的
# 雜湊同一套成本參數 N/R/P，見 auth.py），純粹用來在「帳號不存在」時也跑一次
# 等成本的驗證——不對應任何真實密碼，本身洩漏也無意義。
#
# ⚠ 事故：login() 原本是 `user and user["is_active"] and verify_password(...)`，
# 短路求值使得帳號不存在時完全不跑 scrypt（成本明顯的雜湊函式）。實測：存在的
# 用戶名＋錯誤密碼中位 22.2ms，不存在的用戶名中位 1.1ms，20 倍差距、零重疊樣本，
# 可穩定拿來離線枚舉有效帳號——回應文案本身其實完全一致，純粹是耗時洩的密。
_DUMMY_PASSWORD_HASH = ("scrypt$16384$8$1"
                        "$da804f2934c180299c42e30c76f48af6"
                        "$b998dd9dd534eef9028e201943655cbe34874ff901d086c2417d01089cfd81c5")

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

# 260807 安全審查 S7：密碼規則原本只驗長度 ≥8，`12345678` 這種能直接通過。
# 配合 S3 修復前的帳號枚舉側信道，等於「猜帳號＋猜密碼」被壓縮成只需猜密碼。
# 提到 12 位＋一份離線常見密碼黑名單（不呼叫外部 API，純本地比對）。刻意不加
# 大小寫/符號的強制組合規則——那類規則實證上會把使用者推向更容易被猜的模式
# （如 Password1!），對防禦沒有實質幫助。
_MIN_PASSWORD_LEN = 12
_COMMON_PASSWORDS = frozenset({
    "password", "password1", "password123", "123456789", "1234567890",
    "12345678901", "123456789012", "qwertyuiop", "qwerty123", "letmein123",
    "welcome123", "admin1234", "iloveyou1", "sunshine1", "princess1",
    "football1", "baseball1", "dragon123", "monkey123", "abc123456",
    "trustno1x", "superman1", "1qaz2wsx3e", "zaq1zaq123", "changeme1",
    "passw0rd1", "p@ssw0rd12", "letmein1234", "sanskrit123", "wearemodern",
})


def _is_common_password(pw: str) -> bool:
    return pw.lower() in _COMMON_PASSWORDS


## 260807：本檔案原本自己的 _client_ip() 已刪除，改用 ratelimit.client_ip()——
## 兩份手工解析 X-Forwarded-For 的實作取值方向還不一樣（這裡取末元素、
## ratelimit.py 原本取首元素），是 260807 安全審查 S6 抓到的問題之一，
## 詳細事故記錄見 ratelimit.client_ip() 的 docstring。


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
        ip = client_ip()
        if _over_limit(f"login:{ip}"):
            flash(t("err_bad_credentials"), "error")
            return render_template("login.html")
        conn = db.get_db()
        user = db.get_user_by_name(conn, username)
        conn.close()
        # 帳號存在才驗真實雜湊，不存在則驗證那份固定的假雜湊（見上面 _DUMMY_PASSWORD_HASH
        # 的說明）——兩條路徑都跑一次等成本的 scrypt，耗時不再洩露帳號是否存在。
        if user and user["is_active"]:
            password_ok = auth.verify_password(password, user["password_hash"])
        else:
            auth.verify_password(password, _DUMMY_PASSWORD_HASH)
            password_ok = False
        if password_ok:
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
            #
            # ⚠ 260807 安全審查 S9 補強：下面 nxt[1:2] 只看第 2 個字元，
            # `/\t//evil.com`（Tab 開頭）能通過這條檢查（第 2 字元是 Tab，不是
            # `/` 或 `\`），沒被判為協議相對 URL。目前沒出事純粹是運氣——組 Location
            # 標頭時 Werkzeug 會把控制字元剝掉，`/\t//evil.com` 變成同源的
            # `/evil.com`；但這道防線不在我們自己手上，Werkzeug 換版本／換 WSGI 層
            # 行為就可能不再兜底。這裡先把控制字元（Tab/CR/LF 等）擋在最前面，
            # 不依賴下游替我們清理；含 CR/LF 的變體先前甚至會觸發未處理的 500，
            # 現在統一收斂成正常回退首頁。
            if any(ord(c) < 0x20 or ord(c) == 0x7f for c in nxt):
                nxt = url_for("main.dashboard")
            elif not nxt.startswith("/") or nxt[1:2] in ("/", "\\"):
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
        if honeypot or not _rate_ok(client_ip()):
            conn.close()
            flash(t("err_reg_unavailable"), "error")
            return render_template("register.html", first_user=first_user)

        error = None
        if not auth.valid_username(username):
            error = t("err_username_format")
        elif not auth.valid_email(email):
            error = t("err_email_format")
        elif len(password) < _MIN_PASSWORD_LEN:
            error = t("err_password_short")
        elif _is_common_password(password):
            error = t("err_password_common")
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
            # ⚠ 260807 安全審查 S4，記錄為**已知、未程式修復**的殘餘風險：這句
            # 明確回報「該電郵已被註冊」，構成查證「某個特定 email 是不是本站
            # 用戶」的預言機。用戶名衝突（上面那句）report 判定可以維持現狀
            # （開放註冊站點的常見取捨）；電郵這個相對麻煩，因為它讓外人能核對
            # 一個特定信箱的持有人是不是這裡的學生。
            # 真正的修法（report 的建議）是把「這個信箱是否已被使用」的判斷推到
            # 郵件驗證環節——不管信箱有沒有被註冊過，一律回「請查收信箱完成驗證」
            # 這類不區分的訊息，實際差異只有本人收不收得到信才看得出來。這需要
            # 這個站目前沒有的東西：發信能力＋驗證 token 流程，是一個獨立的功能
            # 需求，不是這輪安全修復的合理範圍（本輪其餘項目都是"改邏輯"，這項
            # 是"加基礎設施"，量級不一樣）。光把這句文案換成跟用戶名衝突同一句
            # 也治標不治本——固定一個確定不存在的用戶名、只改動信箱，能不能拿到
            # 「已存在」的回應，本身就還是那個信號，不管文字寫什麼。
            # 先如實記錄，留給你決定要不要另外排一個「郵箱驗證註冊流程」的任務。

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
