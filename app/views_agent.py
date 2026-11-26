# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接——**管理員面**（人在瀏覽器裡點按鈕那邊）。

純個人使用，不是給學生用的功能：建立任務、看狀態、取消任務，全部掛
`@admin_required`。與 views_agent_bridge.py（Mac worker 打的那兩個端點）刻意
分成兩個藍圖——鑑權模型完全不同（這裡是既有 session，那邊是獨立 Bearer
token），混在一個檔案裡容易在改動時套錯鑑權方式。

結果只在 `status == 'done'` 時才顯示，其餘狀態一律不渲染任何模型產出——這條
紀律在模板層（templates/admin_agent.html）與這裡的 JSON 序列化（`_task_json`）
都要守住，任一處鬆了都等於讓「看起來像成功但其實是降級」的內容漏出去。

260811 Phase 3 T3.1：`agent_tasks`／`agent_worker_status` 已搬出 kosa.db、遷到
獨立的 bridge.db（見 app/bridge_db.py）——本檔案凡是呼叫 `agent_tasks.py`
函式的地方，連線一律換成 `bridge_db.get_conn()`；`db.get_db()`（kosa.db）
只在還需要寫 `admin_audit_log`（審計日誌，仍在 kosa.db）時才開，兩個連線
分開管理，同 app/views_roundtable.py 既有的 `conn`（discussions.db）＋
`kconn`（今為 bridge.db）雙連線寫法。"""
from flask import Blueprint, render_template, redirect, url_for, request, flash, g, jsonify

from . import db, bridge_db, agent_tasks as at, config
from .auth import admin_required

bp = Blueprint("agent", __name__, url_prefix="/admin/agent")

_PROMPT_MAX = 20000


def _task_json(row) -> dict:
    """對外 JSON 序列化——result 只在 done 時存在，其餘狀態連欄位都不出現，
    不是「欄位存在但是 null」。這個區分是刻意的：少一次「前端誤把 null 當
    合法空字串渲染」的機會。"""
    out = {
        "public_id": row["public_id"], "task_type": row["task_type"],
        "status": row["status"], "attempt": row["attempt"],
        "created_at": row["created_at"], "claimed_at": row["claimed_at"],
        "completed_at": row["completed_at"],
        "failure_kind": row["failure_kind"], "failure_detail": row["failure_detail"],
        "provenance": {
            "engine": row["engine"], "engine_version": row["engine_version"],
            "model": row["model"], "reasoning_effort": row["reasoning_effort"],
            "sandbox_mode": row["sandbox_mode"], "config_hash": row["config_hash"],
            "exit_code": row["exit_code"], "duration_ms": row["duration_ms"],
            "result_bytes": row["result_bytes"],
        },
    }
    if row["status"] == "done":
        out["result"] = row["result"]
    return out


@bp.route("/")
@admin_required
def index():
    conn = bridge_db.get_conn()
    tasks = at.list_recent_tasks(conn, limit=50)
    worker = at.get_worker_status(conn)
    conn.close()
    return render_template(
        "admin_agent.html", tasks=tasks, worker=worker,
        agent_enabled=config.AGENT_ENABLED,
    )


@bp.route("/tasks", methods=["POST"])
@admin_required
def create():
    if not config.AGENT_ENABLED:
        flash("此功能尚未設定（KOSA_BRIDGE_TOKEN 未設），已停用。", "error")
        return redirect(url_for("agent.index"))

    task_type = (request.form.get("task_type") or "").strip()
    prompt = (request.form.get("prompt") or "").strip()
    if task_type not in ("translate", "discuss"):
        flash("任務類型不正確。", "error")
        return redirect(url_for("agent.index"))
    if not prompt:
        flash("請輸入內容。", "error")
        return redirect(url_for("agent.index"))
    if len(prompt) > _PROMPT_MAX:
        flash(f"內容過長（上限 {_PROMPT_MAX} 字元）。", "error")
        return redirect(url_for("agent.index"))

    conn = bridge_db.get_conn()
    try:
        # 封號護欄——與 Mac 端 worker 自己的本地賬本是兩道獨立閘門（見 kosa-agent
        # 橋接方案）：這裡擋的是「建太多任務」，worker 那邊擋的是「跑太多次
        # codex」，兩者都要有，任一道漏了都可能悄悄滑進腳本化高頻的風險模式。
        # 260809：限流常量上收進 agent_tasks.under_caps()——圓桌點名
        # （views_roundtable.py）現在是第二個建立端，兩處各自維護一份常量
        # 遲早會有一邊改了另一邊沒改，這是共用配額池的唯一真相源。
        # 260811 T3.3：改成 per-owner——這裡的 owner 就是動作的 admin 本人。
        ok, reason = at.under_caps(conn, g.user["id"])
        if not ok:
            flash(reason, "error")
            return redirect(url_for("agent.index"))

        with conn:
            public_id = at.create_task(
                conn, g.user["username"], task_type, prompt,
                owner_user_id=g.user["id"])
    finally:
        conn.close()

    # 審計日誌活在 kosa.db（跟 agent_tasks 分屬兩個獨立 SQLite 檔案，260811
    # T3.1 之後不能再共用同一個連線寫兩張表）——單獨開一個連線寫這一行,
    # 失敗也不影響上面任務已經建立成功這件事(審計日誌從來就不是任務建立
    # 成敗的判準)。
    kosa_conn = db.get_db()
    with kosa_conn:
        db.log_admin_action(
            kosa_conn, g.user["id"], g.user["username"], "create_agent_task",
            f"建立 {task_type} 任務 {public_id}（{len(prompt)} 字元）")
    kosa_conn.close()

    flash(f"任務已送出（{public_id}），等待本機 worker 處理。", "info")
    return redirect(url_for("agent.index"))


@bp.route("/tasks/<public_id>.json")
@admin_required
def status(public_id):
    conn = bridge_db.get_conn()
    row = at.get_task(conn, public_id)
    conn.close()
    if row is None:
        return jsonify({"error": "not_found"}), 404
    return jsonify(_task_json(row))


@bp.route("/tasks/<public_id>/cancel", methods=["POST"])
@admin_required
def cancel(public_id):
    conn = bridge_db.get_conn()
    try:
        with conn:
            ok = at.cancel_task(conn, public_id)
    finally:
        conn.close()
    if ok:
        # 同 create() 的分工：審計日誌在 kosa.db，用獨立連線寫。
        kosa_conn = db.get_db()
        with kosa_conn:
            db.log_admin_action(
                kosa_conn, g.user["id"], g.user["username"], "cancel_agent_task",
                f"取消任務 {public_id}")
        kosa_conn.close()
        flash("任務已取消。", "info")
    else:
        flash("任務已終結，無法取消。", "error")
    return redirect(url_for("agent.index"))
