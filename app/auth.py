"""帳號邏輯：密碼哈希（標准庫 scrypt，無第三方二進制依賴）、註冊、登錄校驗、登錄保護裝飾器。"""
import hashlib
import hmac
import secrets
import functools
from flask import session, redirect, url_for, request, g, abort
from . import db

# scrypt 參數（CPU/內存成本）。格式：scrypt$N$r$p$salt_hex$key_hex
_N, _R, _P, _DKLEN = 2 ** 14, 8, 1, 32

# 260807 安全審查 S7：密碼規則，唯一權威定義放這裡——註冊（views_auth.py）跟
# 管理員重置密碼（views_admin.py）原本各自寫了一個長度門檻，還不一樣（8 vs
# 沒改前的 8，改完後這裡才統一成 12）。兩處都改成 import 這裡，不要各自維護
# 一份會走鐘的規則，這正是這次審查另外抓到的 make_students.py 密碼雜湊重複
# 實作同一個形狀的錯（兩份實作，一份忘了同步，於是悄悄不一致）。
MIN_PASSWORD_LEN = 12
_COMMON_PASSWORDS = frozenset({
    "password", "password1", "password123", "123456789", "1234567890",
    "12345678901", "123456789012", "qwertyuiop", "qwerty123", "letmein123",
    "welcome123", "admin1234", "iloveyou1", "sunshine1", "princess1",
    "football1", "baseball1", "dragon123", "monkey123", "abc123456",
    "trustno1x", "superman1", "1qaz2wsx3e", "zaq1zaq123", "changeme1",
    "passw0rd1", "p@ssw0rd12", "letmein1234", "sanskrit123", "wearemodern",
})


def is_common_password(pw: str) -> bool:
    return pw.lower() in _COMMON_PASSWORDS


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_hex, key_hex = stored.split("$")
        if algo != "scrypt":
            return False
        key = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=len(bytes.fromhex(key_hex)),
        )
        return hmac.compare_digest(key, bytes.fromhex(key_hex))
    except (ValueError, TypeError):
        return False


# 用戶名規則：3-32 位，字母數字下劃線連字符
def valid_username(name: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{3,32}", name or ""))


# 電郵格式：輕量校驗（不查 MX/送測試信），夠擋明顯打字錯誤即可
def valid_email(addr: str) -> bool:
    import re
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", (addr or "").strip()))


def load_current_user():
    """每次請求前調用，把當前用戶放進 g.user（未登錄為 None）。

    ⚠ 260807 安全審查：加一道 session_epoch 比對。改密碼／被管理員重置密碼時
    db.set_password() 會把這個值 +1；這裡若跟 session 裡登入當下記下的那份不
    符，就當作未登入——這樣「重置密碼」才真的能把已經竊得 cookie 的人踢出去，
    不然光靠 session.clear() 換一張新 cookie，舊那張在 Flask 眼裡依然簽名有效，
    能一路用到到期（本站未設 PERMANENT_SESSION_LIFETIME 時是 Flask 預設 31 天）。
    """
    g.user = None
    uid = session.get("uid")
    if uid is not None:
        conn = db.get_db()
        row = db.get_user_by_id(conn, uid)
        conn.close()
        if row and row["is_active"] and session.get("epoch") == row["session_epoch"]:
            g.user = row


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


# admin 判定的權威實現在 roles.py（creator + KOSA_ADMINS 白名單，不讀資料庫欄位）。
# 這裏只作轉出口，讓既有的 `from .auth import admin_required` 無需改動。
# ⚠ 舊實現是 `if not g.user["is_admin"]: abort(403)`——讀資料庫旗標，正是這次
#   漏洞的同一形狀；不要改回去。
from .roles import admin_required  # noqa: E402,F401  (re-export)
