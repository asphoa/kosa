"""SQLite 封裝：建表、連接、帳號 / 邀請碼讀寫。整個站的持久數據都在一個 .db 文件裡。"""
import logging
import os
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
    is_admin      INTEGER NOT NULL DEFAULT 0, -- 1=資料庫任命的 admin（2026-08-04 起重新生效）。
                                              -- 唯一寫入路徑=後台 toggle_admin（@creator_required）；
                                              -- 讀取方只有 roles.is_db_admin()。08-01～08-04 之間
                                              -- 此列曾被判永久失效，重啓用的論證見 app/roles.py 頂部。
    is_active     INTEGER NOT NULL DEFAULT 1,
    cohort        TEXT,                      -- 班級 / 屆別（由註冊所用邀請碼帶入；學者號為 NULL）
    full_access   INTEGER NOT NULL DEFAULT 0, -- 1=管理員逐一授予的「看全部受限（在版權）內容」；0=一般帳號。
                                              -- 只管內容可見性，不含任何站務能力；唯一寫入路徑=後台 toggle_access。
                                              -- 讀取方只有 roles.has_content_grant()，見 app/roles.py 頂部。
    created_at    TEXT NOT NULL,
    last_login_at TEXT,                        -- 最後一次登入成功的時間（ISO，UTC）；從未登入過為 NULL
    login_count   INTEGER NOT NULL DEFAULT 0,  -- 累計登入成功次數；唯一寫入路徑=db.record_login()
    session_epoch INTEGER NOT NULL DEFAULT 0   -- 260807 安全審查：改密碼/重置密碼時 +1，逼既有 session
                                              -- 全部失效（見 auth.load_current_user）。唯一寫入路徑=
                                              -- db.set_password()。登入時把當下這個值寫進 session，
                                              -- 每個請求跟資料庫裡的當前值比對，對不上就當未登入。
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
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject    TEXT,
    body       TEXT NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id, id DESC);
CREATE TABLE IF NOT EXISTS user_ai_actions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,               -- chip 顯示名，≤24 字元
    prompt_text    TEXT NOT NULL,                -- 用戶的 system 指令核心，≤8000 字元
    engine_spec    TEXT,                         -- NULL=跟隨主力模型；否則 'or:...' 等（260804c §1.4）
    params_json    TEXT,                         -- {"temperature":0.3,"max_tokens":800}
    scope          TEXT NOT NULL DEFAULT 'verse'
                   CHECK(scope IN ('verse','word','general')),
    attach_context INTEGER NOT NULL DEFAULT 1,   -- 是否附掛站方上下文（原文/翻譯/書名章節）
    attach_cite    INTEGER NOT NULL DEFAULT 1,   -- 是否附加引用誠實條款
    pinned         INTEGER NOT NULL DEFAULT 0,   -- 釘選到面板 chips 列（最多顯示 3 枚，260804f §4.4）
    sort_order     INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_ai_actions_user ON user_ai_actions(user_id, sort_order);
CREATE TABLE IF NOT EXISTS ai_modules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,               -- ≤24 字元，跟 user_ai_actions.name 同一上限（views_modules.py _NAME_MAX）
    instruction    TEXT NOT NULL,                -- system prompt 核心，≤8000 字元
    trigger_kind   TEXT NOT NULL DEFAULT 'verse'
                   CHECK(trigger_kind IN ('verse','word','scope','general')),
    attach_context INTEGER NOT NULL DEFAULT 1,
    attach_cite    INTEGER NOT NULL DEFAULT 1,
    params_json    TEXT,                         -- {"temperature":0.3,"max_tokens":800}
    template_key   TEXT,                         -- 出處：從哪個內建範本複製而來（app/module_templates.py），無則 NULL
    pinned         INTEGER NOT NULL DEFAULT 0,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_modules_user ON ai_modules(user_id, sort_order);
CREATE TABLE IF NOT EXISTS ai_module_participants (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    module_id   INTEGER NOT NULL REFERENCES ai_modules(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,                   -- 席位顯示名
    engine_spec TEXT,                             -- NULL=跟隨使用者主力模型（/start 時由前端 resolved_specs 解析）；
                                                   -- 否則 'or:<model-id>' 或 'local:codex'
    sort_order  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ai_module_participants ON ai_module_participants(module_id, sort_order);
CREATE TABLE IF NOT EXISTS feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    username     TEXT NOT NULL,
    body         TEXT NOT NULL,
    page_path    TEXT,
    page_title   TEXT,
    context_kind TEXT NOT NULL DEFAULT 'general',  -- 'general' | 'content' | 'ai_thread'
    context_ref  TEXT,
    attachment   TEXT,
    share_ok     INTEGER NOT NULL DEFAULT 0,
    in_reply_to  INTEGER REFERENCES feedback(id),
    status       TEXT NOT NULL DEFAULT 'open',      -- 'open' | 'read' | 'resolved'
    -- ON DELETE SET NULL 與同表 user_id 一致：處理過反饋的管理員被刪號時，反饋本身
    -- 要留着（誰處理的變成未知，但記錄不能連坐消失）。⚠ 這一行只對**新建的**庫生效
    -- （CREATE TABLE IF NOT EXISTS 對既有表無效，SQLite 也無法 ALTER 既有欄位的約束）；
    -- 既有伺服器庫靠 delete_user() 裏那句 UPDATE feedback SET handled_by=NULL 兜住。
    handled_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    replied_message_id INTEGER,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_status ON feedback(status, id DESC);
CREATE TABLE IF NOT EXISTS ai_pins (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id      TEXT,
    sent_i       INTEGER,
    chapter_label TEXT,
    kind         TEXT NOT NULL DEFAULT 'discussion',
    content      TEXT NOT NULL,
    engine       TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_pins_user ON ai_pins(user_id, id DESC);
CREATE TABLE IF NOT EXISTS user_sources (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,             -- 'pdf' | 'docx' | 'url'
    title           TEXT NOT NULL,
    orig_filename   TEXT,
    src_url         TEXT,                      -- kind='url' 時的原始網址
    sha256          TEXT NOT NULL,              -- 同人同檔去重（重傳→指回原 source）
    bytes_original  INTEGER NOT NULL,
    bytes_extracted INTEGER NOT NULL DEFAULT 0,
    chars_extracted INTEGER NOT NULL DEFAULT 0, -- 260806c CP5-4：字元數，非位元組數——
    -- IAST/天城體變音符是多位元組字元，bytes_extracted 拿來當 scope_items.n（範圍
    -- 組裝／token 估算的口徑本來就是字元數）會系統性高估，兩個口徑不能混用。
    est_tokens      INTEGER NOT NULL DEFAULT 0, -- 校準後字符/token 常數換算（260806c CP0-2）
    n_chunks        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'ready',  -- 'ready' | 'failed'
    error           TEXT,                       -- 拒收/失敗原因（給用戶看的那句話）
    created_at      TEXT NOT NULL,              -- ISO字串，同 kosa.db 既有慣例（now()），非 discussions.db 的 epoch float
    deleted_at      TEXT                        -- 軟刪；硬刪見 260806b §8.3
);
CREATE INDEX IF NOT EXISTS idx_user_sources_user ON user_sources(user_id);
CREATE TABLE IF NOT EXISTS admin_audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    admin_name  TEXT NOT NULL,   -- 操作者用戶名快照：帳號日後被刪，記錄仍讀得懂是誰做的
    action      TEXT NOT NULL,   -- 'delete_user' | 'delete_source' | 'toggle_admin' | 'toggle_access' | 'toggle_active' | 'reset_password' | 'create_agent_task' | 'cancel_agent_task'
    target_desc TEXT NOT NULL,   -- 人類可讀的目標描述，如 "用戶 alice(uid=42)"
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON admin_audit_log(created_at DESC);
CREATE TABLE IF NOT EXISTS agent_tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id     TEXT UNIQUE NOT NULL,        -- secrets.token_urlsafe(16)，對外只用這個，不外露自增 id
    created_by    TEXT NOT NULL,               -- 建立者 username（審計用）
    task_type     TEXT NOT NULL CHECK(task_type IN ('translate','discuss')),
    -- 260809：上限從 20000 放大到 600000——圓桌 transcript 理論最壞情況
    -- （F2範圍context 24萬字元 + 24則歷史×16000字元 + system prompt）約62.7萬，
    -- 見 roundtable.flatten_for_codex()。應用層另有 500000 字元的軟閘門（回
    -- 413 人話錯誤），這個 CHECK 只是最後一道防線，不該是使用者真的會撞到的那道。
    prompt        TEXT NOT NULL CHECK(length(prompt) BETWEEN 1 AND 600000),

    -- ── 260809 新增：任務的來源與歸屬 ──
    -- origin='admin'      → /admin/agent 管理頁建的，無 linkage（thread/participant 為 NULL）
    -- origin='roundtable' → 圓桌席位點名建的，必須帶齊 thread_id/participant_id
    origin          TEXT NOT NULL DEFAULT 'admin' CHECK(origin IN ('admin','roundtable')),
    -- ⚠ thread_id / participant_id 指向 discussions.db（獨立 SQLite 檔案），跨檔案
    -- 無法建外鍵，孤兒引用（例如線程已被刪除）由應用層容忍處理，不是資料庫保證。
    thread_id       INTEGER,
    participant_id  INTEGER,
    owner_user_id   INTEGER,     -- kosa.db users.id；和解時二次核對歸屬用
    delivered_at    TEXT,        -- 定案（寫回 discussions.db）的冪等鎖；NULL=尚未定案

    status        TEXT NOT NULL DEFAULT 'pending' CHECK(status IN (
                      'pending','running','done','cancelled',
                      'error_timeout',   -- worker 端硬殺 / VPS 端 lease 過期回收
                      'error_auth',      -- codex OAuth 失效，需要人工重新登入
                      'error_crash',     -- codex 非零退出（非 auth、非逾時）
                      'error_oversize',  -- 結果超過上限，未回傳
                      'error_blocked'    -- 輸出命中敏感字串規則，刻意不回傳
                  )),

    -- ── lease / attempt：拒收遲到結果的唯一機制（見 kosa-agent 橋接方案 §裁決） ──
    attempt          INTEGER NOT NULL DEFAULT 0,  -- 每次被 claim +1
    lease_token      TEXT,                        -- 每次 claim 重新生成；回傳結果必須攜帶且相符
    lease_expires_at TEXT,                        -- ISO UTC；過期即可被回收

    -- ── 產出與失敗（互斥，見底部 CHECK）──
    result         TEXT,        -- 僅 status='done' 時可為非 NULL
    failure_kind   TEXT,        -- 與 status 的 error_* 對應的機讀短碼
    failure_detail TEXT,        -- 給人看的診斷（stderr 末 2000 字 / 命中的規則名）

    -- ── provenance（管線設計原則：無 provenance 的單元在任何下游閘門都算失敗）──
    engine           TEXT,      -- 'codex-cli'
    engine_version   TEXT,      -- `codex --version` 實測值，如 'codex-cli 0.147.0'
    model            TEXT,      -- codex 實際回報的 model（非使用者可選——見下方註解）
    reasoning_effort TEXT,      -- 固定 'medium'（240808 實測 ultra 會卡數小時，不用）
    sandbox_mode     TEXT,      -- 'read-only'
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
CREATE INDEX IF NOT EXISTS idx_agent_tasks_created ON agent_tasks(created_at DESC);
-- ⚠ idx_agent_tasks_undelivered 刻意不放在這裡：對一個**既有、尚未遷移**的舊庫，
-- `CREATE TABLE IF NOT EXISTS agent_tasks` 會是 no-op（表已存在），但同一個
-- executescript 裡緊接著的 `CREATE INDEX ON agent_tasks(thread_id, ...)` 仍會
-- 對著舊表（沒有 thread_id 欄位）執行，直接炸掉——這一步發生在 init_db()
-- 呼叫 migrate() 之前，migrate() 根本沒機會先把表重建好。改成在 migrate() 裡
-- 、_migrate_agent_tasks_v2() 之後才建這個索引，見該處。

CREATE TABLE IF NOT EXISTS agent_worker_status (
    id              INTEGER PRIMARY KEY CHECK(id = 1),  -- 單行表
    last_seen_at    TEXT NOT NULL,        -- 每次 poll 更新（有無任務都更新，兼作心跳）
    worker_host     TEXT,
    worker_version  TEXT,
    codex_version   TEXT,
    auth_ok         INTEGER NOT NULL DEFAULT 1,  -- 0 = `codex login status` 失敗，需人工登入
    auth_checked_at TEXT,
    quota_used_today INTEGER NOT NULL DEFAULT 0, -- worker 本地賬本回報值
    stale_results   INTEGER NOT NULL DEFAULT 0,  -- 累計被 lease 拒收的遲到結果數（計數要浮出，不能只在log裡）
    note            TEXT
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
        # ⚠ 2026-08-03：這裏原本跟着一句 `UPDATE users SET full_access = 1`
        # （把既有帳號一律 grandfather 成完整權限）。該語句**已刪除**：當時
        # full_access 只影響「板塊粗分級」那層無關版權的東西，全開無所謂；
        # 現在它是在版權內容的授權旗標，一律開等於對舊庫全體開放版權材料。
        # 新列一律 0，要給誰在後台逐一按。
        conn.execute("ALTER TABLE users ADD COLUMN full_access INTEGER NOT NULL DEFAULT 0")
    if "email" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
    # 登入追蹤：既有帳號補列後 last_login_at=NULL（＝本次改動上線前的登入無記錄，
    # 不假造一個時間）、login_count=0（是「自本功能上線起」的計數，不是歷史總數——
    # 後台顯示時要記得這一點，別把 0 讀成「從沒登入過」）。
    if "last_login_at" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")
    if "login_count" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN login_count INTEGER NOT NULL DEFAULT 0")
    if "session_epoch" not in usr:
        conn.execute("ALTER TABLE users ADD COLUMN session_epoch INTEGER NOT NULL DEFAULT 0")

    # ---- 一次性遷移（PRAGMA user_version 作標記，每個庫只跑一次）----
    # v1（2026-08-03）：作廢所有**歷史遺留**的 full_access=1。
    #
    # 為什麼非清不可：這一列曾由兩條路徑被寫成 1——① 2026-08-01 之前的自助註冊
    # 對每個陌生人寫死 1；② 上面那條已刪除的 grandfather 語句。兩者都不是任何人
    # 有意授的權。而 roles.has_restricted_access() 從 2026-08-03 起**會讀這一列**，
    # 不清零就等於在重新啓用的當下，把全部在版權內容送給一批舊測試/學生帳號。
    #
    # 只跑一次是關鍵：跑完把 user_version 記成 1，之後管理員在後台授的權
    # 才不會被下次重啓抹掉。要再清一次請新增 v2，別改這一段。
    if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
        conn.execute("UPDATE users SET full_access = 0")
        conn.execute("PRAGMA user_version = 1")

    # v2（2026-08-04）：作廢所有**歷史遺留**的 is_admin=1，然後 roles.is_admin()
    # 才重新開始讀這一列（後台任免 admin 功能，見 roles.py 頂部同日一節）。
    # 與 v1 清 full_access 同一形狀：舊庫的 is_admin=1 殘留自 2026-08-01 之前
    # 「首個註冊者自動成為管理員」等已廢除的寫入路徑（本機庫實測 creator 那行
    # 就還躺着一個 1），都不是新機制下有意授的權。不清零就等於在重新啓用讀取
    # 的當下，讓髒數據就地變成生效的**站務**權限——比 v1 那次的後果更重。
    # creator 不受影響：他的 admin 身份來自 roles.is_creator()（按 username 判），
    # 不依賴這一列。之後 creator 在後台任命的 admin 同樣受 user_version 保護，
    # 不會被下次重啓抹掉。要再清一次請新增 v3，別改這一段。
    if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
        conn.execute("UPDATE users SET is_admin = 0")
        conn.execute("PRAGMA user_version = 2")

    # 260804d §4.3：contact_messages 補齊 S2（公開問答串）將來要用的欄位，
    # 第一天帶對，屆時零遷移；S1（本輪）只用 status，其餘先空著。
    cm = _columns(conn, "contact_messages")
    if "status" not in cm:
        conn.execute("ALTER TABLE contact_messages ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")
    if "parent_id" not in cm:
        conn.execute("ALTER TABLE contact_messages ADD COLUMN parent_id INTEGER")
    if "context_kind" not in cm:
        conn.execute("ALTER TABLE contact_messages ADD COLUMN context_kind TEXT")
    if "context_ref" not in cm:
        conn.execute("ALTER TABLE contact_messages ADD COLUMN context_ref TEXT")

    # 260805 補：反饋自動附上當時畫面的截圖（DOM 近似截圖，html2canvas，非真實螢幕
    # 截圖）——feedback 表已經部署過一次(無 screenshot 欄)，新增走冪等 ALTER，
    # 不改 CREATE TABLE 字串(那個對已存在的表是無效操作)。
    fb = _columns(conn, "feedback")
    if "screenshot" not in fb:
        conn.execute("ALTER TABLE feedback ADD COLUMN screenshot TEXT")

    # 260806c CP5-4：user_sources 補 chars_extracted（真實字元數，不是
    # bytes_extracted 的位元組數——見 SCHEMA 該欄註解）。既有行（CP3/CP4 測試期間
    # 已落庫的）用當時真實寫盤的 extracted.txt 回填一次，缺檔（已被刪除的測試行）
    # 才退回 0——不留一批「看似有值、其實是位元組數殘留」的髒欄位。
    us = _columns(conn, "user_sources")
    if us and "chars_extracted" not in us:
        conn.execute("ALTER TABLE user_sources ADD COLUMN chars_extracted INTEGER NOT NULL DEFAULT 0")
        from . import user_sources as _us
        rows = conn.execute("SELECT id, user_id FROM user_sources").fetchall()
        for r in rows:
            try:
                text = _us.extracted_path(r["user_id"], r["id"]).read_text(encoding="utf-8")
                conn.execute("UPDATE user_sources SET chars_extracted=? WHERE id=?", (len(text), r["id"]))
            except OSError:
                pass

    _migrate_agent_tasks_v2(conn)
    # 新建庫（SCHEMA 已建對表，_migrate_agent_tasks_v2 直接 no-op 跳過）與
    # 已遷移庫都要有這個索引，所以放在這裡無條件跑一次，不放進主 SCHEMA
    # 字串——理由見 SCHEMA 裡 agent_tasks 索引區塊的註解。
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_tasks_undelivered "
        "ON agent_tasks(thread_id, id) "
        "WHERE origin = 'roundtable' AND delivered_at IS NULL"
    )
    # 260809 事後補：views_roundtable.py 的 _codex_inflight_block() 是「先查
    # 再寫」，查跟寫之間有窗口——瀏覽器實測兩個幾乎同時的 call_local 請求都會
    # 查到「無在途任務」而雙雙建出任務,直接違反 inflight_for_thread() 自己
    # 文件裡寫的「整個討論串同時只能有一筆」不變式。應用層的先查後寫擋不了
    # 這種競態(兩個請求可能在同一個排程時間片裡都跑過查詢那一步),唯一擋得住
    # 的是資料庫層的唯一約束——讓輸家的 INSERT 直接撞 IntegrityError,由
    # api_call_local 接住轉成同一份 409(見該處 try/except)。
    # partial UNIQUE index：同一 thread_id 同一時間只能有一筆「圓桌來源、
    # 未定案、未終結」的任務——語意刻意與 idx_agent_tasks_undelivered 的
    # WHERE 子句對齊(多一條 status 過濾,因為這裡要當「在途」的定義，不是
    # 「未和解」的定義,兩者在 done/error 之後、mark_delivered 之前那一小段
    # 時間並不相同)。
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_tasks_one_inflight_per_thread "
        "ON agent_tasks(thread_id) "
        "WHERE origin = 'roundtable' AND delivered_at IS NULL "
        "AND status IN ('pending','running')"
    )

    # 260811 Phase 2 T2.1：user_ai_actions → ai_modules 一次性遷移。守衛列本身
    # 也要冪等補齊（新建庫的 SCHEMA 沒有這一列——它只存在於 user_ai_actions，
    # 不是遷移目標表，所以不在 SCHEMA 字串裡，得靠這裡的 ALTER 補上）。
    uaa = _columns(conn, "user_ai_actions")
    if "migrated_module_id" not in uaa:
        conn.execute("ALTER TABLE user_ai_actions ADD COLUMN migrated_module_id INTEGER")
    migrate_actions_to_modules(conn)


def _migrate_agent_tasks_v2(conn) -> None:
    """260809：agent_tasks 整表重建——放寬 prompt 上限、加圓桌 linkage 四欄。

    SQLite 不能 ALTER 掉一條 CHECK 約束，只能整表重建。這張表短命（管理頁只列
    最近 50 筆、圓桌任務完成後很快被和解／清理），**沒有任何外部 FK 指向它，
    它自己也沒有 FK**（thread_id/participant_id 指向另一個 SQLite 檔案，天生
    無法建外鍵）——所以不需要 `PRAGMA foreign_keys=OFF` 的前後戲，可以安全地
    待在 `init_db()` 的 `with conn:` 事務裡（`foreign_keys` pragma 在事務內是
    no-op，真要有 FK 這個遷移就得整個挪出事務，徒增複雜度）。

    冪等：以「新表是否已有 origin 欄位」為守衛，跑過一次之後永遠 no-op。
    """
    cols = _columns(conn, "agent_tasks")
    if not cols or "origin" in cols:
        return  # 新建庫的 SCHEMA 已含；已遷移過的直接跳過
    conn.executescript("""
    CREATE TABLE agent_tasks_new (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        public_id     TEXT UNIQUE NOT NULL,
        created_by    TEXT NOT NULL,
        task_type     TEXT NOT NULL CHECK(task_type IN ('translate','discuss')),
        prompt        TEXT NOT NULL CHECK(length(prompt) BETWEEN 1 AND 600000),
        origin          TEXT NOT NULL DEFAULT 'admin' CHECK(origin IN ('admin','roundtable')),
        thread_id       INTEGER,
        participant_id  INTEGER,
        owner_user_id   INTEGER,
        delivered_at    TEXT,
        status        TEXT NOT NULL DEFAULT 'pending' CHECK(status IN (
                          'pending','running','done','cancelled',
                          'error_timeout','error_auth','error_crash',
                          'error_oversize','error_blocked')),
        attempt          INTEGER NOT NULL DEFAULT 0,
        lease_token      TEXT,
        lease_expires_at TEXT,
        result         TEXT,
        failure_kind   TEXT,
        failure_detail TEXT,
        engine           TEXT,
        engine_version   TEXT,
        model            TEXT,
        reasoning_effort TEXT,
        sandbox_mode     TEXT,
        config_hash      TEXT,
        exit_code        INTEGER,
        duration_ms      INTEGER,
        result_bytes     INTEGER,
        created_at   TEXT NOT NULL,
        claimed_at   TEXT,
        completed_at TEXT,
        CHECK (status != 'done' OR (result IS NOT NULL AND engine IS NOT NULL AND exit_code = 0)),
        CHECK (status = 'done' OR result IS NULL),
        CHECK (status NOT LIKE 'error!_%' ESCAPE '!' OR failure_kind IS NOT NULL),
        CHECK (origin = 'admin' OR (thread_id IS NOT NULL AND participant_id IS NOT NULL)),
        CHECK (delivered_at IS NULL OR status NOT IN ('pending','running'))
    );

    INSERT INTO agent_tasks_new
        (id, public_id, created_by, task_type, prompt, status, attempt,
         lease_token, lease_expires_at, result, failure_kind, failure_detail,
         engine, engine_version, model, reasoning_effort, sandbox_mode,
         config_hash, exit_code, duration_ms, result_bytes,
         created_at, claimed_at, completed_at)
    SELECT
         id, public_id, created_by, task_type, prompt, status, attempt,
         lease_token, lease_expires_at, result, failure_kind, failure_detail,
         engine, engine_version, model, reasoning_effort, sandbox_mode,
         config_hash, exit_code, duration_ms, result_bytes,
         created_at, claimed_at, completed_at
    FROM agent_tasks;

    DROP TABLE agent_tasks;
    ALTER TABLE agent_tasks_new RENAME TO agent_tasks;

    CREATE INDEX IF NOT EXISTS idx_agent_tasks_pending
        ON agent_tasks(status, id) WHERE status = 'pending';
    CREATE INDEX IF NOT EXISTS idx_agent_tasks_created
        ON agent_tasks(created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_agent_tasks_undelivered
        ON agent_tasks(thread_id, id)
        WHERE origin = 'roundtable' AND delivered_at IS NULL;
    """)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    # 賬號庫的目錄（KOSA_DB 可覆蓋路徑）；不假設一定在 app/data 下，
    # 以便生產環境把賬號庫放到獨立的可寫目錄、保持 app 目錄只讀。
    #
    # 260804 補：拒絕在庫不存在時悄悄新建一個空的。起因是一次真實事故——環境變量
    # 沒帶到（或指到了錯的路徑）時，這裡以前會直接生出一個 schema-only 的空庫，
    # 應用程式毫無怨言地在上面繼續跑，看起來一切正常，實際上正式帳號庫被晾在一邊
    # 沒人用。第一次全新安裝才需要真的建庫，這種情況少見且是有意為之的，所以
    # 讓執行者顯式設 KOSA_ALLOW_DB_INIT=1 跑一次即可，不讓「路徑錯了」跟
    # 「這是全新安裝」共用同一條靜默路徑。
    if not config.DB_PATH.exists() and os.environ.get("KOSA_ALLOW_DB_INIT") != "1":
        raise RuntimeError(
            f"帳號庫不存在於 {config.DB_PATH}，拒絕自動建立一個新的空庫"
            "（這道檢查是為了擋住「環境變量沒帶到、悄悄在別的路徑生出空庫」這個已知事故模式）。"
            "如果這真的是全新安裝，設環境變量 KOSA_ALLOW_DB_INIT=1 執行一次即可。"
        )
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 260806 補：討論功能上線後帳號庫也開始見到多線程並發寫（訊息/來源/AI動作），
    # 不開 WAL 遲早在學生面前炸 "database is locked"；busy_timeout 兜住短暫的鎖等待，
    # 不讓一次寫入衝突直接變成 500。
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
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
    """刪除帳號，並清乾淨這個帳號在**三個**存儲層留下的東西。

    刪號不是「DELETE FROM users」一句話——這個站的用戶資料散在三處，只清第一處
    等於留下兩批永久孤兒：

      ① kosa.db：本表＋一堆 ON DELETE CASCADE 的子表（srs/drill/prefs/learn/
         messages/ai_pins/user_ai_actions/user_sources 行）。**沒有** ON DELETE
         的兩個引用（invites.used_by、feedback.handled_by）必須先手動摘掉，
         否則 PRAGMA foreign_keys=ON 之下直接 IntegrityError。
      ② discussions.db：獨立 SQLite 檔，跨檔案沒有外鍵，SQLite 也不可能幫你
         cascade 過去——線程/訊息/席位/範圍/配額全部得自己刪（見
         discussions.delete_all_for_user）。
      ③ 磁碟：/…/user_sources/<uid>/ 下的原件與抽取文字。user_sources 的 DB 行
         被 cascade 帶走之後就再也查不到該刪哪些目錄，所以 id 必須**在刪之前**撈。

    ⚠ 呼叫端（views_admin.delete_user）是 `with conn: db.delete_user(...)`，
    所以本函式全程在 kosa.db 的那個事務裏。②是另一個檔案的獨立事務、③是檔案系統，
    兩者都無法與①原子化——選擇的順序是「①②先做（任一失敗就整個拋出、kosa.db
    回滾，重試冪等），③放最後且吞掉自身錯誤」：磁碟殘留是可事後掃除的小問題，
    而「檔案已刪、帳號卻因後續失敗而回滾復活」是不可回復的資料損失。
    """
    # ③ 的前置：趁 user_sources 行還在，把目錄 id 撈出來。含軟刪的行（deleted_at
    # 非空）——那些行的檔案照理已被實體刪過，但 delete_source_files 對不存在的
    # 目錄是 no-op，寧可多刪一次也不要漏掉「軟刪了但刪檔那步當時失敗」的殘留。
    source_ids = [r["id"] for r in
                  conn.execute("SELECT id FROM user_sources WHERE user_id = ?", (uid,))]

    # ① 先摘除兩個無 ON DELETE 的外鍵引用（既有伺服器庫的欄位約束改不了，
    #    見 SCHEMA 裏 feedback.handled_by 的說明），直接刪會 IntegrityError。
    conn.execute("UPDATE invites SET used_by = NULL WHERE used_by = ?", (uid,))
    conn.execute("UPDATE feedback SET handled_by = NULL WHERE handled_by = ?", (uid,))
    conn.execute("DELETE FROM users WHERE id = ?", (uid,))

    # ② discussions.db 的孤兒清理。獨立連接、獨立事務。
    from . import discussions
    dconn = discussions.get_conn()
    try:
        discussions.delete_all_for_user(dconn, uid)
    finally:
        dconn.close()

    # ③ 磁碟檔案。逐個 try：單一目錄刪不掉（權限/被佔用）不該讓整個刪號回滾。
    from . import user_sources as _us
    for sid in source_ids:
        try:
            _us.delete_source_files(uid, sid)
        except OSError:
            logging.getLogger(__name__).warning(
                "[delete_user] uid=%s source=%s 的實體檔案刪除失敗，已留下孤兒目錄", uid, sid)
    try:
        _us.delete_user_dir(uid)   # 收尾：連該用戶的空殼目錄一起移除
    except OSError:
        logging.getLogger(__name__).warning("[delete_user] uid=%s 的文庫目錄未能移除", uid)


def set_password(conn, uid, password_hash):
    """⚠ 260807 安全審查發現：改密碼原本不會讓既有 session 失效——帳號被盜時
    管理員重置密碼,攻擊者手上的 session cookie 照樣能用到 Flask 預設的 31 天
    到期。這裡把 session_epoch 一併 +1；session 端見 auth.py 的寫入/比對。"""
    conn.execute("UPDATE users SET password_hash = ?, session_epoch = session_epoch + 1 "
                "WHERE id = ?", (password_hash, uid))


def record_login(conn, uid):
    """登入成功後記一次：更新最後登入時間、累計次數 +1。

    唯一呼叫方是 views_auth.login 的驗證通過分支——**只記成功**，失敗嘗試不進這裏
    （失敗流水由 views_auth 的限流器管，那是另一回事）。login_count 是「自本功能
    上線起」的計數，既有帳號從 0 開始，不是歷史總數。"""
    conn.execute(
        "UPDATE users SET last_login_at = ?, login_count = login_count + 1 WHERE id = ?",
        (now(), uid),
    )


def update_profile(conn, uid, email, cohort):
    """更新 email／cohort 這兩個純資料欄位。不涉及 is_admin/full_access 等權限列，
    故沿用 views_admin 既有的 @admin_required 守衛即可，無需額外的角色檢查。"""
    conn.execute("UPDATE users SET email = ?, cohort = ? WHERE id = ?", (email, cohort, uid))


def toggle_active(conn, uid):
    conn.execute("UPDATE users SET is_active = 1 - is_active WHERE id = ?", (uid,))


def toggle_full_access(conn, uid):
    """切換該用戶的**內容**授權（完整 ⇄ 受限），即 roles.has_content_grant 讀的那一列。

    ⚠ 全站唯一的 full_access 寫入路徑，唯一調用方是 views_admin.toggle_access
    （掛 @admin_required）。這是 2026-08-03 重新啓用此旗標的全部安全依據——
    要新增調用方，先確認那條路徑的調用者是經過 admin 驗證的，否則就是把
    2026-08-01 的漏洞照原樣搬回來。

    只影響「看不看得到在版權內容」；admin 本就恆為完整，故對 admin 無意義
    （路由層另有守衛擋掉，見 views_admin）。**不會**授予任何站務能力。
    """
    conn.execute("UPDATE users SET full_access = 1 - full_access WHERE id = ?", (uid,))


def toggle_admin(conn, uid):
    """切換該用戶的資料庫 admin 任命（users.is_admin），即 roles.is_db_admin 讀的那一列。

    ⚠ 全站唯一的 is_admin 寫入路徑，唯一調用方是 views_admin.toggle_admin
    （掛 @roles.creator_required——比 toggle_full_access 的 @admin_required 更窄）。
    門檻收得比 full_access 嚴是刻意的：這一列給的是完整站務能力，發鑰匙的門檻
    必須與鑰匙的權限成正比。安全論證（與 2026-08-01 漏洞的逐條差別）見
    app/roles.py 頂部 2026-08-04 一節。要新增調用方，先回答那裏的五條。

    對 env 白名單（KOSA_ADMINS）命中者與 creator 無意義——他們的 admin 資格
    不來自這一列；路由層已顯式擋掉這兩類對象，這裏不重複判（保持與
    toggle_full_access 相同的「守衛在路由、寫入在 db」分層）。
    """
    conn.execute("UPDATE users SET is_admin = 1 - is_admin WHERE id = ?", (uid,))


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


# ---- 每用戶 JSON blob（顯示偏好 user_prefs / 學生站進度 learn_data /
#      生詞本 srs_data / 詞形操練 drill_data——四表同形，共用存取邏輯）----
_BLOB_TABLES = {"user_prefs", "learn_data", "srs_data", "drill_data"}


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


def delete_contact_message(conn, msg_id):
    conn.execute("DELETE FROM contact_messages WHERE id = ?", (msg_id,))


# ---- 站方 → 用戶私訊（歡迎信 + 後台手動發送，單發/按班/全體）----
def create_message(conn, user_id, subject, body):
    conn.execute(
        "INSERT INTO messages (user_id, subject, body, created_at) VALUES (?,?,?,?)",
        (user_id, subject, body, now()),
    )


def broadcast_message(conn, user_ids, subject, body):
    """同一則內容分別各寫一行給每個收件人（各自私人信箱，不是共讀公告）。"""
    ts = now()
    conn.executemany(
        "INSERT INTO messages (user_id, subject, body, created_at) VALUES (?,?,?,?)",
        [(uid, subject, body, ts) for uid in user_ids],
    )


def list_messages(conn, user_id, limit=200):
    return conn.execute(
        "SELECT * FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()


def unread_message_ids(conn, user_id):
    return [r["id"] for r in conn.execute(
        "SELECT id FROM messages WHERE user_id = ? AND is_read = 0", (user_id,)
    )]


def unread_message_count(conn, user_id) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM messages WHERE user_id = ? AND is_read = 0", (user_id,)
    ).fetchone()["c"]


def mark_messages_read(conn, user_id, ids):
    if not ids:
        return
    qs = ",".join("?" * len(ids))
    conn.execute(
        f"UPDATE messages SET is_read = 1 WHERE user_id = ? AND id IN ({qs})",
        (user_id, *ids),
    )


def list_cohorts(conn):
    """去重、非空的班級碼清單，供後台發訊息的「按班級」下拉選單用。"""
    rows = conn.execute(
        "SELECT DISTINCT cohort FROM users WHERE cohort IS NOT NULL AND cohort != '' ORDER BY cohort"
    ).fetchall()
    return [r["cohort"] for r in rows]


def user_ids_by_cohort(conn, cohort):
    return [r["id"] for r in conn.execute(
        "SELECT id FROM users WHERE cohort = ?", (cohort,)
    )]


def all_user_ids(conn):
    return [r["id"] for r in conn.execute("SELECT id FROM users")]


# ---- 用戶自訂 AI 動作（260804f §4：可保存、可重複執行的 prompt 巨集）----
_AI_ACTIONS_MAX_PER_USER = 50


def count_ai_actions(conn, user_id) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM user_ai_actions WHERE user_id = ?", (user_id,)
    ).fetchone()["c"]


def create_ai_action(conn, user_id, name, prompt_text, engine_spec, params_json,
                      scope, attach_context, attach_cite):
    ts = now()
    cur = conn.execute(
        """INSERT INTO user_ai_actions
             (user_id, name, prompt_text, engine_spec, params_json, scope,
              attach_context, attach_cite, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (user_id, name, prompt_text, engine_spec, params_json, scope,
         int(attach_context), int(attach_cite), ts, ts),
    )
    return cur.lastrowid


def list_ai_actions(conn, user_id):
    return conn.execute(
        "SELECT * FROM user_ai_actions WHERE user_id = ? ORDER BY sort_order, id",
        (user_id,),
    ).fetchall()


def get_ai_action(conn, user_id, action_id):
    return conn.execute(
        "SELECT * FROM user_ai_actions WHERE id = ? AND user_id = ?",
        (action_id, user_id),
    ).fetchone()


def update_ai_action(conn, user_id, action_id, **fields):
    """fields 只含要更新的欄位（見呼叫端白名單），updated_at 一律自動蓋新值。"""
    if not fields:
        return
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(
        f"UPDATE user_ai_actions SET {cols} WHERE id = ? AND user_id = ?",
        (*fields.values(), action_id, user_id),
    )


def delete_ai_action(conn, user_id, action_id):
    conn.execute(
        "DELETE FROM user_ai_actions WHERE id = ? AND user_id = ?",
        (action_id, user_id),
    )


def set_ai_action_pinned(conn, user_id, action_id, pinned):
    conn.execute(
        "UPDATE user_ai_actions SET pinned = ?, updated_at = ? WHERE id = ? AND user_id = ?",
        (int(pinned), now(), action_id, user_id),
    )


# ---- 通用 AI 模組（260811 Phase 2：把 translate／單 AI 討論／自訂動作／圓桌
#      四個舊概念收斂成一個——指令＋觸發方式＋一或多位參與者。模組本身零
#      AI 調用，見 app/views_modules.py 的 /start 端點）----

def create_module(conn, user_id, name, instruction, trigger_kind, attach_context, attach_cite,
                   params_json=None, template_key=None, pinned=0, sort_order=0):
    ts = now()
    cur = conn.execute(
        """INSERT INTO ai_modules
             (user_id, name, instruction, trigger_kind, attach_context, attach_cite,
              params_json, template_key, pinned, sort_order, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (user_id, name, instruction, trigger_kind, int(attach_context), int(attach_cite),
         params_json, template_key, int(pinned), sort_order, ts, ts),
    )
    return cur.lastrowid


def list_modules(conn, user_id):
    """按最近更新排序（新建/剛編輯過的模組排最前）——列表頁與範本下拉都吃這個順序。"""
    return conn.execute(
        "SELECT * FROM ai_modules WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
        (user_id,),
    ).fetchall()


def get_module(conn, user_id, module_id):
    return conn.execute(
        "SELECT * FROM ai_modules WHERE id = ? AND user_id = ?",
        (module_id, user_id),
    ).fetchone()


def update_module(conn, user_id, module_id, **fields):
    """fields 只含要更新的欄位（見呼叫端白名單），updated_at 一律自動蓋新值。"""
    if not fields:
        return
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(
        f"UPDATE ai_modules SET {cols} WHERE id = ? AND user_id = ?",
        (*fields.values(), module_id, user_id),
    )


def delete_module(conn, user_id, module_id):
    """ai_module_participants 靠 ON DELETE CASCADE 跟著清掉（同 user_ai_actions
    刪除時不用另外清子表的既定手法）。"""
    conn.execute("DELETE FROM ai_modules WHERE id = ? AND user_id = ?", (module_id, user_id))


def list_module_participants(conn, module_id):
    return conn.execute(
        "SELECT * FROM ai_module_participants WHERE module_id = ? ORDER BY sort_order, id",
        (module_id,),
    ).fetchall()


def create_module_participant(conn, module_id, name, engine_spec, sort_order=0):
    cur = conn.execute(
        "INSERT INTO ai_module_participants (module_id, name, engine_spec, sort_order) VALUES (?,?,?,?)",
        (module_id, name, engine_spec, sort_order),
    )
    return cur.lastrowid


def replace_module_participants(conn, module_id, participants):
    """整批替換（PUT 語意，供 views_modules.py 的建立／編輯端點用）。
    participants: [{"name":str, "engine_spec":str|None}, ...]，呼叫端已核過
    數量上限（discussions.MAX_RT_PARTICIPANTS）與 engine_spec 白名單。"""
    conn.execute("DELETE FROM ai_module_participants WHERE module_id = ?", (module_id,))
    for idx, p in enumerate(participants):
        create_module_participant(conn, module_id, p["name"][:40], p.get("engine_spec"), idx)


def migrate_actions_to_modules(conn) -> int:
    """把每一筆尚未遷移的 user_ai_actions 轉成一個單參與者的 ai_modules（260811
    Phase 2 T2.1）。冪等：以 migrated_module_id IS NULL 為守衛，對已遷移過的
    行重複呼叫是 no-op（回傳 0，不會產生第二個模組）。user_ai_actions 本身
    原樣保留、繼續正常運作——這只是「多一份等價的模組」，不是搬家。

    scope→trigger_kind：user_ai_actions.scope 的值域 {'verse','word','general'}
    是 ai_modules.trigger_kind 值域 {'verse','word','scope','general'} 的子集，
    原樣帶過去；'scope' 是模組獨有的新值，舊資料不會出現。

    回傳本次新遷移的筆數（供呼叫端／測試核對）。"""
    rows = conn.execute(
        "SELECT * FROM user_ai_actions WHERE migrated_module_id IS NULL"
    ).fetchall()
    n = 0
    for r in rows:
        trigger_kind = r["scope"] if r["scope"] in ("verse", "word", "general") else "verse"
        module_id = create_module(
            conn, r["user_id"], r["name"], r["prompt_text"], trigger_kind,
            attach_context=r["attach_context"], attach_cite=r["attach_cite"],
            params_json=r["params_json"], template_key=None,
            pinned=r["pinned"], sort_order=r["sort_order"],
        )
        create_module_participant(conn, module_id, r["name"][:40], r["engine_spec"], 0)
        conn.execute(
            "UPDATE user_ai_actions SET migrated_module_id = ? WHERE id = ?",
            (module_id, r["id"]),
        )
        n += 1
    return n


# ---- 反饋收件匣（260804d S1）----

def create_feedback(conn, user_id, username, body, page_path=None, page_title=None,
                     context_kind="general", context_ref=None, attachment=None,
                     share_ok=False, in_reply_to=None, screenshot=None):
    cur = conn.execute(
        """INSERT INTO feedback
             (user_id, username, body, page_path, page_title, context_kind, context_ref,
              attachment, share_ok, in_reply_to, screenshot, status, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?, 'open', ?)""",
        (user_id, username, body, page_path, page_title, context_kind, context_ref,
         attachment, int(share_ok), in_reply_to, screenshot, now()),
    )
    return cur.lastrowid


def list_feedback(conn, status=None, limit=200):
    if status and status != "all":
        rows = conn.execute(
            "SELECT * FROM feedback WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return rows


def get_feedback(conn, feedback_id):
    return conn.execute("SELECT * FROM feedback WHERE id=?", (feedback_id,)).fetchone()


def mark_feedback_status(conn, feedback_id, status, handled_by):
    conn.execute(
        "UPDATE feedback SET status=?, handled_by=? WHERE id=?",
        (status, handled_by, feedback_id),
    )


def reply_feedback(conn, feedback_id, handled_by, reply_message_id):
    conn.execute(
        "UPDATE feedback SET status='resolved', handled_by=?, replied_message_id=? WHERE id=?",
        (handled_by, reply_message_id, feedback_id),
    )


def unread_feedback_count(conn) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM feedback WHERE status='open'"
    ).fetchone()["c"]


def mark_contact_message_status(conn, msg_id, status):
    conn.execute("UPDATE contact_messages SET status=? WHERE id=?", (status, msg_id))


# ---- AI 訊息釘選收藏（260804f §5.1）----

def create_pin(conn, user_id, content, book_id=None, sent_i=None, chapter_label=None,
               kind="discussion", engine=None):
    cur = conn.execute(
        """INSERT INTO ai_pins (user_id, book_id, sent_i, chapter_label, kind, content, engine, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (user_id, book_id, sent_i, chapter_label, kind, content, engine, now()),
    )
    return cur.lastrowid


def list_pins(conn, user_id, limit=300):
    return conn.execute(
        "SELECT * FROM ai_pins WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)
    ).fetchall()


def delete_pin(conn, user_id, pin_id):
    conn.execute("DELETE FROM ai_pins WHERE id=? AND user_id=?", (pin_id, user_id))


# ---- 用戶個人文庫（260806b：跨線程的帳號級資產，放 kosa.db 隨每小時備份走）----

def create_user_source(conn, user_id, kind, title, sha256, bytes_original,
                        orig_filename=None, src_url=None, bytes_extracted=0,
                        chars_extracted=0, est_tokens=0, n_chunks=0, status="ready", error=None):
    cur = conn.execute(
        """INSERT INTO user_sources
           (user_id, kind, title, orig_filename, src_url, sha256, bytes_original,
            bytes_extracted, chars_extracted, est_tokens, n_chunks, status, error, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (user_id, kind, title[:200], orig_filename, src_url, sha256, bytes_original,
         bytes_extracted, chars_extracted, est_tokens, n_chunks, status, error, now()),
    )
    return cur.lastrowid


def find_user_source_by_sha(conn, user_id, sha256):
    """260806b §3.2：同人同檔去重——重傳指回原 source，不重複計費。"""
    return conn.execute(
        "SELECT * FROM user_sources WHERE user_id=? AND sha256=? AND deleted_at IS NULL",
        (user_id, sha256),
    ).fetchone()


def list_user_sources(conn, user_id):
    return conn.execute(
        "SELECT * FROM user_sources WHERE user_id=? AND deleted_at IS NULL ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()


def get_user_source(conn, user_id, source_id, include_deleted=False):
    if include_deleted:
        return conn.execute(
            "SELECT * FROM user_sources WHERE id=? AND user_id=?", (source_id, user_id)
        ).fetchone()
    return conn.execute(
        "SELECT * FROM user_sources WHERE id=? AND user_id=? AND deleted_at IS NULL",
        (source_id, user_id),
    ).fetchone()


def user_source_quota_used(conn, user_id):
    """記帳口徑＝落盤總字節（原件＋抽取物），260806b §3.4："你的 100MB 是你在站上
    實際佔的地方"——不是只算原件（會讓抽取物變隱形免費倉），也不是只算抽取物。"""
    row = conn.execute(
        "SELECT COALESCE(SUM(bytes_original + bytes_extracted), 0) AS used "
        "FROM user_sources WHERE user_id=? AND deleted_at IS NULL",
        (user_id,),
    ).fetchone()
    return row["used"]


def rename_user_source(conn, user_id, source_id, title):
    conn.execute(
        "UPDATE user_sources SET title=? WHERE id=? AND user_id=?",
        (title[:200], source_id, user_id),
    )


def delete_user_source(conn, user_id, source_id):
    """軟刪：user_sources 行保留供舊線程 scope_items label 引用
    （260806b §3.3：「來源已由用戶刪除」佔位）；落盤原件/抽取物由呼叫端另行物理刪除
    （見 views 層，配額需即時釋放，不能只軟刪不刪盤）。"""
    conn.execute(
        "UPDATE user_sources SET deleted_at=? WHERE id=? AND user_id=?",
        (now(), source_id, user_id),
    )


# ---- 管理後台：應通知刪除通道（260806b §9.1 第 2 件）----
# 只給元數據（標題/大小/日期/擁有者），刻意不給內容——管理員受理下架請求時
# 核對「是不是這份文獻」用標題/大小/日期就夠，讀取上傳內容本身沒有正當理由，
# 也擴大了誰碰得到用戶私人資料的面。

def list_all_user_sources_admin(conn, limit=500):
    return conn.execute(
        """SELECT s.*, u.username AS owner_username
           FROM user_sources s JOIN users u ON u.id = s.user_id
           WHERE s.deleted_at IS NULL
           ORDER BY s.created_at DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def get_user_source_admin(conn, source_id):
    """跟 get_user_source() 的差異：不限定 user_id——管理員受理下架請求時，
    請求方報的是檔名/內容，不會附上擁有者的站內帳號 id。"""
    return conn.execute(
        "SELECT * FROM user_sources WHERE id=? AND deleted_at IS NULL", (source_id,)
    ).fetchone()


def delete_user_source_admin(conn, source_id):
    conn.execute(
        "UPDATE user_sources SET deleted_at=? WHERE id=?", (now(), source_id)
    )


# ---- 管理員操作審計（誰、何時、對誰、做了什麼）----
# 動機：admin 對**別人**的破壞性操作（刪號、刪別人上傳的文獻、任免、重置密碼）
# 原本一件都沒留下痕跡。單人維護時無所謂，現在 admin 這一層可能不只一個人，
# 「事後查得出是誰按的」是這一層互不干涉那套規矩（見 views_admin.py 頂部）的
# 配套——規矩只約束了「能不能做」，審計才回答「做了沒有」。
#
# admin_name 存快照而非只存 id：操作者本人日後被刪號時 admin_id 會被 SET NULL，
# 若不留名字，那條記錄就退化成「某個已消失的人做了某事」，等於沒記。

def log_admin_action(conn, admin_id, admin_name, action, target_desc):
    """記一筆管理員操作。呼叫端一律在操作**成功之後**才呼叫——失敗/被守衛擋下的
    嘗試不進審計表（那會讓「表裏有這行」不再等於「這件事真的發生了」）。"""
    conn.execute(
        "INSERT INTO admin_audit_log (admin_id, admin_name, action, target_desc, created_at)"
        " VALUES (?,?,?,?,?)",
        (admin_id, admin_name, action, target_desc, now()),
    )


def list_admin_audit_log(conn, limit=200):
    return conn.execute(
        "SELECT * FROM admin_audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
