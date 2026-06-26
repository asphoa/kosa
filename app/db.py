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
CREATE TABLE IF NOT EXISTS srs_data (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    data    TEXT NOT NULL,                -- 生詞本+FSRS卡片+復習日誌 的 JSON blob
    updated INTEGER NOT NULL              -- 客戶端時間戳（ms），最後寫入勝
);
CREATE TABLE IF NOT EXISTS drill_data (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    data    TEXT NOT NULL,                -- 詞形操練 FSRS 卡片+日誌 的 JSON blob（與 srs_data 隔離）
    updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS loanword_reviews (
    thai           TEXT PRIMARY KEY,
    decision       TEXT NOT NULL,        -- 'approved' | 'edited' | 'flagged'
    corrected_iast TEXT,                 -- 最終 IAST（approved 即原值，edited 為修改值）
    note           TEXT,
    reviewer       TEXT,
    updated_at     TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    # 賬號庫的目錄（CORPUS_DB 可覆蓋路徑）；不假設一定在 app/data 下，
    # 以便生產環境把賬號庫放到獨立的可寫目錄、保持 app 目錄只讀。
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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


# ---- 泰-梵借詞人工校對 ----
def upsert_loanword_review(conn, thai, decision, corrected_iast, note, reviewer):
    conn.execute(
        """INSERT INTO loanword_reviews (thai, decision, corrected_iast, note, reviewer, updated_at)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(thai) DO UPDATE SET
             decision=excluded.decision, corrected_iast=excluded.corrected_iast,
             note=excluded.note, reviewer=excluded.reviewer, updated_at=excluded.updated_at""",
        (thai, decision, corrected_iast, note, reviewer, now()),
    )


def get_loanword_reviews(conn):
    """返回 dict: thai -> row。"""
    rows = conn.execute("SELECT * FROM loanword_reviews").fetchall()
    return {r["thai"]: r for r in rows}


def count_loanword_reviews(conn):
    return conn.execute("SELECT COUNT(*) AS c FROM loanword_reviews").fetchone()["c"]


def list_loanword_reviews(conn):
    return conn.execute(
        "SELECT * FROM loanword_reviews ORDER BY updated_at DESC"
    ).fetchall()
