"""SQLite 封裝：建表、連接、帳號 / 邀請碼讀寫。整個站的持久數據都在一個 .db 文件裡。"""
import sqlite3
import secrets
from datetime import datetime, timezone
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    email         TEXT,                      -- 2026-07-09 起註冊必填；舊帳號（早於此變更）可為 NULL
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    is_active     INTEGER NOT NULL DEFAULT 1,
    cohort        TEXT,                      -- 班級 / 屆別（由註冊所用邀請碼帶入；學者號為 NULL）
    full_access   INTEGER NOT NULL DEFAULT 0, -- 1=能看全部內容（憑有效邀請碼註冊者/管理員）；0=受限（僅公開板塊）
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    code       TEXT PRIMARY KEY,
    note       TEXT,
    created_at TEXT NOT NULL,
    used_by    INTEGER REFERENCES users(id) ON DELETE SET NULL, -- 首個兌換者（班級碼保留審計用；單用碼即唯一）
    used_at    TEXT,                          -- 最後一次兌換時間
    max_uses   INTEGER NOT NULL DEFAULT 1,   -- 可兌換次數；0 = 不限（班級碼）
    uses       INTEGER NOT NULL DEFAULT 0,   -- 已兌換次數
    expires_at TEXT,                          -- 過期時間（ISO，UTC）；NULL = 不過期
    cohort     TEXT                           -- 兌換此碼的用戶歸屬的班級 / 屆別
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
CREATE TABLE IF NOT EXISTS user_prefs (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    data    TEXT NOT NULL,                -- 顯示偏好 {script, trLang, …} 的 JSON blob（跨設備漫遊）
    updated INTEGER NOT NULL              -- 客戶端時間戳（ms），最後寫入勝
);
CREATE TABLE IF NOT EXISTS learn_data (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    data    TEXT NOT NULL,                -- 學生站進度 {kosa:[], done:[], week:N} 的 JSON blob
    updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS section_visibility (
    section_key TEXT PRIMARY KEY,          -- 板塊鍵（見 app/access.py SECTIONS）
    visibility  TEXT NOT NULL DEFAULT 'members', -- 'public'=所有登錄用戶 | 'members'=僅 full_access 用戶
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contact_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    username   TEXT NOT NULL,   -- 發帖時的用戶名快照，即使帳號後續改名/刪除也保留可讀記錄
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _columns(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def migrate(conn) -> None:
    """冪等增列遷移：既有服務器庫（舊 schema）在重啓時自動補齊班級碼 / cohort / 偏好列。
    新建庫的 SCHEMA 已含這些列，這裡的 ALTER 會被 _columns 守衛跳過。"""
    inv = _columns(conn, "invites")
    if "max_uses" not in inv:
        conn.execute("ALTER TABLE invites ADD COLUMN max_uses INTEGER NOT NULL DEFAULT 1")
    if "uses" not in inv:
        conn.execute("ALTER TABLE invites ADD COLUMN uses INTEGER NOT NULL DEFAULT 0")
    if "expires_at" not in inv:
        conn.execute("ALTER TABLE invites ADD COLUMN expires_at TEXT")
    if "cohort" not in inv:
        conn.execute("ALTER TABLE invites ADD COLUMN cohort TEXT")
    # 舊單用碼：曾由舊代碼標記 used_by 但未動 uses，回填 uses=1 令新可用性判斷一致
    conn.execute("UPDATE invites SET uses = 1 WHERE used_by IS NOT NULL AND uses = 0 AND max_uses = 1")
    usr = _columns(conn, "users")
    if "cohort" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN cohort TEXT")
    if "full_access" not in usr:
        # 新列默認 0；但**所有既有賬號一律 grandfather 成完整權限**——分級只作用於
        # 本功能上線後、無邀請碼自助註冊的新用戶，不追溯剝奪已有學生 / 學者 / 預發賬號。
        conn.execute("ALTER TABLE users ADD COLUMN full_access INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE users SET full_access = 1")
    if "email" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN email TEXT")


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
        migrate(conn)
    conn.close()


# ---- 用戶 ----
def get_user_by_name(conn, username):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def get_user_by_id(conn, uid):
    return conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def get_user_by_email(conn, email):
    return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def create_user(conn, username, password_hash, email=None, is_admin=0, cohort=None, full_access=0):
    cur = conn.execute(
        "INSERT INTO users (username, email, password_hash, is_admin, cohort, full_access, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (username, email, password_hash, is_admin, cohort, full_access, now()),
    )
    return cur.lastrowid


def count_users(conn) -> int:
    return conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]


# ---- 邀請碼 ----
def get_invite(conn, code):
    return conn.execute("SELECT * FROM invites WHERE code = ?", (code,)).fetchone()


def create_invite(conn, code, note=None, max_uses=1, expires_at=None, cohort=None):
    conn.execute(
        "INSERT INTO invites (code, note, created_at, max_uses, uses, expires_at, cohort)"
        " VALUES (?,?,?,?,0,?,?)",
        (code, note, now(), max_uses, expires_at, cohort),
    )


def invite_status(inv) -> str:
    """邀請碼可用性：'invalid' | 'expired' | 'exhausted' | 'ok'。
    max_uses=0 表示不限次數（班級碼）；uses>=max_uses 即用盡；expires_at 過期即失效。"""
    if inv is None:
        return "invalid"
    exp = inv["expires_at"]
    if exp:
        try:
            if datetime.now(timezone.utc) > datetime.fromisoformat(exp):
                return "expired"
        except ValueError:
            pass
    mu = inv["max_uses"] if inv["max_uses"] is not None else 1
    used = inv["uses"] or 0
    if mu != 0 and used >= mu:
        return "exhausted"
    return "ok"


def redeem_invite(conn, code, user_id):
    """原子兌換一次：uses+1、記最後兌換時間；used_by 保留首個兌換者（審計 / 單用碼即唯一）。
    WHERE 內重校名額（max_uses=0 不限，否則 uses<max_uses）防 TOCTOU 超額——並發註冊時
    SQLite 寫鎖串行化 + 此守衛保證超額的那次 rowcount=0。返回受影響行數（0=已用盡/碼不存在）。"""
    cur = conn.execute(
        "UPDATE invites SET uses = uses + 1, used_at = ?, used_by = COALESCE(used_by, ?)"
        " WHERE code = ? AND (max_uses = 0 OR uses < max_uses)",
        (now(), user_id, code),
    )
    return cur.rowcount


def list_invites(conn):
    return conn.execute("SELECT * FROM invites ORDER BY created_at DESC").fetchall()


# ---- 板塊可見性（內容分級：public=所有登錄用戶 / members=僅 full_access）----
def get_section_visibility(conn) -> dict:
    """返回 {section_key: 'public'|'members'}；只含管理員設過的板塊，其餘由調用方按默認補。"""
    return {r["section_key"]: r["visibility"]
            for r in conn.execute("SELECT section_key, visibility FROM section_visibility")}


def set_section_visibility(conn, section_key, visibility) -> None:
    if visibility not in ("public", "members"):
        raise ValueError("visibility must be 'public' or 'members'")
    conn.execute(
        """INSERT INTO section_visibility (section_key, visibility, updated_at)
           VALUES (?,?,?)
           ON CONFLICT(section_key) DO UPDATE SET
             visibility=excluded.visibility, updated_at=excluded.updated_at""",
        (section_key, visibility, now()),
    )


# ---- 管理員操作 ----
def list_users(conn):
    return conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()


def delete_user(conn, uid):
    # 先摘除邀請碼對該用戶的 used_by 引用：該 FK 無 ON DELETE（舊庫），直接刪會 IntegrityError。
    conn.execute("UPDATE invites SET used_by = NULL WHERE used_by = ?", (uid,))
    conn.execute("DELETE FROM users WHERE id = ?", (uid,))


def set_password(conn, uid, password_hash):
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, uid))


def toggle_active(conn, uid):
    conn.execute("UPDATE users SET is_active = 1 - is_active WHERE id = ?", (uid,))


def toggle_full_access(conn, uid):
    """切換用戶完整權限（完整 ⇄ 受限）。管理員本就恆為完整，此開關只對普通用戶有意義。"""
    conn.execute("UPDATE users SET full_access = 1 - full_access WHERE id = ?", (uid,))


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


# ---- 每用戶 JSON blob（顯示偏好 user_prefs / 學生站進度 learn_data）----
_BLOB_TABLES = {"user_prefs", "learn_data"}


def get_blob(conn, table, uid):
    """返回該用戶的 blob row（data,updated）或 None。table 限內部固定值，非用戶輸入。"""
    assert table in _BLOB_TABLES
    return conn.execute(
        f"SELECT data, updated FROM {table} WHERE user_id = ?", (uid,)
    ).fetchone()


def upsert_blob(conn, table, uid, blob, updated):
    assert table in _BLOB_TABLES
    conn.execute(
        f"INSERT INTO {table} (user_id, data, updated) VALUES (?,?,?)"
        f" ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
        (uid, blob, int(updated or 0)),
    )


# ---- 聯絡 / 問題回報留言板 ----
def create_contact_message(conn, user_id, username, body):
    conn.execute(
        "INSERT INTO contact_messages (user_id, username, body, created_at) VALUES (?,?,?,?)",
        (user_id, username, body, now()),
    )


def list_contact_messages(conn, limit=300):
    return conn.execute(
        "SELECT * FROM contact_messages ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
