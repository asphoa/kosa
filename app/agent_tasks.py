# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接的資料存取層——`agent_tasks`／`agent_worker_status`／
`workers` 三張表的**唯一寫入路徑**。views_agent.py（管理員面）、
views_agent_bridge.py（橋接面）、views_bridge_workers.py（worker 身分管理，
260811 T3.2 新增）都只透過這裡動資料庫，不直接寫 SQL，理由與 db.py 其餘模組
同一慣例：單一權威實現，讀寫規則寫在一處。

260811 Phase 3 T3.1：這三張表的連線目標從 kosa.db 換成獨立的 bridge.db（見
app/bridge_db.py 頂部對這次搬遷的完整說明）——本檔案的函式簽名與內部的原子性
論證**不因為換了資料庫檔案而改變**，唯一的實質變化是：
  ①每個函式現在吃 `app.bridge_db.get_conn()` 開出來的連線，不是 `db.get_db()`；
  ②`agent_tasks.owner_user_id` 從可為 NULL 收緊成 NOT NULL，`create_task()`／
    `create_roundtable_task()` 因此都多一個必填參數；
  ③新增 `tool` 欄位（今天恆 'codex'，T3.4 多工具的地基）；
  ④T3.2 新增 `workers` 表的 CRUD——見本檔案底部「worker 身分」一節。

核心不變量（寫代碼前務必記住）：
  - `status='done'` 的任務一定有 `result`／`engine`／`exit_code=0`（schema CHECK
    兜底，這裡的 Python 邏輯是第一道，不是唯一一道）。
  - 任何 `error_*` 狀態一定有 `failure_kind`；`result` 一律留白。
  - 網頁只在 `status == 'done'` 時才能顯示模型產出——這條紀律在 views_agent.py
    的模板層落地，這裡的職責是保證資料庫裡不會有違反它的行。
  - 260811 T3.2 新增的核心不變量：`claim_next()` 只能領到跟呼叫端傳入的
    `owner_user_id` 相符的任務——這是「一個 worker 只能看到它自己 owner 的
    任務」這條安全邊界唯一的落實處，見該函式 docstring。
"""
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

LEASE_SECONDS = 1200  # 20 分鐘。須 > worker 端 EXEC_TIMEOUT（900s），逾時回收是兜底不是主路徑。

# 260811 T3.4：worker 回報的最低協定版本。今天恆為 1——現存的（尚未跑過
# T3.6 改版的）worker 腳本完全不帶 protocol_version 欄位，poll() 端把缺席
# 視為 1（見 app/views_agent_bridge.py），所以 min=1 對任何今天存在的 worker
# 都恆成立，這條門檻此刻不擋任何人。之所以現在就把常量與比較點準備好，
# 是讓 T3.8（rollout flag）未來要調高門檻時只改這一個數字，不用重新設計
# 這條檢查該長在哪裡——這裡刻意不因為「今天用不到」就省略這個分支。
MIN_PROTOCOL_VERSION = 1

# 260811 T3.7：「這個 worker 算不算在線」的判斷窗口，單位秒。集中放在這裡
# （而不是各呼叫端各自寫一個 180 的字面值）是因為 T3.7 之前就已經有兩處在
# 各自硬編碼同一個數字——app/views_bridge_workers.py 的 `_worker_to_dict()`
# （單一 worker 的 online 徽章）與 app/views_roundtable.py 的
# `api_agent_sync()`（全域心跳 worker_stale 判斷）——兩處刻意選了同一個值,
# 但沒有共用同一個常量,誰改了另一個沒跟著改就會悄悄分岔。T3.7 新增第三個
# 呼叫點（`api_agent_capability()` 的逐工具在線判斷）之後，三處全部改讀
# 這一個常量。
#
# 數值本身沿用既有的 180（不是這次新訂的）：worker 由 launchd 每 30 秒喚起
# 一輪（見 bridge_worker/kosa_bridge_worker.py 模組頂部），180 秒＝6 個輪詢
# 週期，容得下偶爾一兩輪因為網路抖動而晚到，又不會晚到「早該當離線」還顯示
# 在線。
ONLINE_WINDOW_SECONDS = 180


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ---- 建立 / 查詢 / 取消（管理員面用）----

def create_task(conn, created_by: str, task_type: str, prompt: str,
                 owner_user_id: int, tool: str = "codex") -> str:
    """建一筆任務，回傳 public_id。task_type/prompt 的合法性由呼叫端（views_agent）
    先做完（表單校驗、長度裁切），這裡只負責寫入——schema 的 CHECK 是最後一道防線，
    不是校驗發生的地方。

    260811 T3.1：`owner_user_id` 從此是必填——呼叫端（views_agent.create()）
    傳的是實際建立這筆任務的登入使用者 id（不是寫死 creator；今天能走到這裡
    的只有 @admin_required 通過的使用者，實務上恆為 creator，但簽名不該預設
    這件事，未來 admin 白名單一旦真的有人，這裡也該記真正的建立者）。"""
    public_id = secrets.token_urlsafe(16)
    conn.execute(
        """INSERT INTO agent_tasks
             (public_id, created_by, task_type, prompt, owner_user_id, tool,
              status, created_at)
           VALUES (?,?,?,?,?,?,'pending',?)""",
        (public_id, created_by, task_type, prompt, owner_user_id, tool, _now_iso()),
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
    """**全站**計數，不分 owner_user_id。260811 T3.3 起，這個全站數字不再是
    限流判斷的唯一依據（見下方 under_caps()）——它現在只餵給「跨所有 owner
    合計」的全域天花板，per-owner 的配額判斷改用下面的
    count_created_since_by_owner()。兩個函式並存，不是其中一個取代了另一個：
    語義不同，呼叫端要哪一種數字就叫哪一個。"""
    return conn.execute(
        "SELECT COUNT(*) AS c FROM agent_tasks WHERE created_at > ?", (since_iso,)
    ).fetchone()["c"]


def count_created_since_by_owner(conn, since_iso: str, owner_user_id: int) -> int:
    """260811 T3.3 新增：同一個 owner 底下的計數——per-owner 配額判斷用。
    與 count_created_since() 的關係同 claim_next() 之於全表 claim：這是「一個
    owner 的配額不該被另一個 owner 用掉」這條不變量在限流這一側的落實處。"""
    return conn.execute(
        "SELECT COUNT(*) AS c FROM agent_tasks WHERE created_at > ? AND owner_user_id = ?",
        (since_iso, owner_user_id),
    ).fetchone()["c"]


def hours_ago_iso(hours: float) -> str:
    return _iso(datetime.now(timezone.utc) - timedelta(hours=hours))


# ---- 限流（260809 上收：原本只有 views_agent.py 一個建立端，各自維護一份
#      常量；現在圓桌點名（views_roundtable.py）是第二個建立端，兩處各抄一份
#      遲早一邊改了另一邊沒改，統一收進這裡。views_agent_bridge.py 原本另外
#      定義過一個從未使用的 _DAILY_TASK_CAP=20 死常量，一併刪除，見該檔案。）
#
#      260811 T3.3：由全站級改成 per-owner——HOURLY_CAP／DAILY_CAP 的**數值**
#      不變（沿用既有的 6/小時、20/日），只改變「數誰的」這件事，理由見任務書：
#      這兩個數字從一開始就是抓「單一使用者跑腳本化高頻」這種濫用模式定的，
#      不是按「全站有幾個人在用」反推出來的，換算到 per-owner 沒有需要重新
#      估算的理由。新增的 GLOBAL_HOURLY_CAP／GLOBAL_DAILY_CAP 是這次真正新增
#      的防線——多個 owner 各自都不超額、但合計仍可能把 Mac 端 worker 的
#      codex 配額/算力吃光，這條全域天花板擋的是這件事。倍數（10x）是刻意
#      挑的一個寬鬆值，不是精算：today 全站實際只有 creator 一個 owner 真的
#      在用 local:codex，這個數字目前形同虛設（10 個 owner 才會撞到），純粹
#      是「就算開放給更多 owner，也不能讓總量失控」的防呆線，見任務報告對
#      這個選擇的說明。----

HOURLY_CAP = 6
DAILY_CAP = 20
GLOBAL_HOURLY_CAP = HOURLY_CAP * 10   # 60/小時——全站合計，見上方說明
GLOBAL_DAILY_CAP = DAILY_CAP * 10     # 200/日


def under_caps(conn, owner_user_id: int) -> tuple:
    """回 (ok:bool, reason:str|None)。所有建立任務的入口（管理頁、圓桌點名）
    共用這一份限流判斷，不分來源——理由與既有設計意圖相同，260811 T3.3 起
    多了兩層：

    1. 全域天花板（GLOBAL_HOURLY_CAP／GLOBAL_DAILY_CAP，數全站）——先查，
       任何一個 owner 都可能撞到，訊息刻意不帶「你的額度」字樣，因為問題不
       在呼叫端自己身上。
    2. per-owner 配額（HOURLY_CAP／DAILY_CAP，數 owner_user_id 自己的）——
       後查，這才是「你」的額度用完了。

    ⚠ 呼叫端**必須**傳入鑑權後解出的 owner_user_id（既有兩個呼叫點
    views_agent.create() 用 g.user["id"]、views_roundtable.api_call_local()
    同理），不是請求體裡任何使用者可控欄位——跟 claim_next() 的 owner_user_id
    同一條安全紀律。"""
    if count_created_since(conn, hours_ago_iso(1)) >= GLOBAL_HOURLY_CAP:
        return False, "全站每小時建立的任務數已達上限，稍後再試"
    if count_created_since(conn, hours_ago_iso(24)) >= GLOBAL_DAILY_CAP:
        return False, "全站每日建立的任務數已達上限，稍後再試"
    if count_created_since_by_owner(conn, hours_ago_iso(1), owner_user_id) >= HOURLY_CAP:
        return False, f"已達每小時上限（{HOURLY_CAP} 次）"
    if count_created_since_by_owner(conn, hours_ago_iso(24), owner_user_id) >= DAILY_CAP:
        return False, f"已達每日上限（{DAILY_CAP} 次）"
    return True, None


# ---- 圓桌 linkage（260809：local:codex 席位非同步點名用）----

def create_roundtable_task(conn, *, created_by, owner_user_id,
                            thread_id, participant_id, prompt, tool="codex") -> str:
    """圓桌席位點名建任務。與 create_task 的唯一差別是帶齊 linkage——刻意分成
    兩個函式而不是給 create_task 加四個可選參數：schema 的
    `origin='admin' OR linkage IS NOT NULL` CHECK 保證了兩者不可混用，函式
    簽名應該反映同一件事，不該讓呼叫端有機會漏傳其中一個 linkage 欄位。"""
    public_id = secrets.token_urlsafe(16)
    conn.execute(
        """INSERT INTO agent_tasks
             (public_id, created_by, task_type, prompt, status, created_at,
              origin, thread_id, participant_id, owner_user_id, tool)
           VALUES (?,?,'discuss',?, 'pending', ?, 'roundtable', ?,?,?,?)""",
        (public_id, created_by, prompt, _now_iso(),
         thread_id, participant_id, owner_user_id, tool),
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
    """冪等定案鎖。rowcount==1 代表**這一次呼叫**是真正讓 delivered_at 從
    NULL 變成非 NULL 的那一次；rowcount==0 代表任務已經被標過（不論是誰標
    的），單純的 no-op，不是錯誤——呼叫端一般不需要靠這個回傳值分岔，見下方
    260811 T3.5 一節。

    ⚠ 260811 T3.5 前，這裡曾要求「呼叫順序不可顛倒：必須先呼叫這個函式、
    成功後才寫 discussions.db 的訊息」，理由是舊版和解寧可遺失一則回覆也不
    要重複寫。T3.5 把這個順序**反過來**了：現在呼叫端
    （app/views_roundtable.py 的 _reconcile()）先寫 discussions.db（帶上
    `messages.agent_public_id` 當冪等錨點，唯一索引擋住真的重複），寫成功
    或撞到「已經寫過」的 IntegrityError 之後，才呼叫這裡把任務標定案——這個
    函式本身完全沒變，變的只是呼叫端的呼叫時機與對回傳值的依賴程度（現在
    連 False 都可以放心忽略，因為「這則訊息寫過沒有」的判斷責任已經整個
    轉移給 messages 表上的唯一索引，不再由這個函式的競態勝負來決定）。"""
    cur = conn.execute(
        """UPDATE agent_tasks SET delivered_at=?
            WHERE public_id=? AND delivered_at IS NULL
              AND status NOT IN ('pending','running')""",
        (_now_iso(), public_id))
    return cur.rowcount == 1


def queue_ahead(conn, task_row_id, owner_user_id: int) -> int:
    """該任務前面還有幾筆**同一個 owner** 的 pending 任務——管理頁與圓桌任務
    共用同一條 per-owner FIFO（claim_next 260811 起也是 `WHERE owner_user_id=?
    ORDER BY id LIMIT 1`，這裡數的就是那條查詢實際會先撈到的那些行）。

    260811 T3.3：由全站計數改成 per-owner 計數——原本這裡數的是全站排在前面
    的 pending 筆數，但 claim_next() 已經只在同一個 owner_user_id 底下領任務，
    兩個口徑不一致：全站計數在只有一個真實 owner 的今天沒有實際落差，一旦
    開放給更多使用者，會把「還要等幾筆」用其他 owner 的排隊任務灌水。用
    idx_agent_tasks_pending_owner（見 app/bridge_db.py）這個既有索引，不需要
    新建索引。呼叫端（views_roundtable.py 的 api_call_local／api_agent_sync）
    必須傳入鑑權後的 owner_user_id，同 under_caps() 的安全紀律。"""
    row = conn.execute(
        "SELECT COUNT(*) c FROM agent_tasks WHERE status='pending' AND owner_user_id=? AND id < ?",
        (owner_user_id, task_row_id)).fetchone()
    return row["c"]


# ---- 橋接面：worker 心跳 / 領任務 / 回報結果 ----

def upsert_worker_status(conn, *, worker_host, worker_version, codex_version,
                          auth_ok: bool, quota_used_today: int) -> None:
    """每次 poll 都呼叫，不論有沒有任務可領——`last_seen_at` 本身就是最誠實的心跳，
    不另設獨立心跳端點（獨立心跳會製造「心跳活著、poll 壞了」這個更壞的假象）。

    ⚠ 260811 T3.2：這是**全域單行**心跳（沿用 260809 的既有設計，id 恆為 1），
    跟新的 per-worker `workers.last_seen_at`（見底部 touch_worker_last_seen()）
    是兩件事、並存不衝突——這張表記的是「橋接子系統整體最後一次被任何 worker
    碰過」，per-worker 那份記的是「這一個 worker 個體最後一次上線」。
    views_agent_bridge.py 的 poll() 兩個都會更新，理由見該檔案。T3.4
    多 worker 常態化之後，這張單行表的「全域」語意還有沒有用值得重新評估，
    但今天既有的 /admin/agent 頁面與 views_roundtable.py 的 worker_stale
    判斷都還在讀它，不能沒有替代方案就先拆掉。"""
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


NEVER_CLAIMED_HOURS = 24


def cancel_never_claimed_pending(conn, hours: float = NEVER_CLAIMED_HOURS) -> int:
    """260811 T3.3 新增：把排隊超過 `hours` 小時、始終沒被任何 worker 領走的
    任務標成 cancelled/never_claimed。

    這跟 reclaim_expired_leases() 補的是兩個不同的死角：那個函式只處理
    **已經被 claim_next() 領走、變成 running、卻沒在租約內回報**的任務
    （worker 睡眠/斷網/被殺）；一筆從未被領走、始終停在 pending 的任務永遠
    不會進入 running 狀態，天然不會被那個機制碰到——典型情境是某個
    owner_user_id 底下建了任務，但那個 owner 名下沒有存活的 worker 在
    poll（例如還沒註冊過 worker，或註冊過的都已撤銷/離線），任務就會永遠
    停在 pending，/admin 頁面與圓桌線程都只會顯示「排隊中」，沒有任何機制
    告訴使用者這其實已經沒有機會被處理。

    failure_kind='never_claimed'——跟 reclaim_expired_leases() 的
    'lease_expired' 同一種命名慣例（snake_case、機讀短碼，供
    app/views_roundtable.py 的 _FAILURE_TEXT 對應人類可讀說明）。

    寫成 status='cancelled' 而非某個 error_* 狀態：這不是 codex/worker
    執行失敗，是「根本沒有機會被執行」，語意上更接近使用者主動取消
    （cancel_task()）——schema 的 CHECK 也允許 cancelled 帶 failure_kind
    （那條 CHECK 只要求 error_* 狀態必須帶，不禁止其他狀態帶），這裡刻意
    多帶一個機讀短碼，讓下游（_reconcile）能區分「這筆 cancelled 是使用者
    自己按的，還是系統因為排隊逾期自動取消的」。"""
    cur = conn.execute(
        """UPDATE agent_tasks
             SET status='cancelled', failure_kind='never_claimed',
                 failure_detail='排隊超過 24 小時仍無 worker 領取，已自動取消。',
                 completed_at=?
           WHERE status='pending' AND created_at < ?""",
        (_now_iso(), hours_ago_iso(hours)),
    )
    return cur.rowcount


def claim_next(conn, capacity: bool, owner_user_id: int, tools=None):
    """原子領取一筆 pending 任務。`capacity` 由呼叫端算好（auth_ok 且未達日上限）
    傳入——False 時直接不領，讓任務留在 pending，網頁顯示「worker 認證失效／
    已達今日上限，任務排隊中」，比硬跑出一串 error 更誠實。

    ⚠ 260811 T3.2 安全邊界：`owner_user_id` 現在是**必填**參數，且直接進了
    WHERE 子句——這是「一個 worker 只能看到它自己 owner 的任務」這條不變量
    唯一的落實處。呼叫端（views_agent_bridge.py 的 poll()）必須傳入**鑑權後**
    的 worker 身分解出的 owner_user_id（`workers.owner_user_id`），不是請求體
    裡任何使用者可控的欄位——今天全站只有 creator 一個真實 owner，這條過濾
    在數值上等同「無過濾」，但機制必須現在就是對的：T3.4 一旦開放給更多
    使用者，這裡若還是全表 claim，就是一個使用者的 worker 能撈到另一個使用者
    任務內容（包含 codex 執行結果）的資料外洩，而不是等到那時候才補。

    260811 T3.6 補：`tools`（這個 worker 這輪回報的能力清單，見 views_agent_
    bridge.py poll() 的 `_normalize_tools()`）現在也進 WHERE 子句——一個只
    裝了 codex 轉接器的 worker 不該領到 local:agy 的任務去撞
    `tool_not_configured` 空轉，任務應該留在 pending 等真正有那個工具的
    worker 上線。`tools` 省略或空清單時退回只認 'codex'（今天所有既有 worker
    腳本，包括 T3.6 之前的舊版，都沒有回報過 tools，這裡保持它們原本唯一
    能派到的行為不變）。

    用單句 `UPDATE ... RETURNING` 完成，不做「先 SELECT 再 UPDATE」——後者在
    多個 worker/多執行緒下有 TOCTOU 競態；SQLite 對單一語句的寫入天然序列化，
    這句本身就是原子的。"""
    if not capacity:
        return None
    tool_list = list(tools) if tools else ["codex"]
    placeholders = ",".join("?" * len(tool_list))
    lease_token = secrets.token_urlsafe(24)
    lease_expires = _iso(datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS))
    now = _now_iso()
    row = conn.execute(
        f"""UPDATE agent_tasks
             SET status='running', attempt=attempt+1,
                 lease_token=?, lease_expires_at=?, claimed_at=?
           WHERE id = (SELECT id FROM agent_tasks
                        WHERE status='pending' AND owner_user_id=?
                          AND tool IN ({placeholders})
                        ORDER BY id LIMIT 1)
           RETURNING public_id, task_type, prompt, attempt, tool""",
        (lease_token, lease_expires, now, owner_user_id, *tool_list),
    ).fetchone()
    if row is None:
        return None
    return {
        "public_id": row["public_id"], "task_type": row["task_type"],
        "prompt": row["prompt"], "attempt": row["attempt"], "tool": row["tool"],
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
    命中與否，不先讀後寫——與 claim_next 同一設計。

    ⚠ 260811 T3.2：這裡**沒有**額外檢查呼叫端的 owner_user_id 是否跟任務相符
    ——不是漏做，是因為不需要：`lease_token` 是 claim_next() 當場生成的
    24-byte urlsafe 隨機值（~144 bit），而 claim_next() 已經只把它交給同一個
    owner 底下領任務成功的那個請求。一個 worker 能拿到某筆任務的 lease_token，
    前提就是它自己（或同一個 owner 的另一個 worker）先透過 owner 過濾的
    claim_next() 領到了它——這條授權鏈已經在領取當下鎖死，這裡不需要重複
    驗證 owner，唯一需要防的是「猜中/重放別人的 lease_token」，而那不是
    owner_user_id 能防的事（見上方對 lease_token 熵的說明）。"""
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


# ---- worker 身分（260811 Phase 3 T3.2：取代單一共享的 KOSA_BRIDGE_TOKEN）----
#
# 每個 worker 一把獨立的 bearer token，明文只在 create_worker() 的回傳值裡
# 出現一次，資料庫從此只留 sha256 雜湊——跟站內密碼儲存（app/auth.py 的
# hash_password()）同一個道理：即使 bridge.db 檔案外洩，也拿不回可用的憑證。

def create_worker(conn, *, owner_user_id: int, name: str) -> tuple:
    """建立一個 worker 身分，回傳 `(worker_id, plaintext_token)`。呼叫端
    （views_bridge_workers.py 的 api_create_worker）必須把 plaintext_token
    原樣放進這一次的 API 回應交給使用者——這是**唯一**一次能拿到明文的機會，
    函式本身不留、不記 log、不寫進任何審計表。"""
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cur = conn.execute(
        """INSERT INTO workers (owner_user_id, name, token_hash, created_at)
           VALUES (?,?,?,?)""",
        (owner_user_id, name, token_hash, _now_iso()),
    )
    return cur.lastrowid, token


def list_workers(conn, owner_user_id: int):
    """呼叫端只能列出自己的 worker——這裡不回傳 token_hash 以外的任何欄位
    過濾邏輯，序列化時要拿掉 token_hash 是 views_bridge_workers.py 的責任
    （同 views_agent.py._task_json() 過濾 result 欄位那條既有慣例：資料層
    給全部欄位，是否對外暴露由呼叫端在序列化那一步決定）。"""
    return conn.execute(
        "SELECT * FROM workers WHERE owner_user_id=? ORDER BY id DESC", (owner_user_id,)
    ).fetchall()


def revoke_worker(conn, owner_user_id: int, worker_id: int) -> bool:
    """撤銷一個 worker（軟撤銷，寫 revoked_at，不刪除行——同站內其餘表的既定
    「留痕不硬刪」慣例）。回傳是否真的改動了行：`WHERE ... AND revoked_at IS
    NULL` 這個條件意味著「不是你的」「不存在」「早就撤銷過了」三種情況都會
    回 False，呼叫端一律回 404，不特意區分（同 app/roles.py 對存在性不外露
    的既定理由）——撤銷是終態，對已經是終態的東西再撤銷一次，回 404 而不是
    悄悄 200 no-op，是這裡刻意做的選擇（跟 views_modules.py 的模組刪除端點
    不同：那裡刪除本來就是徹底終態且無「重複刪除」的語意負擔，這裡撤銷後
    使用者還可能想知道「這個 id 到底還在不在」，2xx 會誤導成「削過了、你剛才
    那次也算數」）。"""
    cur = conn.execute(
        "UPDATE workers SET revoked_at=? WHERE id=? AND owner_user_id=? AND revoked_at IS NULL",
        (_now_iso(), worker_id, owner_user_id),
    )
    return cur.rowcount > 0


def find_worker_by_token(conn, token: str):
    """鑑權查找——sha256 雜湊後，在**未撤銷**的 worker 裡逐行用
    `hmac.compare_digest` 比對，找到就回那一整行，否則回 None。

    ⚠ 刻意不用 `WHERE token_hash=?` 交給 SQLite 的字串相等比較：即使 sha256
    雜湊本身已經抹掉了原始 token 的結構、不像直接比對明文密碼那樣有直覺上的
    時序風險，260811 T3.2 任務書仍明確要求「即使比對的是雜湊而非明文，也要用
    hmac.compare_digest 做防禦深度」——這裡照辦，逐行比對本身就是那個要求的
    落實處，不是比完之後再補一次多餘的檢查。worker 數量在這個站的規模下
    （個人／小型班級管理員工具，不是公開 SaaS）不會大到線性掃描有感；
    `token_hash` 欄位上仍保留 UNIQUE 約束，理由是資料完整性（防止兩個 worker
    意外或惡意共用同一把雜湊），不是拿來給這個函式做索引查找用的。"""
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    for row in conn.execute("SELECT * FROM workers WHERE revoked_at IS NULL"):
        if hmac.compare_digest(row["token_hash"], token_hash):
            return row
    return None


def touch_worker_last_seen(conn, worker_id: int) -> None:
    """更新單一 worker 的心跳——跟 upsert_worker_status()（全域單行心跳）並存，
    見該函式 docstring 對兩者分工的說明。"""
    conn.execute("UPDATE workers SET last_seen_at=? WHERE id=?", (_now_iso(), worker_id))


# ---- 能力廣播（260811 Phase 3 T3.4：取代單一工具 codex 的地基）----

def update_worker_capabilities(conn, worker_id: int, protocol_version: int, tools: list) -> None:
    """儲存這個 worker 個體最新一次 poll 回報的協定版本與工具清單。

    與 touch_worker_last_seen() 刻意分成兩個函式（雖然 views_agent_bridge.py
    的 poll() 每次都兩個一起呼叫）：職責單一——一個管心跳，一個管能力——
    呼叫端要不要一起呼叫由呼叫端決定，資料層不替它們綁死順序或原子性以外
    的耦合。`tools` 由呼叫端（poll()）先做過大小/欄位清洗，這裡只管序列化
    落庫，不重複驗證——跟本檔案其餘函式「校驗在呼叫端、這裡只管寫入」的
    既有分工一致（見 create_task() docstring 同一句話）。

    ⚠ 這裡**不**更新 last_seen_at——避免跟 touch_worker_last_seen() 各自對
    同一欄位下判斷，兩次 UPDATE 各司其職，SQLite 對同一連線内的先後寫入
    天然有序，不會互相覆蓋出不一致的中間態。"""
    conn.execute(
        "UPDATE workers SET protocol_version=?, tools_json=? WHERE id=?",
        (protocol_version, json.dumps(tools, ensure_ascii=False), worker_id),
    )
