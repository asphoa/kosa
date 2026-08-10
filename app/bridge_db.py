# -*- coding: utf-8 -*-
"""kosa ⇄ codex agent 橋接的獨立資料庫（260811 Phase 3 T3.1）—— `agent_tasks`／
`agent_worker_status`／`workers` 三張表唯一的**權威資料庫**。連線/建表慣例照抄
`app/discussions.py`（獨立 SQLite 檔案、WAL、busy_timeout，建表/遷移只在
`create_app()` 啓動時跑一次）。

⚠ 260811 踏查更正（跟原始任務書的假設不同，見遷移腳本
`scripts/migrate_agent_tasks_to_bridge.py` 頂部同一份說明）：這兩張表 260811
之前其實一直活在 **`kosa.db`**（帳號庫，見 `app/db.py` 的 SCHEMA），不是
`discussions.db`。260809 加的 `owner_user_id`/`thread_id`/`participant_id`
三個圓桌 linkage 欄位本身就是證據——那些欄位跨庫指向 `discussions.db`，
若這兩張表本身就在 `discussions.db` 裡，這幾個「跨庫指標」欄位就沒有意義。
本檔案把它們從 kosa.db 遷出，成為第三個獨立 SQLite 檔案，跟 kosa.db／
discussions.db／ai_cache 的既有三方分工並列，理由同樣是：不同的並發寫入
密度、不同的備份節奏，也讓「橋接子系統」的資料邊界跟代碼邊界對齊——
`app/agent_tasks.py` 是這三張表**唯一**的寫入路徑（見該檔案頂部）。

⚠ 只放 schema／連線，**不放業務邏輯**：跟 `app/discussions.py`（schema＋連線＋
全部 CRUD 都在同一檔案）的形狀不同，這裡刻意比照 `app/db.py`（kosa.db 的
schema／連線）＋`app/agent_tasks.py`（kosa.db 底下這幾張表的業務邏輯，獨立
成檔）的既有分工——agent_tasks.py 已經是這幾張表的權威實現、文件齊全、
呼叫端都認它，搬資料庫檔案不代表要跟著搬動或複製那份邏輯，只改它連的是
哪個檔案。"""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config

DATA_DIR = config.DB_PATH.parent
DB_PATH = Path(os.environ.get("KOSA_BRIDGE_DB", str(DATA_DIR / "bridge.db")))

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id     TEXT UNIQUE NOT NULL,        -- secrets.token_urlsafe(16)，對外只用這個，不外露自增 id
    created_by    TEXT NOT NULL,               -- 建立者 username（審計用）
    task_type     TEXT NOT NULL CHECK(task_type IN ('translate','discuss')),
    -- 上限 600000——圓桌 transcript 理論最壞情況（F2範圍context 24萬字元 +
    -- 24則歷史×16000字元 + system prompt）約62.7萬，見 roundtable.flatten_for_local()
    -- （260811 T3.4 由 flatten_for_codex 一般化重命名，文字內容不變）。
    -- 應用層另有 500000 字元的軟閘門（回 413 人話錯誤），這個 CHECK 只是最後
    -- 一道防線，不該是使用者真的會撞到的那道。
    prompt        TEXT NOT NULL CHECK(length(prompt) BETWEEN 1 AND 600000),

    -- 260811 T3.1 新增：預備多工具（T3.4），今天恆為 'codex'——唯一存在的橋接
    -- 工具。不設 CHECK 約束限制值域，免得 T3.4 加新工具時又要一次表重建遷移。
    tool            TEXT NOT NULL DEFAULT 'codex',
    -- 260811 T3.1：從可為 NULL 收緊成 NOT NULL——這一欄 260809 就已存在（圓桌
    -- linkage 用），但只有 origin='roundtable' 的行會填；origin='admin' 的行
    -- 過去恆為 NULL。T3.1 遷移時把既有 NULL 行回填成 creator user id（見遷移
    -- 腳本），此後任何新建任務都必須帶上真正的建立者 id——這是 T3.2
    -- claim_next() 安全邊界的地基：worker 鑑權解出 owner_user_id 後，只能
    -- 領取同一個 owner_user_id 的任務，不然多使用者之間任務會互相串。
    owner_user_id   INTEGER NOT NULL,

    -- origin='admin'      → /admin/agent 管理頁建的，無 linkage（thread/participant 為 NULL）
    -- origin='roundtable' → 圓桌席位點名建的，必須帶齊 thread_id/participant_id
    origin          TEXT NOT NULL DEFAULT 'admin' CHECK(origin IN ('admin','roundtable')),
    -- ⚠ thread_id / participant_id 指向 discussions.db（獨立 SQLite 檔案），跨檔案
    -- 無法建外鍵，孤兒引用（例如線程已被刪除）由應用層容忍處理，不是資料庫保證。
    thread_id       INTEGER,
    participant_id  INTEGER,
    delivered_at    TEXT,        -- 定案（寫回 discussions.db）的冪等鎖；NULL=尚未定案

    status        TEXT NOT NULL DEFAULT 'pending' CHECK(status IN (
                      'pending','running','done','cancelled',
                      'error_timeout',   -- worker 端硬殺 / VPS 端 lease 過期回收
                      'error_auth',      -- codex OAuth 失效，需要人工重新登入
                      'error_crash',     -- codex 非零退出（非 auth、非逾時）
                      'error_oversize',  -- 結果超過上限，未回傳
                      'error_blocked'    -- 輸出命中敏感字串規則，刻意不回傳
                  )),

    -- ── lease / attempt：拒收遲到結果的唯一機制 ──
    attempt          INTEGER NOT NULL DEFAULT 0,  -- 每次被 claim +1
    lease_token      TEXT,                        -- 每次 claim 重新生成；回傳結果必須攜帶且相符
    lease_expires_at TEXT,                         -- ISO UTC；過期即可被回收

    -- ── 產出與失敗（互斥，見底部 CHECK）──
    result         TEXT,        -- 僅 status='done' 時可為非 NULL
    failure_kind   TEXT,        -- 與 status 的 error_* 對應的機讀短碼
    failure_detail TEXT,        -- 給人看的診斷（stderr 末 2000 字 / 命中的規則名）

    -- ── provenance（管線設計原則：無 provenance 的單元在任何下游閘門都算失敗）──
    engine           TEXT,      -- 'codex-cli'
    engine_version   TEXT,      -- `codex --version` 實測值
    model            TEXT,      -- codex 實際回報的 model
    reasoning_effort TEXT,
    sandbox_mode     TEXT,
    config_hash      TEXT,      -- worker 對「完整 argv+env 白名單」算的 sha256 前 16 碼
    exit_code        INTEGER,
    duration_ms      INTEGER,
    result_bytes     INTEGER,

    created_at   TEXT NOT NULL,
    claimed_at   TEXT,
    completed_at TEXT,

    -- ══ 硬約束：降級內容偽裝成成功，在 schema 層就寫不進去 ══
    CHECK (status != 'done' OR (result IS NOT NULL AND engine IS NOT NULL AND exit_code = 0)),
    CHECK (status = 'done' OR result IS NULL),
    CHECK (status NOT LIKE 'error!_%' ESCAPE '!' OR failure_kind IS NOT NULL),
    -- 圓桌任務沒有 linkage 就是不可定案的孤兒，schema 層直接寫不進去
    CHECK (origin = 'admin' OR (thread_id IS NOT NULL AND participant_id IS NOT NULL)),
    -- 未終結的任務不可能已定案
    CHECK (delivered_at IS NULL OR status NOT IN ('pending','running'))
);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_pending
    ON agent_tasks(status, id) WHERE status = 'pending';
-- 260811 T3.2 新增：claim_next() 現在 WHERE owner_user_id=? AND status='pending'
-- ORDER BY id LIMIT 1——這是那個查詢真正吃得到的索引；上面舊的
-- idx_agent_tasks_pending 仍保留給 queue_ahead() 的系統級掃描用（見
-- app/agent_tasks.py queue_ahead() 的已知限制註解）。
CREATE INDEX IF NOT EXISTS idx_agent_tasks_pending_owner
    ON agent_tasks(owner_user_id, status, id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_agent_tasks_created ON agent_tasks(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_undelivered
    ON agent_tasks(thread_id, id)
    WHERE origin = 'roundtable' AND delivered_at IS NULL;
-- partial UNIQUE index：同一 thread_id 同一時間只能有一筆「圓桌來源、未定案、
-- 未終結」的任務——擋住 _codex_inflight_block() 先查後寫的競態視窗（見
-- app/views_roundtable.py api_call_local 接住 IntegrityError 轉 409 那段）。
CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_tasks_one_inflight_per_thread
    ON agent_tasks(thread_id)
    WHERE origin = 'roundtable' AND delivered_at IS NULL
      AND status IN ('pending','running');

CREATE TABLE IF NOT EXISTS agent_worker_status (
    id              INTEGER PRIMARY KEY CHECK(id = 1),  -- 單行表（260811 前遺留的全域心跳，
                                                          -- T3.2 之後與 workers 表並存，見該表
                                                          -- 註解與 app/agent_tasks.py 對應函式）
    last_seen_at    TEXT NOT NULL,        -- 每次 poll 更新（有無任務都更新，兼作心跳）
    worker_host     TEXT,
    worker_version  TEXT,
    codex_version   TEXT,
    auth_ok         INTEGER NOT NULL DEFAULT 1,  -- 0 = `codex login status` 失敗，需人工登入
    auth_checked_at TEXT,
    quota_used_today INTEGER NOT NULL DEFAULT 0, -- worker 本地賬本回報值
    stale_results   INTEGER NOT NULL DEFAULT 0,  -- 累計被 lease 拒收的遲到結果數
    note            TEXT
);

-- 260811 T3.2 新增：per-user worker 身分＋token，取代單一共享的 KOSA_BRIDGE_TOKEN
-- （見 app/config.py 對該環境變量退役的說明、app/views_bridge_workers.py、
-- app/views_agent_bridge.py 的鑑權重寫）。
CREATE TABLE IF NOT EXISTS workers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id    INTEGER NOT NULL,           -- kosa.db users.id
    name             TEXT NOT NULL,
    -- sha256(token) 的 hex 摘要；明文只在建立當下的那一次 API 回應裡出現，
    -- 資料庫從不存明文——跟密碼儲存同一個道理，見 app/agent_tasks.py
    -- create_worker() 的說明。
    token_hash       TEXT NOT NULL UNIQUE,
    -- 260811 T3.1/T3.2 只把這一欄的位置留好、給個安全預設值——實際的
    -- 能力廣播／版本協商邏輯是 T3.4 的工作，這裡不提前實作。
    protocol_version INTEGER NOT NULL DEFAULT 1,
    last_seen_at     TEXT,
    revoked_at       TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workers_owner ON workers(owner_user_id);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn() -> sqlite3.Connection:
    """只開連接、設 PRAGMA，**不建表也不遷移**——跟 discussions.py 的
    get_conn() 同一條既定分工，理由同樣是避免每個請求都對 sqlite_master
    重跑一輪 CREATE TABLE IF NOT EXISTS／PRAGMA table_info。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _columns(conn, table) -> set:
    """PRAGMA table_info 包出來的欄位名集合——跟 app/db.py 的同名 helper 同一
    慣例，guarded ALTER 前先查有沒有這一欄，新建庫的 SCHEMA 若已含這一欄，
    ALTER 會被這個檢查跳過（SQLite 對已存在的欄位重跑 ALTER TABLE ADD COLUMN
    會直接報錯，不是 no-op，這個守衛不是防呆姿態，是真的必要）。"""
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn) -> None:
    """260811 T3.1／T3.2 時這裡還是空的——bridge.db 當時是全新資料庫，SCHEMA
    已含彼時的全部欄位。T3.4 起第一次真的用上這個函式：`workers.tools_json`
    是在 bridge.db 已經上線、有真實 worker 行資料**之後**才新增的一欄，不能
    再靠改 SCHEMA 字串生效（`CREATE TABLE IF NOT EXISTS` 對既有表是 no-op），
    照 db.py／discussions.py 的既定分工，新欄位一律走這裡的 guarded ALTER。"""
    cols = _columns(conn, "workers")
    if "tools_json" not in cols:
        # 260811 T3.4：worker 回報的工具清單（JSON 陣列），取代舊版「恆一顆
        # codex」的隱含假設——見 app/agent_tasks.py update_worker_capabilities()
        # 與 app/views_agent_bridge.py poll() 對這一欄的讀寫。預設 '[]' 而不是
        # NULL：既有行（T3.4 上線前註冊、還沒 poll 過一次新版 worker 腳本的
        # worker）讀出來就是「沒有回報過任何工具」的空清單，不是一個要另外
        # 判斷 NULL 的特殊狀態。
        conn.execute("ALTER TABLE workers ADD COLUMN tools_json TEXT NOT NULL DEFAULT '[]'")


def init_db() -> None:
    """建表＋（目前是空的）遷移，**只在 create_app() 啓動時跑一次**。"""
    conn = get_conn()
    try:
        with conn:
            conn.executescript(SCHEMA)
            _migrate(conn)
    finally:
        conn.close()
