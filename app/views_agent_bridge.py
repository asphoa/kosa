# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接——**橋接面**（Mac worker 打的兩個端點）。

鑑權與 app 其餘所有路由完全不同的一套：不看 session、不看 cookie，只認
`Authorization: Bearer <KOSA_BRIDGE_TOKEN>`。這是刻意的——worker 是一個沒有
瀏覽器、沒有 session 的無人值守腳本，硬套 session 鑑權只會逼著把 token 存進
cookie jar 這種更脆弱的地方。

⚠ 這兩個端點必須在 app/csrf.py 的 EXEMPT_ENDPOINTS 裡登記（endpoint 名
`agent_bridge.poll` / `agent_bridge.result`）——全站 CSRF 守衛預設攔截所有
POST，worker 沒有 CSRF token 可帶，不登記這兩個會被 400 擋死。豁免站得住腳
的理由（見 app/csrf.py 頂部）：這是「非瀏覽器的外部調用方」，用的是它自己的
鑑權（這裡的 Bearer token），不是把 CSRF 關掉了事。

管理員面（人用瀏覽器點按鈕那邊）在 views_agent.py，兩邊刻意分成兩個藍圖：
鑑權模型完全不同，混在一個檔案裡容易讓人在改動時套錯鑑權方式。
"""
import hmac
import logging

from flask import Blueprint, request, jsonify

from . import agent_tasks as at
from . import config, db
from .ratelimit import client_ip, rate_ok

bp = Blueprint("agent_bridge", __name__, url_prefix="/api/agent-bridge")

log = logging.getLogger(__name__)

_AUTH_FAIL_MAX = 20
_AUTH_FAIL_WINDOW = 60


def _authorized() -> bool:
    """`hmac.compare_digest` 比對，不用 `==`——避免時序攻擊猜出 token。
    未設 `KOSA_BRIDGE_TOKEN`（`config.AGENT_ENABLED` 為 False）時**恆拒絕**，
    fail closed，不因為忘了設環境變量就悄悄變成無鑑權開放。"""
    if not config.AGENT_ENABLED:
        return False
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return False
    token = header[len("Bearer "):]
    return hmac.compare_digest(token, config.AGENT_BRIDGE_TOKEN)


@bp.before_request
def _guard():
    """鑑權失敗一律 401 + 空 body，**不區分**「沒帶 token」與「token 錯」——
    這與 views_auth 登入限流那次同一條克制原則：失敗訊息本身也是資訊。
    另外對失敗鑑權單獨限流（同一 IP 每分鐘 20 次），防暴力猜 token。"""
    if _authorized():
        return None
    ip = client_ip()
    if not rate_ok(f"agent-bridge-auth:{ip}", _AUTH_FAIL_MAX, _AUTH_FAIL_WINDOW):
        log.warning("[agent_bridge] IP %s 鑑權失敗已超限流，疑似暴力猜 token", ip)
        return jsonify({}), 429
    return jsonify({}), 401


@bp.route("/poll", methods=["POST"])
def poll():
    """worker 每輪必打的端點，兼三件事：①上報心跳＋認證健康狀態；②回收過期
    lease；③(有餘裕才)原子領一筆待處理任務。三件事故意合一，理由見模組頂部
    ——獨立心跳端點會製造「心跳活著、poll 壞了」這個更壞的假象。"""
    data = request.get_json(silent=True) or {}
    auth_ok = bool(data.get("auth_ok"))
    capacity_requested = bool(data.get("capacity"))

    conn = db.get_db()
    try:
        with conn:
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
            # 認證失效」，比連續跑出一串 error_auth 更誠實（見 views_agent_bridge
            # 對應的 kosa-agent 工作方案 §5「失敗必須可見」對照表）。
            task = at.claim_next(conn, capacity=(auth_ok and capacity_requested))
    finally:
        conn.close()

    return jsonify({"task": task, "server_time": db.now()})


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

    conn = db.get_db()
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
