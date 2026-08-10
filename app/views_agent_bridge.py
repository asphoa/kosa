# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接——**橋接面**（Mac worker 打的兩個端點）。

鑑權與 app 其餘所有路由完全不同的一套：不看 session、不看 cookie，只認
`Authorization: Bearer <token>`。這是刻意的——worker 是一個沒有瀏覽器、沒有
session 的無人值守腳本，硬套 session 鑑權只會逼著把 token 存進 cookie jar
這種更脆弱的地方。

⚠ 這兩個端點必須在 app/csrf.py 的 EXEMPT_ENDPOINTS 裡登記（endpoint 名
`agent_bridge.poll` / `agent_bridge.result`）——全站 CSRF 守衛預設攔截所有
POST，worker 沒有 CSRF token 可帶，不登記這兩個會被 400 擋死。豁免站得住腳
的理由（見 app/csrf.py 頂部）：這是「非瀏覽器的外部調用方」，用的是它自己的
鑑權（這裡的 Bearer token），不是把 CSRF 關掉了事。260811 T3.2 重寫鑑權機制
之後，這道豁免依然成立且**不需要改動**——藍圖名稱、路由函式名稱
（`poll`/`result`，因此 Flask endpoint 仍是 `agent_bridge.poll`/
`agent_bridge.result`）都沒變，只是 `_authorized()`（單一共享 token）換成了
`_authenticate()`（per-worker token 查表），豁免名單比對的是 endpoint 字串，
跟鑑權函式內部怎麼實作無關。

管理員面（人用瀏覽器點按鈕那邊）在 views_agent.py，worker 身分管理（人用
瀏覽器替自己註冊/撤銷 worker）在 views_bridge_workers.py，三者刻意分成三個
藍圖——鑑權模型完全不同（這裡是獨立 Bearer token，另兩個是既有 session），
混在一個檔案裡容易讓人在改動時套錯鑑權方式。

260811 Phase 3 T3.2：鑑權機制從「單一共享的 `KOSA_BRIDGE_TOKEN`」換成
「per-worker token，資料庫存 sha256 雜湊」——見 app/agent_tasks.py 的
`workers` 表與 `find_worker_by_token()`。`config.AGENT_BRIDGE_TOKEN` 已隨這次
重寫退役（見 app/config.py 對應說明），這裡不再讀它。認證成功後把解出的
worker 那一整行掛在 `g.bridge_worker`，供 poll()/result() 取用——最要緊的是
`g.bridge_worker["owner_user_id"]`：`claim_next()` 現在**必須**用它過濾，
這是「一個 worker 只能看到它自己 owner 的任務」這條安全邊界的落實處，見
app/agent_tasks.py claim_next() 的 docstring。"""
import logging

from flask import Blueprint, request, jsonify, g

from . import agent_tasks as at
from . import bridge_db
from .ratelimit import client_ip, rate_ok

bp = Blueprint("agent_bridge", __name__, url_prefix="/api/agent-bridge")

log = logging.getLogger(__name__)

_AUTH_FAIL_MAX = 20
_AUTH_FAIL_WINDOW = 60


def _authenticate(conn) -> bool:
    """解析 `Authorization: Bearer <token>`，查 `workers` 表找出未撤銷、
    雜湊相符的那一列。找到就把整行掛到 `g.bridge_worker`，回 True；否則回
    False，一律不解釋原因（同舊版 `_authorized()` 的克制原則——鑑權失敗訊息
    本身也是資訊，見下方 `_guard()`）。

    未帶 header、header 格式不對、token 對不上任何未撤銷 worker，三種情況
    在這裡**不區分**，都回 False——這正是把單一共享 token 換成 per-worker
    token 之後，「未設 token 時整個功能 fail closed」這條舊原則的新落實處：
    沒有任何已註冊 worker（或 workers 表剛好是空的全新安裝）時，
    `find_worker_by_token()` 天然找不到任何相符的行，鑑權天然全部失敗，
    不需要另一個獨立的「有沒有配置」開關。"""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return False
    token = header[len("Bearer "):]
    if not token:
        return False
    worker = at.find_worker_by_token(conn, token)
    if worker is None:
        return False
    g.bridge_worker = worker
    return True


@bp.before_request
def _guard():
    """鑑權失敗一律 401 + 空 body，**不區分**「沒帶 token」與「token 錯」與
    「token 曾經對過但已撤銷」——這與 views_auth 登入限流那次同一條克制原則。
    另外對失敗鑑權單獨限流（同一 IP 每分鐘 20 次），防暴力猜 token。"""
    conn = bridge_db.get_conn()
    try:
        if _authenticate(conn):
            return None
    finally:
        conn.close()
    ip = client_ip()
    if not rate_ok(f"agent-bridge-auth:{ip}", _AUTH_FAIL_MAX, _AUTH_FAIL_WINDOW):
        log.warning("[agent_bridge] IP %s 鑑權失敗已超限流，疑似暴力猜 token", ip)
        return jsonify({}), 429
    return jsonify({}), 401


@bp.route("/poll", methods=["POST"])
def poll():
    """worker 每輪必打的端點，兼四件事：①上報這個 worker 個體的心跳
    （`workers.last_seen_at`，260811 T3.2 新增）；②上報全域心跳＋認證健康
    狀態（`agent_worker_status`，260809 既有，見 app/agent_tasks.py
    upsert_worker_status() 對兩者分工的說明）；③回收過期 lease；④(有餘裕
    才)原子領一筆**這個 worker 的 owner 名下**待處理任務。四件事故意合一，
    理由見模組頂部——獨立心跳端點會製造「心跳活著、poll 壞了」這個更壞的
    假象。"""
    data = request.get_json(silent=True) or {}
    auth_ok = bool(data.get("auth_ok"))
    capacity_requested = bool(data.get("capacity"))
    worker = g.bridge_worker

    conn = bridge_db.get_conn()
    try:
        with conn:
            at.touch_worker_last_seen(conn, worker["id"])
            at.upsert_worker_status(
                conn,
                worker_host=str(data.get("worker_host") or "")[:200],
                worker_version=str(data.get("worker_version") or "")[:50],
                codex_version=str(data.get("codex_version") or "")[:100],
                auth_ok=auth_ok,
                quota_used_today=int(data.get("quota_used_today") or 0),
            )
            reclaimed = at.reclaim_expired_leases(conn)
            if reclaimed:
                log.info("[agent_bridge] 回收 %d 筆過期 lease（worker 可能曾睡眠/斷網）", reclaimed)

            # auth_ok=false 時不派任務——讓任務留在 pending，網頁顯示「worker
            # 認證失效」，比連續跑出一串 error_auth 更誠實。owner_user_id 一律
            # 用鑑權解出的那個值，不是請求體裡任何欄位——見模組頂部安全邊界說明。
            task = at.claim_next(
                conn, capacity=(auth_ok and capacity_requested),
                owner_user_id=worker["owner_user_id"],
            )
    finally:
        conn.close()

    return jsonify({"task": task, "server_time": bridge_db.now()})


@bp.route("/result", methods=["POST"])
def result():
    data = request.get_json(silent=True) or {}
    public_id = str(data.get("public_id") or "")
    lease_token = str(data.get("lease_token") or "")
    outcome = str(data.get("outcome") or "")
    if not public_id or not lease_token or not outcome:
        return jsonify({"ok": False, "reason": "missing_fields"}), 400

    # 防禦性檢查，不只信 submit_result 內部的判斷（原則：schema CHECK 是最後一道，
    # 不是唯一一道）：outcome != done 卻帶了 result，直接整請求拒收並記 log，
    # 這種形狀通常代表 worker 端邏輯壞了，值得知道而不是悄悄丟棄那個 result。
    if outcome != "done" and data.get("result") is not None:
        log.error("[agent_bridge] public_id=%s outcome=%s 卻帶了 result，拒收整個請求",
                   public_id, outcome)
        return jsonify({"ok": False, "reason": "result_with_non_done_outcome"}), 400

    conn = bridge_db.get_conn()
    try:
        with conn:
            outcome_kind = at.submit_result(
                conn, public_id=public_id, lease_token=lease_token, outcome=outcome,
                result=data.get("result"),
                failure_kind=data.get("failure_kind"),
                failure_detail=(data.get("failure_detail") or "")[:2000] or None,
                engine=data.get("engine"), engine_version=data.get("engine_version"),
                model=data.get("model"), reasoning_effort=data.get("reasoning_effort"),
                sandbox_mode=data.get("sandbox_mode"), config_hash=data.get("config_hash"),
                exit_code=data.get("exit_code"), duration_ms=data.get("duration_ms"),
                result_bytes=data.get("result_bytes"),
            )
    finally:
        conn.close()

    if outcome_kind == "ok":
        return jsonify({"ok": True})
    if outcome_kind == "not_found":
        return jsonify({"ok": False, "reason": "not_found"}), 404
    if outcome_kind == "bad_outcome":
        return jsonify({"ok": False, "reason": "bad_outcome"}), 400
    # "stale"：lease 不符或任務已非 running（多半是被 reclaim_expired_leases 回收過）。
    # 這是**正常**行為，不是錯誤——worker 不該重試，見模組頂部設計說明。
    return jsonify({"ok": False, "reason": "stale_lease"}), 409
