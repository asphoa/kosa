# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接的資料存取層——`agent_tasks` / `agent_worker_status`
兩張表的**唯一寫入路徑**。views_agent.py（管理員面）與 views_agent_bridge.py
（橋接面）都只透過這裡動資料庫，不直接寫 SQL，理由與 db.py 其餘模組同一慣例：
單一權威實現，讀寫規則寫在一處。

核心不變量（寫代碼前務必記住）：
  - `status='done'` 的任務一定有 `result`／`engine`／`exit_code=0`（schema CHECK
    兜底，這裡的 Python 邏輯是第一道，不是唯一一道）。
  - 任何 `error_*` 狀態一定有 `failure_kind`；`result` 一律留白。
  - 網頁只在 `status == 'done'` 時才能顯示模型產出——這條紀律在 views_agent.py
    的模板層落地，這裡的職責是保證資料庫裡不會有違反它的行。
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from . import db

LEASE_SECONDS = 1200  # 20 分鐘。須 > worker 端 EXEC_TIMEOUT（900s），逾時回收是兜底不是主路徑。


def _now_iso() -> str:
    return db.now()


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ---- 建立 / 查詢 / 取消（管理員面用）----

def create_task(conn, created_by: str, task_type: str, prompt: str) -> str:
    """建一筆任務，回傳 public_id。task_type/prompt 的合法性由呼叫端（views_agent）
    先做完（表單校驗、長度裁切），這裡只負責寫入——schema 的 CHECK 是最後一道防線，
    不是校驗發生的地方。"""
    public_id = secrets.token_urlsafe(16)
    conn.execute(
        """INSERT INTO agent_tasks (public_id, created_by, task_type, prompt, status, created_at)
           VALUES (?,?,?,?,'pending',?)""",
        (public_id, created_by, task_type, prompt, _now_iso()),
    )
    return public_id


def get_task(conn, public_id: str):
    return conn.execute(
        "SELECT * FROM agent_tasks WHERE public_id = ?", (public_id,)
    ).fetchone()


def list_recent_tasks(conn, limit: int = 50):
    return conn.execute(
        "SELECT * FROM agent_tasks ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


def cancel_task(conn, public_id: str) -> bool:
    """只有 pending/running 能取消；已終結的任務不受影響。回傳是否真的改動了行——
    呼叫端據此決定要不要 flash「已終結，無法取消」。"""
    cur = conn.execute(
        "UPDATE agent_tasks SET status='cancelled', completed_at=? "
        "WHERE public_id=? AND status IN ('pending','running')",
        (_now_iso(), public_id),
    )
    return cur.rowcount > 0


def count_created_since(conn, since_iso: str) -> int:
    """給封號護欄限流用（6/小時、20/日）。用 created_at 直接比字串——ISO8601
    UTC 格式天然可字串比較，不需要額外解析。"""
    return conn.execute(
        "SELECT COUNT(*) AS c FROM agent_tasks WHERE created_at > ?", (since_iso,)
    ).fetchone()["c"]


def hours_ago_iso(hours: float) -> str:
    return _iso(datetime.now(timezone.utc) - timedelta(hours=hours))


# ---- 限流（260809 上收：原本只有 views_agent.py 一個建立端，各自維護一份
#      常量；現在圓桌點名（views_roundtable.py）是第二個建立端，兩處各抄一份
#      遲早一邊改了另一邊沒改，統一收進這裡。views_agent_bridge.py 原本另外
#      定義過一個從未使用的 _DAILY_TASK_CAP=20 死常量，一併刪除，見該檔案。）----

HOURLY_CAP = 6
DAILY_CAP = 20


def under_caps(conn) -> tuple:
    """回 (ok:bool, reason:str|None)。所有建立任務的入口（管理頁、圓桌點名）
    共用這一份限流判斷，不分來源——`count_created_since` 本來就數全表，這正是
    「與管理頁共用同一組配額」這個設計意圖的落實處，不是巧合。"""
    if count_created_since(conn, hours_ago_iso(1)) >= HOURLY_CAP:
        return False, f"已達每小時上限（{HOURLY_CAP} 次）"
    if count_created_since(conn, hours_ago_iso(24)) >= DAILY_CAP:
        return False, f"已達每日上限（{DAILY_CAP} 次）"
    return True, None


# ---- 圓桌 linkage（260809：local:codex 席位非同步點名用）----

def create_roundtable_task(conn, *, created_by, owner_user_id,
                            thread_id, participant_id, prompt) -> str:
    """圓桌席位點名建任務。與 create_task 的唯一差別是帶齊 linkage——刻意分成
    兩個函式而不是給 create_task 加四個可選參數：schema 的
    `origin='admin' OR linkage IS NOT NULL` CHECK 保證了兩者不可混用，函式
    簽名應該反映同一件事，不該讓呼叫端有機會漏傳其中一個 linkage 欄位。"""
    public_id = secrets.token_urlsafe(16)
    conn.execute(
        """INSERT INTO agent_tasks
             (public_id, created_by, task_type, prompt, status, created_at,
              origin, thread_id, participant_id, owner_user_id)
           VALUES (?,?,'discuss',?, 'pending', ?, 'roundtable', ?,?,?)""",
        (public_id, created_by, prompt, _now_iso(),
         thread_id, participant_id, owner_user_id),
    )
    return public_id


def inflight_for_thread(conn, thread_id):
    """該線程未定案且未終結的任務。**per-thread**，不是 per-participant——
    圓桌的發言權設計是「後一位點名時，前一位剛落下的回覆已經進了 transcript」
    這個因果順序（見 static/reader/read.html 的 rtSend()）。若允許不同席位
    同時有 codex 任務在途，兩份 prompt 都是從同一份還沒有對方回覆的 transcript
    凍結出來的，較晚落地的那份在事實層面是假的——所以擋的範圍是整個討論串，
    不是單一席位。呼叫端（views_roundtable.py 的 api_call/api_prepare/
    api_prepare_own/api_call_local）在建任務前都要查這個函式。"""
    return conn.execute(
        """SELECT id, public_id, participant_id, status, created_at
             FROM agent_tasks
            WHERE origin='roundtable' AND thread_id=? AND delivered_at IS NULL
              AND status IN ('pending','running')
            ORDER BY id""", (thread_id,)).fetchall()


def undelivered_finished(conn, thread_id):
    """已終結但尚未寫回討論串的任務——和解（reconciliation）的輸入。"""
    return conn.execute(
        """SELECT * FROM agent_tasks
            WHERE origin='roundtable' AND thread_id=? AND delivered_at IS NULL
              AND status NOT IN ('pending','running')
            ORDER BY id""", (thread_id,)).fetchall()


def mark_delivered(conn, public_id) -> bool:
    """冪等定案鎖。rowcount==1 才代表**這一次呼叫**贏得了這筆任務的定案權，
    呼叫端只有在 True 時才可以把結果寫進 discussions.db。兩個分頁同時
    sync、或輪詢與線程載入撞在一起時，這一句是唯一的仲裁者。

    ⚠ 呼叫順序不可顛倒：呼叫端必須先呼叫這個函式、成功後才寫 discussions.db
    的訊息。反過來的話，訊息寫成功但這裡失敗（例如進程被殺）會留下一則已經
    寫入卻仍標為未定案的回覆，下次和解會再寫一遍——重複訊息比暫時缺一則
    更糟，因為前者無法自動偵測，後者（result 還留在這張表裡）隨時能重新和解。"""
    cur = conn.execute(
        """UPDATE agent_tasks SET delivered_at=?
            WHERE public_id=? AND delivered_at IS NULL
              AND status NOT IN ('pending','running')""",
        (_now_iso(), public_id))
    return cur.rowcount == 1


def queue_ahead(conn, task_row_id) -> int:
    """該任務前面還有幾筆 pending 任務——管理頁與圓桌任務共用同一條 FIFO
    （claim_next 是全表 `ORDER BY id LIMIT 1`），圓桌任務可能因為前面排了
    別的任務多等好幾分鐘，這個數字讓前端把「為什麼還沒開始」講清楚。"""
    row = conn.execute(
        "SELECT COUNT(*) c FROM agent_tasks WHERE status='pending' AND id < ?",
        (task_row_id,)).fetchone()
    return row["c"]


# ---- 橋接面：worker 心跳 / 領任務 / 回報結果 ----

def upsert_worker_status(conn, *, worker_host, worker_version, codex_version,
                          auth_ok: bool, quota_used_today: int) -> None:
    """每次 poll 都呼叫，不論有沒有任務可領——`last_seen_at` 本身就是最誠實的心跳，
    不另設獨立心跳端點（獨立心跳會製造「心跳活著、poll 壞了」這個更壞的假象）。"""
    now = _now_iso()
    conn.execute(
        """INSERT INTO agent_worker_status
             (id, last_seen_at, worker_host, worker_version, codex_version,
              auth_ok, auth_checked_at, quota_used_today)
           VALUES (1,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             last_seen_at=excluded.last_seen_at, worker_host=excluded.worker_host,
             worker_version=excluded.worker_version, codex_version=excluded.codex_version,
             auth_ok=excluded.auth_ok, auth_checked_at=excluded.auth_checked_at,
             quota_used_today=excluded.quota_used_today""",
        (now, worker_host, worker_version, codex_version, int(auth_ok), now, quota_used_today),
    )


def get_worker_status(conn):
    return conn.execute("SELECT * FROM agent_worker_status WHERE id = 1").fetchone()


def reclaim_expired_leases(conn) -> int:
    """把 lease 已過期、卻還卡在 running 的任務標成 error_timeout（多半是 worker
    在租約內沒能回報——Mac 睡眠、斷網、或進程被系統殺掉）。回傳回收筆數，供
    呼叫端要不要記 log。"""
    cur = conn.execute(
        """UPDATE agent_tasks
             SET status='error_timeout', failure_kind='lease_expired',
                 failure_detail='worker 未在租約內回報（Mac 可能睡眠或斷網）',
                 completed_at=?
           WHERE status='running' AND lease_expires_at < ?""",
        (_now_iso(), _now_iso()),
    )
    return cur.rowcount


def claim_next(conn, capacity: bool):
    """原子領取一筆 pending 任務。`capacity` 由呼叫端算好（auth_ok 且未達日上限）
    傳入——False 時直接不領，讓任務留在 pending，網頁顯示「worker 認證失效／
    已達今日上限，任務排隊中」，比硬跑出一串 error 更誠實。

    用單句 `UPDATE ... RETURNING` 完成，不做「先 SELECT 再 UPDATE」——後者在
    多個 worker/多執行緒下有 TOCTOU 競態；SQLite 對單一語句的寫入天然序列化，
    這句本身就是原子的。"""
    if not capacity:
        return None
    lease_token = secrets.token_urlsafe(24)
    lease_expires = _iso(datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS))
    now = _now_iso()
    row = conn.execute(
        """UPDATE agent_tasks
             SET status='running', attempt=attempt+1,
                 lease_token=?, lease_expires_at=?, claimed_at=?
           WHERE id = (SELECT id FROM agent_tasks WHERE status='pending' ORDER BY id LIMIT 1)
           RETURNING public_id, task_type, prompt, attempt""",
        (lease_token, lease_expires, now),
    ).fetchone()
    if row is None:
        return None
    return {
        "public_id": row["public_id"], "task_type": row["task_type"],
        "prompt": row["prompt"], "attempt": row["attempt"],
        "lease_token": lease_token, "lease_seconds": LEASE_SECONDS,
    }


# outcome → (status, 是否允許帶 result)
_OUTCOME_STATUS = {
    "done": "done",
    "error_timeout": "error_timeout",
    "error_auth": "error_auth",
    "error_crash": "error_crash",
    "error_oversize": "error_oversize",
    "error_blocked": "error_blocked",
}


def submit_result(conn, *, public_id, lease_token, outcome, result=None,
                   failure_kind=None, failure_detail=None,
                   engine=None, engine_version=None, model=None,
                   reasoning_effort=None, sandbox_mode=None, config_hash=None,
                   exit_code=None, duration_ms=None, result_bytes=None) -> str:
    """回傳 'ok' / 'stale' / 'bad_outcome' / 'not_found'——呼叫端（views_agent_bridge）
    據此決定 HTTP 狀態碼，這裡不碰 HTTP 語意。

    寫入條件是 `WHERE public_id=? AND lease_token=? AND status='running'`：三者
    同時成立才代表「這是我方才發出去、還沒被回收的那份租約」，rowcount 判定
    命中與否，不先讀後寫——與 claim_next 同一設計。"""
    status = _OUTCOME_STATUS.get(outcome)
    if status is None:
        return "bad_outcome"
    if status == "done" and result is None:
        return "bad_outcome"          # done 必須帶 result
    if status != "done" and (result is not None or not failure_kind):
        return "bad_outcome"          # 非 done 不准帶 result，且必須帶 failure_kind

    if result is not None and len(result.encode("utf-8", "replace")) > 256 * 1024:
        return "bad_outcome"          # 雙重防線：worker 已檢查過大小，這裡再核一次

    cur = conn.execute(
        """UPDATE agent_tasks SET
             status=?, result=?, failure_kind=?, failure_detail=?,
             engine=?, engine_version=?, model=?, reasoning_effort=?, sandbox_mode=?,
             config_hash=?, exit_code=?, duration_ms=?, result_bytes=?, completed_at=?
           WHERE public_id=? AND lease_token=? AND status='running'""",
        (status, result, failure_kind, failure_detail,
         engine, engine_version, model, reasoning_effort, sandbox_mode,
         config_hash, exit_code, duration_ms, result_bytes, _now_iso(),
         public_id, lease_token),
    )
    if cur.rowcount > 0:
        return "ok"

    # rowcount=0：public_id 不存在、或 lease_token 不符、或任務已非 running
    # （多半是 lease 已被 reclaim_expired_leases 判過期回收）。區分「不存在」
    # 與「遲到」，供呼叫端回不同的 HTTP 狀態碼與計數。
    exists = conn.execute(
        "SELECT 1 FROM agent_tasks WHERE public_id=?", (public_id,)
    ).fetchone()
    if not exists:
        return "not_found"
    # UPSERT，不是純 UPDATE：worker 理論上一定先 poll（會 upsert 一次 status 行）
    # 才可能 submit，但別讓這個計數器的正確性依賴那個時序假設——沒有行時
    # 悄悄 UPDATE 零行,計數器就會永遠卡在看不見的 0,恰好是本專案「失敗必須
    # 可見」原則最不該犯的那種錯。
    conn.execute(
        """INSERT INTO agent_worker_status (id, last_seen_at, stale_results)
             VALUES (1, ?, 1)
           ON CONFLICT(id) DO UPDATE SET stale_results = stale_results + 1""",
        (_now_iso(),),
    )
    return "stale"


def config_hash_of(argv_tail, env_whitelist: dict) -> str:
    """worker 用：對「完整 argv（去掉可執行檔本身）+ env 白名單」算 sha256 前 16 碼，
    寫進 provenance.config_hash——供事後比對「這次呼叫的實際配置是不是預期那份」。"""
    import json
    blob = json.dumps([argv_tail, sorted(env_whitelist.items())], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
