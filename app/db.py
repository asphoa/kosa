"""SQLite 封裝：建表、連接、帳號 / 邀請碼讀寫。整個站的持久數據都在一個 .db 文件裡。"""
import sqlite3
import secrets
from datetime import datetime, timezone
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code       TEXT PRIMARY KEY,
    note       TEXT,
    created_at TEXT NOT NULL,
    used_by    INTEGER REFERENCES users(id),
    used_at    TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = get_db()
    with conn:
        conn.executescript(SCHEMA)
    conn.close()


# ---- 用戶 ----
def get_user_by_name(conn, username):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def get_user_by_id(conn, uid):
    return conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def create_user(conn, username, password_hash, is_admin=0):
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?,?,?,?)",
        (username, password_hash, is_admin, now()),
    )
    return cur.lastrowid


def count_users(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]


# ---- 邀請碼 ----
def get_invite(conn, code):
    return conn.execute("SELECT * FROM invites WHERE code = ?", (code,)).fetchone()


def create_invite(conn, code, note=None):
    conn.execute(
        "INSERT INTO invites (code, note, created_at) VALUES (?,?,?)",
        (code, note, now()),
    )


def redeem_invite(conn, code, user_id):
    conn.execute(
        "UPDATE invites SET used_by = ?, used_at = ? WHERE code = ?",
        (user_id, now(), code),
    )


def list_invites(conn):
    return conn.execute("SELECT * FROM invites ORDER BY created_at DESC").fetchall()


# ---- 管理員操作 ----
def list_users(conn):
    return conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()


def delete_user(conn, uid):
    conn.execute("DELETE FROM users WHERE id = ?", (uid,))


def set_password(conn, uid, password_hash):
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, uid))


def toggle_active(conn, uid):
    conn.execute("UPDATE users SET is_active = 1 - is_active WHERE id = ?", (uid,))


def revoke_invite(conn, code):
    conn.execute("DELETE FROM invites WHERE code = ? AND used_by IS NULL", (code,))


_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gen_invite_code() -> str:
    return "-".join(
        "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(4))
        for _ in range(3)
    )
