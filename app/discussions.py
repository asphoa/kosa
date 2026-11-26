# -*- coding: utf-8 -*-
"""AI 逐頌討論面板的存儲層——260804a §2.5 設計：對話是用戶資料，不是快取。

獨立 SQLite（data/discussions.db），做法沿用 ai_cache.py 的既定模式（同一個
config.DB_PATH.parent 目錄、同樣被 deploy/sync.sh 的 --exclude '/data/' 排除，
只活在伺服器本機）——理由同樣是「不動 kosa.db 共用 SCHEMA 字串，減少多處
同時改同一檔案互踩的風險」，且鍵型與語義都跟 kosa.db 的帳號資料不同（一鍵
多線程多訊息，不是一鍵一值）。
"""
import sqlite3
import time
from pathlib import Path

from . import config

DATA_DIR = config.DB_PATH.parent
DB_PATH = DATA_DIR / "discussions.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  book_id TEXT NOT NULL,
  sent_i  INTEGER NOT NULL,
  title   TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_threads_user ON threads(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_threads_verse ON threads(user_id, book_id, sent_i);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK(role IN ('user','assistant')),
  content TEXT NOT NULL,
  engine TEXT,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE TABLE IF NOT EXISTS daily_usage (
  user_id INTEGER NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS byok_usage (
  user_id INTEGER NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS participants (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id   INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  name        TEXT NOT NULL,
  engine_spec TEXT NOT NULL,
  color_idx   INTEGER NOT NULL DEFAULT 0,
  created_at  REAL NOT NULL,
  removed_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_participants_thread ON participants(thread_id);
CREATE TABLE IF NOT EXISTS scope_items (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id  INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL DEFAULT 'canon',  -- 'canon' | 'source'
  book_id    TEXT,                            -- kind='canon' 時必填
  source_id  INTEGER,                         -- kind='source' 時指向 kosa.db 的 user_sources.id
  s          INTEGER NOT NULL,   -- 'canon'=句號(0-based)；'source'=抽取文字的字符偏移
  n          INTEGER NOT NULL,   -- 句數 or 字符數
  label      TEXT NOT NULL,      -- 'MBh, 3, 61' / 'Nala（全書）' / 'Hiltebeitel 2001 · pp.88-130'
  focus      INTEGER NOT NULL DEFAULT 1,  -- F3：1=直讀焦點，0=僅摘要在場
  added_at   REAL NOT NULL,
  removed_at REAL              -- 軟移除，同 participants 手法
);
CREATE INDEX IF NOT EXISTS idx_scope_items_thread ON scope_items(thread_id);
"""

MAX_RT_PARTICIPANTS = 5
RT_COLORS = ['#5B4FC7', '#0E7C7B', '#A64D79', '#B4552D', '#557A46']

DEFAULT_DAILY_QUOTA = 30
# 260805a §7：BYOK 完全不計 daily_usage(自帶金鑰=解除配額,260804c §1.4-3 的
# 核心激勵,不能動)——但要有一個防濫用硬上限,不是細粒度限流,純粹防失控腳本。
BYOK_ABUSE_CAP = 300


def _migrate(conn):
    """260805b §3.2：executescript 的 CREATE TABLE IF NOT EXISTS 不會給既有表加列，
    這裡補冪等遷移——messages 加 participant_id，圓桌訊息指到席位，主持人/單 AI
    訊息維持 NULL。role 的 CHECK('user','assistant') 刻意不動：圓桌 AI 訊息仍是
    role='assistant'，只是多帶 participant_id 指到哪個席位。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
    if "participant_id" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN "
                     "participant_id INTEGER REFERENCES participants(id)")
    # 260806c CP1-1：threads 加 scope／scope_label——舊行 scope 預設 'verse'，
    # 語義與現狀完全等價（book_id+sent_i 一如既往）；sent_i 的 NOT NULL 約束動不了
    # （SQLite ALTER 不能改約束，整表重建對已上線帳號資料風險不値），非 verse 範圍
    # 取 sent_i=-1 哨兵，見 marks_for_book 的對應過濾。
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(threads)")}
    if "scope" not in tcols:
        conn.execute("ALTER TABLE threads ADD COLUMN scope TEXT NOT NULL DEFAULT 'verse'")
        conn.execute("ALTER TABLE threads ADD COLUMN scope_label TEXT")
    # 260808：messages 加 truncated——這則 AI 回覆是不是撞到模型輸出長度上限
    # 被腰斬的。舊行預設 0 並不是「已查證完整」，而是「本欄位上線前不可考」：
    # 上線前存下的截斷回覆沒有任何痕跡可以回溯標記，這一點必須講明，不能讓
    # 一整欄 0 被日後的人讀成「歷史記錄全部乾淨」。
    if "truncated" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN "
                     "truncated INTEGER NOT NULL DEFAULT 0")
    # 260809：local:codex 席位的非同步失敗要有地方放。不能只存在前端（關頁就
    # 消失，回到 kosa-agent 橋接方案早期被否決的同一個洞），也不能塞進正常的
    # role='assistant' 訊息（重載後跟真的模型輸出在資料層完全無法區分,踩中
    # CLAUDE.md「無 provenance 的單元算失敗」原則）。NULL=非失敗記錄（含全部
    # 舊行、其他引擎的正常回覆）；非 NULL=失敗記錄，值是機讀短碼
    # （'error_timeout'/'error_auth'/... 對應 agent_tasks.status，見
    # app/roundtable.py 的 _reconcile）。
    if "failure_kind" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN failure_kind TEXT")
    # 260811 Phase 2 T2.1：模組發起的線程──module_id 是純溯源（跨庫指到
    # kosa.db 的 ai_modules.id，兩個獨立 SQLite 檔案無法建外鍵，孤兒引用容忍
    # 由應用層處理，同 agent_tasks.thread_id 那條既有先例）；module_instruction
    # 是**快照**，不是活引用——寫入時機是 /start 那一刻，之後模組被編輯或刪除
    # 都不會回頭改動已經開始的線程（見 app/views_modules.py 的 /start 端點與
    # tests/test_modules.py 的快照不變式測試）。
    if "module_id" not in tcols:
        conn.execute("ALTER TABLE threads ADD COLUMN module_id INTEGER")
        conn.execute("ALTER TABLE threads ADD COLUMN module_instruction TEXT")
    # 260811 Phase 3 T3.5：跨庫和解（bridge.db 的 agent_tasks → discussions.db
    # 的 messages）的冪等錨點。舊版和解是「先在 bridge.db 標定案、再寫
    # messages」（見 app/views_roundtable.py 舊版 _reconcile()），若進程剛好
    # 死在兩步中間，那則回覆就永久遺失——這一欄＋下面的 partial UNIQUE index
    # 讓和解可以反過來做「先寫、寫失敗當作已寫過、最後才標定案」：把
    # agent_tasks.public_id 原樣存進來，唯一索引保證同一個 public_id 不可能
    # 被寫進兩則 messages，重試因此天然冪等（撞到 IntegrityError＝已經寫過，
    # 不是錯誤）。NULL＝這則訊息不是 local:<tool> 非同步任務的回覆（含全部
    # 舊行、其他引擎的正常回覆、主持人發言）——partial index 的 WHERE 子句
    # 把這些排除在唯一性約束之外，彼此本來就沒有「同一個 public_id」這回事。
    if "agent_public_id" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN agent_public_id TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_agent_pid "
        "ON messages(agent_public_id) WHERE agent_public_id IS NOT NULL"
    )


def get_conn() -> sqlite3.Connection:
    """只開連接、設 PRAGMA，**不建表也不遷移**。

    ⚠ 這裏原本每次呼叫（＝每個請求，討論面板一個請求可能開好幾次）都跑一遍
    executescript(SCHEMA) + _migrate()。那意味着每個請求都在對 sqlite_master 做
    十幾次 CREATE TABLE IF NOT EXISTS、對每張表跑 PRAGMA table_info，還可能在
    並發下同時試圖 ALTER TABLE——白花錢，且把一件本該只發生一次的結構變更
    暴露在多線程競態裏。照 db.py 的既定分工改正：建表/遷移歸 init_db()，
    由 create_app() 在單線程啓動時跑一次；get_conn() 只負責連接。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 260806 補：討論/圓桌功能是本站並發寫入密度最高的一張表，不開 WAL 首當其衝。
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    """建表＋冪等遷移，**只在 create_app() 啓動時跑一次**（對照 db.init_db）。"""
    conn = get_conn()
    try:
        with conn:
            conn.executescript(SCHEMA)
            _migrate(conn)
    finally:
        conn.close()


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def usage_today(conn, user_id) -> int:
    row = conn.execute(
        "SELECT n FROM daily_usage WHERE user_id=? AND day=?", (user_id, _today())
    ).fetchone()
    return row["n"] if row else 0


def bump_usage(conn, user_id, by=1):
    day = _today()
    with conn:
        conn.execute(
            "INSERT INTO daily_usage (user_id, day, n) VALUES (?,?,?) "
            "ON CONFLICT(user_id, day) DO UPDATE SET n = n + excluded.n",
            (user_id, day, by),
        )


def remaining_today(conn, user_id, quota=DEFAULT_DAILY_QUOTA) -> int:
    return max(0, quota - usage_today(conn, user_id))


def byok_usage_today(conn, user_id) -> int:
    row = conn.execute(
        "SELECT n FROM byok_usage WHERE user_id=? AND day=?", (user_id, _today())
    ).fetchone()
    return row["n"] if row else 0


def byok_under_abuse_cap(conn, user_id, cap=BYOK_ABUSE_CAP) -> bool:
    return byok_usage_today(conn, user_id) < cap


def bump_byok_usage(conn, user_id, tokens_in=0, tokens_out=0):
    day = _today()
    with conn:
        conn.execute(
            "INSERT INTO byok_usage (user_id, day, n, tokens_in, tokens_out) VALUES (?,?,1,?,?) "
            "ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1, "
            "tokens_in = tokens_in + excluded.tokens_in, tokens_out = tokens_out + excluded.tokens_out",
            (user_id, day, tokens_in, tokens_out),
        )


def create_thread(conn, user_id, book_id, sent_i, title):
    ts = time.time()
    with conn:
        cur = conn.execute(
            "INSERT INTO threads (user_id, book_id, sent_i, title, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (user_id, book_id, sent_i, title[:60], ts, ts),
        )
    return cur.lastrowid


def touch_thread(conn, thread_id):
    with conn:
        conn.execute("UPDATE threads SET updated_at=? WHERE id=?", (time.time(), thread_id))


def get_thread(conn, user_id, thread_id):
    return conn.execute(
        "SELECT * FROM threads WHERE id=? AND user_id=?", (thread_id, user_id)
    ).fetchone()


def list_threads_for_verse(conn, user_id, book_id, sent_i, limit=20):
    return conn.execute(
        "SELECT * FROM threads WHERE user_id=? AND book_id=? AND sent_i=? "
        "ORDER BY updated_at DESC LIMIT ?",
        (user_id, book_id, sent_i, limit),
    ).fetchall()


def list_all_threads(conn, user_id, limit=200):
    return conn.execute(
        "SELECT * FROM threads WHERE user_id=? ORDER BY updated_at DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()


def delete_thread(conn, user_id, thread_id):
    with conn:
        conn.execute("DELETE FROM threads WHERE id=? AND user_id=?", (thread_id, user_id))


def delete_all_for_user(conn, user_id) -> dict:
    """刪號時清掉這個用戶在 discussions.db 的全部資料。由 db.delete_user() 呼叫。

    discussions.db 是獨立檔案，kosa.db 刪掉 users 那一行**不會**、也不可能連帶
    影響到這裏（跨檔案沒有外鍵）。不清就是永久孤兒：線程、對話全文、席位、
    範圍引用、每日配額計數，全部留着，而且 user_id 還可能被日後新註冊的帳號
    重用（AUTOINCREMENT 只保證單調，不保證不重用已刪 id 之外的號段——實際上
    users 表用的就是 AUTOINCREMENT，重用風險低，但「舊帳號的私人對話掛在新
    帳號名下」這種事不能靠運氣避免）。

    子表（messages/participants/scope_items）在 SCHEMA 裏確實有
    `REFERENCES threads(id) ON DELETE CASCADE`，且 get_conn 有開 foreign_keys，
    照理刪 threads 就會連帶清掉——但這裏仍**顯式**各刪一次：cascade 依賴
    「連接上 PRAGMA 有開」這個運行期條件，一旦哪天有人開了條沒設 PRAGMA 的
    連接來呼叫本函式，靜默漏刪不會有任何症狀。刪乾淨這件事不值得押在一個
    運行期開關上，多幾句 DELETE 的代價是零。

    回傳各表刪除行數，供呼叫端記錄/核對。
    """
    counts = {}
    sub = "SELECT id FROM threads WHERE user_id = ?"
    with conn:
        for table in ("messages", "participants", "scope_items"):
            cur = conn.execute(f"DELETE FROM {table} WHERE thread_id IN ({sub})", (user_id,))
            counts[table] = cur.rowcount
        for table in ("threads", "daily_usage", "byok_usage"):
            cur = conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            counts[table] = cur.rowcount
    return counts


def add_message(conn, thread_id, role, content, engine=None, participant_id=None,
                truncated=False, failure_kind=None, agent_public_id=None):
    """truncated（260808）：這則 AI 回覆撞到模型輸出長度上限、內容不完整。
    寫進獨立欄位而不是只靠正文裡那行警告——正文警告是給人看的（會被複製、
    匯出、釘選一起帶走），欄位是給程式看的（線程重載時前端據此加樣式，
    日後要統計/清理也有得查）。兩層都要，缺一層就會有一個角度看不見降級。

    failure_kind（260809）：這則「訊息」其實是 local:<tool> 非同步任務失敗的
    記錄，不是模型的真實輸出。呼叫端（app/views_roundtable.py 的 _reconcile）
    必須在這種情況下把 content 寫成人類可讀的失敗說明，**不是**憑空編造一個
    看起來像回覆的內容——這條紀律靠呼叫端遵守，這個函式只負責如實落庫拿到
    的值。

    agent_public_id（260811 T3.5）：這則訊息若是跨庫和解寫回的，帶上
    bridge.db 那筆 agent_tasks 的 public_id——這是和解冪等的唯一錨點，見
    上方 _migrate() 對 idx_messages_agent_pid 這個 partial UNIQUE index 的
    說明。呼叫端在非和解場景（主持人發言、BYOK 同步回覆）一律不傳，維持
    NULL，這個函式不替呼叫端判斷「這是不是和解寫入」，只負責如實落庫。

    ⚠ 呼叫端若傳了非 NULL 的 agent_public_id 而該值已存在於別的行，這個
    INSERT 會拋 `sqlite3.IntegrityError`——這是刻意的（唯一索引的全部意義
    就在這裡），呼叫端必須接住它當成「已經寫過，不是錯誤」，不能讓它變成
    使用者看到的 500。"""
    ts = time.time()
    with conn:
        conn.execute(
            "INSERT INTO messages (thread_id, role, content, engine, participant_id, "
            "truncated, failure_kind, agent_public_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (thread_id, role, content, engine, participant_id, 1 if truncated else 0,
             failure_kind, agent_public_id, ts),
        )
        conn.execute("UPDATE threads SET updated_at=? WHERE id=?", (ts, thread_id))


def list_messages(conn, thread_id):
    return conn.execute(
        "SELECT * FROM messages WHERE thread_id=? ORDER BY id", (thread_id,)
    ).fetchall()


def marks_for_book(conn, user_id, book_id):
    """該書有討論記錄的句號集合（供句旁圓點，reader 一次拉全書）。260806c CP1-3：
    章/書級線程的 sent_i 是 -1 哨兵（非真實句號），必須濾掉，否則會往句旁紫點
    注入一個不存在的第 -1 句。"""
    rows = conn.execute(
        "SELECT DISTINCT sent_i FROM threads WHERE user_id=? AND book_id=? AND sent_i >= 0",
        (user_id, book_id),
    ).fetchall()
    return [r["sent_i"] for r in rows]


def scope_ranges_for_book(conn, user_id, book_id):
    """260806c CP5-5：章節切換器紫點的範圍版擴充——回傳這本書底下用戶已開過的所有
    非 verse 範圍線程對這本書覆蓋到的 (s,n) 原始區間。分類成「哪幾章」還是「整書」
    交給前端判（前端才有 CHAPTERS 邊界跟 DATA.length，後端故意不重複那份知識）；
    跨書（set）線程裡剛好含這本書的 item 一併回傳——用戶在跨書討論裡讀過這本書的
    這段，紫點沒理由不亮。查 scope_items 而非 threads 本身，範圍的真正邊界記在
    items 上。"""
    rows = conn.execute(
        """SELECT si.s, si.n FROM scope_items si
           JOIN threads t ON t.id = si.thread_id
           WHERE t.user_id=? AND si.book_id=? AND si.kind='canon' AND si.removed_at IS NULL
             AND t.scope IN ('chapter','book','set')""",
        (user_id, book_id),
    ).fetchall()
    return [(r["s"], r["n"]) for r in rows]


# ---- 圓桌（260805b）----

def create_roundtable(conn, user_id, book_id, sent_i, title, participants,
                       scope="verse", scope_label=None, items=None):
    """建線程＋批量入席，同一事務。260805b §3.4：圓桌線程經顯式邀請確認才建，
    零訊息的圓桌是配置不是垃圾，不套用 260805a 的「不留空殼線程」紀律。
    participants：[{"name":str,"engine_spec":str}, ...]，最多 MAX_RT_PARTICIPANTS。

    260806c CP4-1：scope／items 為選填，預設 'verse' 保持舊行為零改動——範圍軸
    （看什麼文本）與座位軸（誰在場）正交（260806a §1.3），圓桌線程一樣可以是
    章級/跨書，只是多帶 scope_items，發言權機制本身完全不用碰。"""
    ts = time.time()
    with conn:
        cur = conn.execute(
            "INSERT INTO threads (user_id, book_id, sent_i, title, scope, scope_label, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (user_id, book_id, sent_i, title[:60], scope, scope_label, ts, ts),
        )
        thread_id = cur.lastrowid
        for idx, p in enumerate(participants[:MAX_RT_PARTICIPANTS]):
            conn.execute(
                "INSERT INTO participants (thread_id, name, engine_spec, color_idx, created_at) "
                "VALUES (?,?,?,?,?)",
                (thread_id, p["name"][:40], p["engine_spec"], idx % len(RT_COLORS), ts),
            )
        for it in (items or []):
            conn.execute(
                "INSERT INTO scope_items (thread_id, kind, book_id, source_id, s, n, label, focus, added_at) "
                "VALUES (?,?,?,?,?,?,?,1,?)",
                (thread_id, it.get("kind", "canon"), it.get("book_id"), it.get("source_id"),
                 it["s"], it["n"], it["label"], ts),
            )
    return thread_id


def set_thread_module(conn, thread_id, module_id, module_instruction):
    """260811 Phase 2 T2.3：模組發起的線程──寫入來源模組 id（純溯源）與
    **快照**指令（見上方 _migrate 對這兩欄的說明）。呼叫端是
    app/views_modules.py 的 /start 端點，且只在建線程當下呼叫一次——沒有任何
    路徑會在線程建立後回頭更新這一欄，這正是「快照不是活引用」不變式的落實處。"""
    with conn:
        conn.execute(
            "UPDATE threads SET module_id=?, module_instruction=? WHERE id=?",
            (module_id, module_instruction, thread_id),
        )


def add_participant(conn, thread_id, name, engine_spec):
    ts = time.time()
    active = list_participants(conn, thread_id, include_removed=False)
    if len(active) >= MAX_RT_PARTICIPANTS:
        raise ValueError(f"已達上限 {MAX_RT_PARTICIPANTS} 席")
    used_colors = {p["color_idx"] for p in active}
    color_idx = next((i for i in range(len(RT_COLORS)) if i not in used_colors), 0)
    with conn:
        cur = conn.execute(
            "INSERT INTO participants (thread_id, name, engine_spec, color_idx, created_at) "
            "VALUES (?,?,?,?,?)",
            (thread_id, name[:40], engine_spec, color_idx, ts),
        )
    return cur.lastrowid


def remove_participant(conn, thread_id, participant_id):
    """軟退席：訊息表引用 participant_id，硬刪會讓舊發言者名/色失聯（260805b §3.1）。"""
    with conn:
        conn.execute(
            "UPDATE participants SET removed_at=? WHERE id=? AND thread_id=?",
            (time.time(), participant_id, thread_id),
        )


def list_participants(conn, thread_id, include_removed=True):
    if include_removed:
        return conn.execute(
            "SELECT * FROM participants WHERE thread_id=? ORDER BY id", (thread_id,)
        ).fetchall()
    return conn.execute(
        "SELECT * FROM participants WHERE thread_id=? AND removed_at IS NULL ORDER BY id",
        (thread_id,),
    ).fetchall()


def get_participant(conn, thread_id, participant_id):
    return conn.execute(
        "SELECT * FROM participants WHERE id=? AND thread_id=?", (participant_id, thread_id)
    ).fetchone()


def is_roundtable(conn, thread_id) -> bool:
    row = conn.execute(
        "SELECT 1 FROM participants WHERE thread_id=? LIMIT 1", (thread_id,)
    ).fetchone()
    return row is not None


# ---- 範圍（260806a/c：頌／章／整書／跨書統一表示）----

def create_scoped_thread(conn, user_id, book_id, sent_i, title, scope, scope_label, items):
    """260806a §1.1：章/整書/跨書線程——items 為 scope_items 行的字典列表
    [{"kind":"canon"|"source","book_id":...,"source_id":...,"s":...,"n":...,"label":...}, ...]。
    scope != 'verse' 時呼叫端應傳 sent_i=-1（哨兵，見 marks_for_book 的過濾）。"""
    ts = time.time()
    with conn:
        cur = conn.execute(
            "INSERT INTO threads (user_id, book_id, sent_i, title, scope, scope_label, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (user_id, book_id, sent_i, title[:60], scope, scope_label, ts, ts),
        )
        thread_id = cur.lastrowid
        for it in items:
            conn.execute(
                "INSERT INTO scope_items (thread_id, kind, book_id, source_id, s, n, label, focus, added_at) "
                "VALUES (?,?,?,?,?,?,?,1,?)",
                (thread_id, it.get("kind", "canon"), it.get("book_id"), it.get("source_id"),
                 it["s"], it["n"], it["label"], ts),
            )
    return thread_id


def add_scope_item(conn, thread_id, item):
    ts = time.time()
    with conn:
        cur = conn.execute(
            "INSERT INTO scope_items (thread_id, kind, book_id, source_id, s, n, label, focus, added_at) "
            "VALUES (?,?,?,?,?,?,?,1,?)",
            (thread_id, item.get("kind", "canon"), item.get("book_id"), item.get("source_id"),
             item["s"], item["n"], item["label"], ts),
        )
    return cur.lastrowid


def remove_scope_item(conn, thread_id, item_id):
    """軟移除：訊息 transcript 留痕需要引用被移除項的 label（260806a §1.2）。"""
    with conn:
        conn.execute(
            "UPDATE scope_items SET removed_at=? WHERE id=? AND thread_id=?",
            (time.time(), item_id, thread_id),
        )


def list_scope_items(conn, thread_id, include_removed=True):
    if include_removed:
        return conn.execute(
            "SELECT * FROM scope_items WHERE thread_id=? ORDER BY id", (thread_id,)
        ).fetchall()
    return conn.execute(
        "SELECT * FROM scope_items WHERE thread_id=? AND removed_at IS NULL ORDER BY id",
        (thread_id,),
    ).fetchall()


def set_scope_item_focus(conn, thread_id, item_id, focus):
    """260806a §2.3：F3 聚焦交互——主持人顯式把某 item 收進/移出直讀焦點。"""
    with conn:
        conn.execute(
            "UPDATE scope_items SET focus=? WHERE id=? AND thread_id=?",
            (1 if focus else 0, item_id, thread_id),
        )
