"""帳號邏輯：密碼哈希（標准庫 scrypt，無第三方二進制依賴）、註冊、登錄校驗、登錄保護裝飾器。"""
import hashlib
import hmac
import secrets
import functools
from flask import session, redirect, url_for, request, g, abort
from . import db

# scrypt 參數（CPU/內存成本）。格式：scrypt$N$r$p$salt_hex$key_hex
_N, _R, _P, _DKLEN = 2 ** 14, 8, 1, 32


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
    """每次請求前調用，把當前用戶放進 g.user（未登錄為 None）。"""
    g.user = None
    uid = session.get("uid")
    if uid is not None:
        conn = db.get_db()
        row = db.get_user_by_id(conn, uid)
        conn.close()
        if row and row["is_active"]:
            g.user = row


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


# admin 判定的權威實現在 roles.py（creator + CORPUS_ADMINS 白名單，不讀資料庫欄位）。
# 這裏只作轉出口，讓既有的 `from .auth import admin_required` 無需改動。
# ⚠ 舊實現是 `if not g.user["is_admin"]: abort(403)`——讀資料庫旗標，正是這次
#   漏洞的同一形狀；不要改回去。
from .roles import admin_required  # noqa: E402,F401  (re-export)
