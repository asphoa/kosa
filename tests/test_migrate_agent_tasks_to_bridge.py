# -*- coding: utf-8 -*-
"""260811 Phase 3 T3.1：`scripts/migrate_agent_tasks_to_bridge.py` 的遷移邏輯
測試——灌一份**舊 shape**（260811 之前，agent_tasks／agent_worker_status 還
活在 kosa.db 裡那個 shape）的資料進臨時 kosa.db，跑遷移腳本，核對：

  ① 行數與欄位值搬到 bridge.db 之後完全一致（除了 owner_user_id 被統一改寫
     成 creator id、多了 tool='codex' 這兩處規格要求的例外）。
  ② kosa.db 的舊表被改名成 `agent_tasks_retired`／`agent_worker_status_retired`
     ，不是被砍掉，資料還在。
  ③ 再跑一次 main() 是乾淨的 no-op，不會重複插入——冪等靠「kosa.db 的
     agent_tasks 是否已經被改名過」這個守衛（見腳本 main() 開頭）。

⚠ 這裡的「舊 shape」是直接抄一份 260811 之前 `app/db.py` SCHEMA 裡
`agent_tasks`／`agent_worker_status` 的 CREATE TABLE 語句（那份定義已經隨這次
改動從 db.py 裡刪掉，這裡刻意保留一份凍結副本，代表「歷史上曾經真實存在過
的那個 shape」，不是從目前的程式碼動態取得——用來測遷移腳本的東西，不該跟
著遷移腳本本身的目標一起變動）。

⚠ 這個測試檔案刻意**不**經過 `app.db.get_db()`／`app.bridge_db.get_conn()`
建立測試用的資料庫——那兩者的實際檔案路徑是模組載入當下就從環境變量算好、
凍結在模組層級的（`config.DB_PATH`／`bridge_db.DB_PATH`），事後改
`os.environ` 不會讓它們重新指向別的路徑。用 raw sqlite3 直接對著臨時目錄
建 fixture，兩個獨立情境（①核心函式、②main() 完整流程 + 冪等）才能真正
互不干擾，不必訴諸 `importlib.reload()` 這種脆弱的手法（那個手法一開始
在開發這份測試時真的試過，會漏掉重新載入 `app.bridge_db` 自己的路徑變量，
導致②誤寫進①的資料庫——正是這裡改掉的理由）。

資料庫用臨時目錄；用 `importlib.util` 直接載入遷移腳本模組呼叫函式，不
shell out。"""
import importlib.util
import os, pathlib, sqlite3, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_CREATOR"] = "the_creator"
sys.path.insert(0, str(SITE))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


# ── 載入遷移腳本模組（import，不 shell out）──
_spec = importlib.util.spec_from_file_location(
    "migrate_agent_tasks_to_bridge", SITE / "scripts" / "migrate_agent_tasks_to_bridge.py")
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

from app import bridge_db  # noqa: E402


# ── 260811 之前 app/db.py 的 agent_tasks／agent_worker_status shape 凍結副本 ──
_OLD_SCHEMA = """
CREATE TABLE agent_tasks (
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
CREATE TABLE agent_worker_status (
    id              INTEGER PRIMARY KEY CHECK(id = 1),
    last_seen_at    TEXT NOT NULL,
    worker_host     TEXT,
    worker_version  TEXT,
    codex_version   TEXT,
    auth_ok         INTEGER NOT NULL DEFAULT 1,
    auth_checked_at TEXT,
    quota_used_today INTEGER NOT NULL DEFAULT 0,
    stale_results   INTEGER NOT NULL DEFAULT 0,
    note            TEXT
);
"""

# users 表只需要遷移腳本 `_lookup_creator_id()` 用得到的兩欄——刻意不照抄
# app/db.py 的完整 users schema，讓這個 fixture 只依賴遷移腳本真正讀到的
# 東西，不必跟著 db.py 的欄位變動一起維護。
_USERS_SCHEMA = """
CREATE TABLE users (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL
);
"""


def build_old_kosa_db(db_dir: pathlib.Path, creator_username: str, other_username: str):
    """在 db_dir/kosa.db 建出一份「260811 之前」的舊 shape，回傳
    (creator_id, other_id, kosa_db_path)。"""
    db_dir.mkdir(parents=True, exist_ok=True)
    kosa_db = db_dir / "kosa.db"
    conn = sqlite3.connect(kosa_db)
    conn.row_factory = sqlite3.Row
    conn.executescript(_USERS_SCHEMA)
    conn.executescript(_OLD_SCHEMA)
    with conn:
        conn.execute("INSERT INTO users (username) VALUES (?)", (creator_username,))
        conn.execute("INSERT INTO users (username) VALUES (?)", (other_username,))
    creator_id = conn.execute(
        "SELECT id FROM users WHERE username=?", (creator_username,)).fetchone()["id"]
    other_id = conn.execute(
        "SELECT id FROM users WHERE username=?", (other_username,)).fetchone()["id"]
    conn.close()
    return creator_id, other_id, kosa_db


print("═" * 20 + " ① 直接呼叫核心函式：核對行數與欄位值 " + "═" * 20)
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_migrate_agent_tasks_"))
creator_id, other_id, kosa_db_1 = build_old_kosa_db(_TMP, "the_creator", "someone_else")

conn = sqlite3.connect(kosa_db_1)
conn.row_factory = sqlite3.Row
with conn:
    # row 1：admin-origin，260809 之前建的行——owner_user_id 是 NULL（歷史
    # 事實：/admin/agent 建任務的路徑在 260811 之前從沒寫過這一欄）。
    conn.execute(
        """INSERT INTO agent_tasks (public_id, created_by, task_type, prompt, origin,
             owner_user_id, status, result, engine, exit_code, created_at, completed_at)
           VALUES ('pub-admin-1','the_creator','translate','translate this','admin',
             NULL,'done','translated text','codex-cli',0,'2026-08-01T00:00:00+00:00',
             '2026-08-01T00:01:00+00:00')"""
    )
    # row 2：roundtable-origin，owner_user_id 已經是 creator_id（260809 起
    # 圓桌任務一直都有帶這欄，且今天 local:codex 只對 creator 開放，實務上
    # 這欄恆為 creator id）。
    conn.execute(
        """INSERT INTO agent_tasks (public_id, created_by, task_type, prompt, origin,
             thread_id, participant_id, owner_user_id, status, created_at)
           VALUES ('pub-rt-1','the_creator','discuss','discuss this','roundtable',
             42, 7, ?, 'pending', '2026-08-09T00:00:00+00:00')""",
        (creator_id,),
    )
    # row 3：roundtable-origin，owner_user_id 故意設成另一個使用者的 id——
    # 模擬「萬一歷史上真的有不一致」這個邊界情況，驗證腳本會印警告、且仍
    # 照規格統一改寫成 creator id（不是保留原值、也不是靜默略過不印警告）。
    conn.execute(
        """INSERT INTO agent_tasks (public_id, created_by, task_type, prompt, origin,
             thread_id, participant_id, owner_user_id, status, created_at)
           VALUES ('pub-rt-2','the_creator','discuss','edge case row','roundtable',
             43, 8, ?, 'cancelled', '2026-08-09T01:00:00+00:00')""",
        (other_id,),
    )
    conn.execute(
        """INSERT INTO agent_worker_status
             (id, last_seen_at, worker_host, worker_version, codex_version,
              auth_ok, auth_checked_at, quota_used_today, stale_results, note)
           VALUES (1, '2026-08-10T12:00:00+00:00', 'old-mba', '0.9', 'codex-cli 0.140.0',
             1, '2026-08-10T12:00:00+00:00', 3, 0, NULL)"""
    )
conn.close()

kosa_conn = sqlite3.connect(kosa_db_1)
kosa_conn.row_factory = sqlite3.Row
check("kosa.db 遷移前確實有 agent_tasks 表", mig._table_exists(kosa_conn, "agent_tasks"))
looked_up_creator_id = mig._lookup_creator_id(kosa_conn)
check("_lookup_creator_id() 找到正確的 creator id", looked_up_creator_id == creator_id,
      (looked_up_creator_id, creator_id))

bridge_db_1 = _TMP / "bridge.db"
bconn = sqlite3.connect(bridge_db_1)
bconn.row_factory = sqlite3.Row
with bconn:
    bconn.executescript(bridge_db.SCHEMA)

src_n, warnings = mig.migrate_agent_tasks(kosa_conn, bconn, creator_id, dry_run=False)
bconn.commit()
check("來源行數為 3", src_n == 3, src_n)
check("恰好對 row 3（owner 不一致）印出一條警告", len(warnings) == 1, warnings)
check("警告內容提到不一致的那一行", "pub-rt-2" in warnings[0] if warnings else False, warnings)

ws_n = mig.migrate_worker_status(kosa_conn, bconn, dry_run=False)
bconn.commit()
check("worker_status 行數為 1", ws_n == 1, ws_n)

dest_rows = {r["public_id"]: r for r in bconn.execute("SELECT * FROM agent_tasks ORDER BY id")}
check("bridge.db 裡有全部 3 筆", len(dest_rows) == 3, list(dest_rows))

r1 = dest_rows.get("pub-admin-1")
check("row1（admin-origin，原本 owner_user_id=NULL）owner 被回填成 creator id",
      r1 is not None and r1["owner_user_id"] == creator_id, r1 and dict(r1))
check("row1 的 tool 欄位被寫成 'codex'", r1 is not None and r1["tool"] == "codex", r1 and dict(r1))
check("row1 的其餘欄位原樣搬過來（result）", r1 is not None and r1["result"] == "translated text")
check("row1 的其餘欄位原樣搬過來（status）", r1 is not None and r1["status"] == "done")

r2 = dest_rows.get("pub-rt-1")
check("row2（roundtable-origin，原本就是 creator id）owner 仍是 creator id",
      r2 is not None and r2["owner_user_id"] == creator_id, r2 and dict(r2))
check("row2 的 thread_id/participant_id linkage 原樣搬過來",
      r2 is not None and r2["thread_id"] == 42 and r2["participant_id"] == 7)

r3 = dest_rows.get("pub-rt-2")
check("row3（原本 owner 是另一個使用者）也被統一改寫成 creator id（規格要求，不是保留原值）",
      r3 is not None and r3["owner_user_id"] == creator_id, r3 and dict(r3))

ws_row = bconn.execute("SELECT * FROM agent_worker_status WHERE id=1").fetchone()
check("agent_worker_status 的內容原樣搬過來", ws_row is not None and ws_row["worker_host"] == "old-mba",
      ws_row and dict(ws_row))

bconn.close()
kosa_conn.close()


print("\n" + "═" * 20 + " ② main()（不 shell out，直接呼叫）：完整流程 + 改名 " + "═" * 20)
_TMP2 = pathlib.Path(tempfile.mkdtemp(prefix="kosa_migrate_agent_tasks_main_"))
creator_id2, _other2, kosa_db_2 = build_old_kosa_db(_TMP2, "the_creator", "someone_else2")
conn2 = sqlite3.connect(kosa_db_2)
with conn2:
    conn2.execute(
        """INSERT INTO agent_tasks (public_id, created_by, task_type, prompt, origin,
             owner_user_id, status, created_at)
           VALUES ('pub-main-1','the_creator','translate','x','admin',
             NULL,'pending','2026-08-01T00:00:00+00:00')"""
    )
    conn2.execute(
        """INSERT INTO agent_worker_status (id, last_seen_at) VALUES (1, '2026-08-01T00:00:00+00:00')"""
    )
conn2.close()

sys.argv = ["migrate_agent_tasks_to_bridge.py", "--db-dir", str(_TMP2)]
mig.main()

kosa_conn2 = sqlite3.connect(kosa_db_2)
kosa_conn2.row_factory = sqlite3.Row
check("main() 執行後：kosa.db 的 agent_tasks 已改名成 agent_tasks_retired（不是被刪除）",
      mig._table_exists(kosa_conn2, "agent_tasks_retired"))
check("main() 執行後：kosa.db 已經沒有名為 agent_tasks 的表了",
      not mig._table_exists(kosa_conn2, "agent_tasks"))
check("main() 執行後：agent_worker_status 也改名成 agent_worker_status_retired",
      mig._table_exists(kosa_conn2, "agent_worker_status_retired"))
retired_rows = kosa_conn2.execute("SELECT COUNT(*) c FROM agent_tasks_retired").fetchone()["c"]
check("改名後的舊表資料還在（1 筆），不是被清空", retired_rows == 1, retired_rows)
kosa_conn2.close()

bridge_db_2 = _TMP2 / "bridge.db"
check("main() 執行後：bridge.db 檔案確實在 --db-dir 指定的目錄下生成（不是跑去別處）",
      bridge_db_2.exists(), bridge_db_2)
bconn2 = sqlite3.connect(bridge_db_2)
bconn2.row_factory = sqlite3.Row
bridge_count_1 = bconn2.execute("SELECT COUNT(*) c FROM agent_tasks").fetchone()["c"]
check("main() 之後 bridge.db 有恰好 1 筆", bridge_count_1 == 1, bridge_count_1)
migrated_row = bconn2.execute("SELECT * FROM agent_tasks WHERE public_id='pub-main-1'").fetchone()
check("main() 遷過去的那一筆 owner_user_id 是 creator id",
      migrated_row is not None and migrated_row["owner_user_id"] == creator_id2,
      migrated_row and dict(migrated_row))
bconn2.close()


print("\n" + "═" * 20 + " ③ 再跑一次 main()：冪等，不重複插入 " + "═" * 20)
mig.main()  # 第二次，同一份 sys.argv（--db-dir 指向同一個 _TMP2）

kosa_conn3 = sqlite3.connect(kosa_db_2)
kosa_conn3.row_factory = sqlite3.Row
check("第二次 main() 之後，kosa.db 仍然只有 agent_tasks_retired（沒有被重新建出 agent_tasks）",
      not mig._table_exists(kosa_conn3, "agent_tasks")
      and mig._table_exists(kosa_conn3, "agent_tasks_retired"))
kosa_conn3.close()

bconn3 = sqlite3.connect(bridge_db_2)
bconn3.row_factory = sqlite3.Row
bridge_count_2 = bconn3.execute("SELECT COUNT(*) c FROM agent_tasks").fetchone()["c"]
check("第二次 main() 之後 bridge.db 仍然只有 1 筆（沒有重複插入）",
      bridge_count_2 == bridge_count_1, (bridge_count_1, bridge_count_2))
bconn3.close()

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP} 與 {_TMP2}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
