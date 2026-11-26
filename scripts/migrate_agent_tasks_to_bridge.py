#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""260811 Phase 3 T3.1：把 `agent_tasks`／`agent_worker_status` 兩張表從 kosa.db
遷移到獨立的 bridge.db（見 app/bridge_db.py）。

⚠ 與架構指南 T3.1 原始描述的一處出入，先講清楚：指南假設這兩張表原本活在
`discussions.db`，實際踏查 `app/db.py` 發現它們一直活在 `kosa.db`（帳號庫）
裡——260809 加的 `owner_user_id`/`thread_id`/`participant_id` 三個圓桌
linkage 欄位本身就是證據：那些欄位跨庫指向 `discussions.db`，若這兩張表
本身就在 `discussions.db` 裡，這幾個「跨庫指標」欄位就沒有意義。本腳本因此
改為 **kosa.db → bridge.db**，`discussions.db` 完全不碰。

流程：
  1. 讀 kosa.db 的 `agent_tasks`／`agent_worker_status` 全部行。
  2. 查出 creator 的 user id（`app.config.CREATOR_USERNAME`）。
  3. 寫進 bridge.db：`owner_user_id` 一律設成 creator id（既有非 NULL 值——
     只有圓桌來源的任務有——若跟 creator id 不同會印出警告，不靜默覆蓋掉這個
     事實，但仍照架構指南要求統一改寫成 creator id：只有 local:codex 存在、
     且它恆為 creator-gated 的今天，這個覆寫在資料上不會真的改變任何東西），
     `tool` 一律 'codex'。
  4. 核對兩邊行數一致，不一致就中止、不執行第 5 步（舊表原樣保留，可安全
     重跑或人工排查）。
  5. 非 dry-run 且核對通過時，把 kosa.db 的舊兩張表改名為 `agent_tasks_retired`／
     `agent_worker_status_retired`（改名，不刪除——這個站的既有備份紀律是
     「絕不摧毀，永遠留一條復原路徑」）。

冪等：以「kosa.db 裡是否還存在名為 `agent_tasks` 的表（非 `_retired`）」為
守衛——已經改名過的庫，第二次執行會在最開頭就偵測到並直接跳出，不會重複搬
一次。額外再加一道防線：若 bridge.db 的 `agent_tasks` 已經有資料，也拒絕
重複插入（防止「kosa.db 改名成功但上次執行中途被殺、沒能記錄」這種不一致
狀態下的重複寫入）。

執行前務必先備份兩個資料庫檔案（見下方 `main()`，同
`scripts/fix_batch_engine_specs.py` 的做法）。

用法：
    python3 scripts/migrate_agent_tasks_to_bridge.py [--db-dir DIR] [--dry-run]

--db-dir 預設讀 KOSA_DB 所在目錄（跟 app/config.py 同一套慣例）；
--dry-run 只印出會改幾筆，不寫入、不改名。
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE))


def _backup(path: Path) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = path.with_name(f"{path.name}.bak-{ts}")
    shutil.copy2(path, dst)
    return dst


def _table_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _lookup_creator_id(kosa_conn):
    from app import config
    row = kosa_conn.execute(
        "SELECT id FROM users WHERE lower(username) = ?", (config.CREATOR_USERNAME,)
    ).fetchone()
    if row is None:
        raise RuntimeError(
            f"找不到 creator 帳號（KOSA_CREATOR={config.CREATOR_USERNAME!r}）於 "
            "users 表，無法決定 owner_user_id，中止。"
        )
    return row["id"]


# 兩張表要搬的欄位——逐一列出而不是 `SELECT *`，理由：欄位順序/存在性要跟
# bridge.db 的 INSERT 語句手動對齊，`SELECT *` 一旦來源表欄位順序跟預期不同
# （例如未來又有人在中間插入一欄）會靜默錯位，逐一列名讓這種錯位在執行期
# 直接撞 sqlite3.OperationalError（欄位不存在），而不是悄悄把值填錯位置。
_AGENT_TASKS_COLS = [
    "id", "public_id", "created_by", "task_type", "prompt",
    "origin", "thread_id", "participant_id", "owner_user_id", "delivered_at",
    "status", "attempt", "lease_token", "lease_expires_at",
    "result", "failure_kind", "failure_detail",
    "engine", "engine_version", "model", "reasoning_effort", "sandbox_mode",
    "config_hash", "exit_code", "duration_ms", "result_bytes",
    "created_at", "claimed_at", "completed_at",
]

_WORKER_STATUS_COLS = [
    "id", "last_seen_at", "worker_host", "worker_version", "codex_version",
    "auth_ok", "auth_checked_at", "quota_used_today", "stale_results", "note",
]


def migrate_agent_tasks(kosa_conn, bridge_conn, creator_id: int, dry_run: bool) -> tuple:
    """回傳 (來源行數, 警告清單)。實際寫入（非 dry-run）時，owner_user_id
    一律覆寫成 creator_id、tool 一律寫 'codex'，見模組頂部第 3 步的說明。"""
    rows = kosa_conn.execute(
        f"SELECT {', '.join(_AGENT_TASKS_COLS)} FROM agent_tasks ORDER BY id"
    ).fetchall()
    warnings = []
    for r in rows:
        if r["owner_user_id"] is not None and r["owner_user_id"] != creator_id:
            warnings.append(
                f"agent_tasks.id={r['id']}（public_id={r['public_id']}）的既有 "
                f"owner_user_id={r['owner_user_id']} 不等於 creator id={creator_id}——"
                "仍依規格統一改寫成 creator id；原值本身不會被保留，上線前請"
                "確認這不代表歷史上曾經有非 creator 的任務擁有者。"
            )
    if not dry_run:
        cols_sql = ", ".join(_AGENT_TASKS_COLS) + ", tool"
        placeholders = ", ".join("?" * (len(_AGENT_TASKS_COLS) + 1))
        owner_idx = _AGENT_TASKS_COLS.index("owner_user_id")
        for r in rows:
            values = [r[c] for c in _AGENT_TASKS_COLS]
            values[owner_idx] = creator_id
            values.append("codex")
            bridge_conn.execute(
                f"INSERT INTO agent_tasks ({cols_sql}) VALUES ({placeholders})", values
            )
    return len(rows), warnings


def migrate_worker_status(kosa_conn, bridge_conn, dry_run: bool) -> int:
    rows = kosa_conn.execute(
        f"SELECT {', '.join(_WORKER_STATUS_COLS)} FROM agent_worker_status"
    ).fetchall()
    if not dry_run:
        cols_sql = ", ".join(_WORKER_STATUS_COLS)
        placeholders = ", ".join("?" * len(_WORKER_STATUS_COLS))
        for r in rows:
            bridge_conn.execute(
                f"INSERT INTO agent_worker_status ({cols_sql}) VALUES ({placeholders})",
                [r[c] for c in _WORKER_STATUS_COLS],
            )
    return len(rows)


def retire_old_tables(kosa_conn) -> None:
    """改名，不刪除——保留復原路徑。呼叫端必須先核過行數對得上才呼叫這個。"""
    kosa_conn.execute("ALTER TABLE agent_tasks RENAME TO agent_tasks_retired")
    kosa_conn.execute("ALTER TABLE agent_worker_status RENAME TO agent_worker_status_retired")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-dir", default=None,
                     help="預設讀 KOSA_DB 環境變數所在目錄，否則用 app/data")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.db_dir:
        db_dir = Path(args.db_dir)
    else:
        from app import config
        db_dir = config.DB_PATH.parent

    kosa_db = db_dir / "kosa.db"
    bridge_db_path = db_dir / "bridge.db"

    if not kosa_db.exists():
        print(f"找不到 {kosa_db}，中止（未確認資料庫位置前不動手）")
        sys.exit(1)

    kosa_conn = sqlite3.connect(kosa_db)
    kosa_conn.row_factory = sqlite3.Row

    # ── 冪等守衛①：kosa.db 的 agent_tasks 是否已經被改名過 ──
    if not _table_exists(kosa_conn, "agent_tasks"):
        if _table_exists(kosa_conn, "agent_tasks_retired"):
            print("kosa.db 裡的 agent_tasks 已經改名成 agent_tasks_retired——"
                  "遷移應該已經跑過，冪等跳出，不重複搬。")
        else:
            print("kosa.db 裡沒有 agent_tasks 表（全新安裝，尚未產生任何任務），無需遷移。")
        kosa_conn.close()
        return

    from app import config as _config
    creator_id = _lookup_creator_id(kosa_conn)
    print(f"資料庫目錄：{db_dir}" + ("（dry-run，不寫入）" if args.dry_run else ""))
    print(f"creator（{_config.CREATOR_USERNAME}）user id = {creator_id}")

    if not args.dry_run:
        b1 = _backup(kosa_db)
        print(f"已備份 {kosa_db} → {b1}")
        if bridge_db_path.exists():
            b2 = _backup(bridge_db_path)
            print(f"已備份 {bridge_db_path} → {b2}")

    # ⚠ 表結構借用 app.bridge_db 的 SCHEMA 字串（跟 app 啓動時建的一模一樣，
    # 不在本腳本裡重複定義一份 CREATE TABLE）——但**不**用
    # `bridge_db.init_db()`/`bridge_db.get_conn()`：那兩個函式連的是
    # `app.bridge_db` 模組載入當下就凍結好的 `DB_PATH`（來自 `KOSA_BRIDGE_DB`
    # 環境變量，或退回 `config.DB_PATH` 的所在目錄），**不會**因為這裡的
    # `--db-dir` 參數而改變指向。若照抄那條路徑，操作者傳了 `--db-dir` 卻
    # 沒有同步設對 `KOSA_BRIDGE_DB`/`KOSA_DB` 環境變量時，來源（kosa.db，
    # 這裡靠 `db_dir` 顯式算出，忠實遵守 `--db-dir`）跟目的地（bridge.db，
    # 若照抄會悄悄改用環境變量算出的路徑）就會靜默對不上——這正是本腳本
    # 開發過程中被單元測試（tests/test_migrate_agent_tasks_to_bridge.py）
    # 抓到的一個真實設計缺陷,在這裡改正:直接對著 `bridge_db_path`
    # （已經用 `db_dir` 算好）開連線、套用 SCHEMA，全程不碰
    # `app.bridge_db` 模組本身的路徑變量。
    from app import bridge_db
    bconn = sqlite3.connect(bridge_db_path)
    bconn.row_factory = sqlite3.Row
    bconn.execute("PRAGMA foreign_keys = ON")
    bconn.execute("PRAGMA journal_mode=WAL")
    bconn.execute("PRAGMA busy_timeout=5000")
    with bconn:
        bconn.executescript(bridge_db.SCHEMA)

    # ── 冪等守衛②：bridge.db 已經有資料——防守衛①因某種不一致狀態失效時
    # （例如上次執行改名成功但寫入半途被殺）仍然重複插入。──
    existing = bconn.execute("SELECT COUNT(*) c FROM agent_tasks").fetchone()["c"]
    if existing:
        print(f"⚠ bridge.db 的 agent_tasks 已有 {existing} 筆資料，但 kosa.db 的舊表"
              "還沒被改名——這是不一致狀態（可能是上次執行寫到一半被中斷）。"
              "本腳本不會重複插入，也不會自動決定要不要清空重來，請先人工排查"
              "bridge.db 與 kosa.db 兩邊的實際內容再決定下一步。")
        kosa_conn.close()
        bconn.close()
        sys.exit(1)

    print("\n── agent_tasks（kosa.db → bridge.db）────")
    src_n, warnings = migrate_agent_tasks(kosa_conn, bconn, creator_id, args.dry_run)
    for w in warnings:
        print(f"  ⚠ {w}")
    print(f"  來源 {src_n} 筆" + ("（dry-run，未寫入）" if args.dry_run else "（已寫入）"))

    print("\n── agent_worker_status（kosa.db → bridge.db）────")
    ws_n = migrate_worker_status(kosa_conn, bconn, args.dry_run)
    print(f"  {ws_n} 筆" + ("（dry-run，未寫入）" if args.dry_run else "（已寫入）"))

    if args.dry_run:
        print("\ndry-run 模式，未實際寫入／未改名——確認無誤後拿掉 --dry-run 重跑。")
        kosa_conn.close()
        bconn.close()
        return

    bconn.commit()

    final_n = bconn.execute("SELECT COUNT(*) c FROM agent_tasks").fetchone()["c"]
    if final_n != src_n:
        print(f"✗ 行數核對失敗：來源 {src_n} 筆，bridge.db 實際 {final_n} 筆——中止，"
              "不執行改名（kosa.db 的舊表原樣保留，可安全重跑或人工排查）。")
        kosa_conn.close()
        bconn.close()
        sys.exit(1)
    print(f"\n✓ 行數核對通過（{final_n} 筆）")

    retire_old_tables(kosa_conn)
    kosa_conn.commit()
    print("✓ kosa.db 的舊表已改名：agent_tasks → agent_tasks_retired，"
          "agent_worker_status → agent_worker_status_retired（未刪除，可復原）。")

    kosa_conn.close()
    bconn.close()


if __name__ == "__main__":
    main()
