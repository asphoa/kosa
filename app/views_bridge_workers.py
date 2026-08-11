# -*- coding: utf-8 -*-
"""kosa ⇄ codex agent 橋接——worker 身分管理（260811 Phase 3 T3.2）。

使用者在這裡管理**自己的** worker 身分（Mac 上跑的無人值守輪詢腳本），取代
單一共享的 `KOSA_BRIDGE_TOKEN`（見 app/config.py 對該環境變量退役的說明）。
每個 worker 一把獨立的 bearer token，只在建立當下的這一次 API 回應裡出現一次，
資料庫只留 sha256 雜湊——跟密碼儲存同一個道理，即使 bridge.db 檔案外洩，
也拿不回可用的憑證。

⚠ 這三個端點刻意掛 `@login_required`，不是 `@admin_required`／
`@creator_required`：任何登入使用者都能替自己註冊 worker，這**不代表**任何人
都能真的拿它做事——local:<tool>（今天實際存在的只有 local:codex）這個工具
本身仍然只對 creator 開放（見 app/engines.py 的 `engine_spec_ok()`）。
讓「能不能有一個 worker 身分」與「能不能真的把工作派給它」分開判斷是刻意
設計：將來若有一天真的要開放 local: 席位給更多使用者，不需要再補一輪「先讓
大家能註冊 worker」的遷移；今天一個非 creator 使用者即使建了 worker、它的
poll 也只會領到屬於同一個 owner_user_id 的任務——而非 creator 使用者從來就
建不出 local:<tool> 任務（engine_spec_ok 擋在更上游），所以這個 worker 實務
上永遠領不到東西，並非授權漏洞，只是暫時的空轉。

⚠ 260811 T3.3/T3.4 更新（把上面這段原本「T3.3/T3.4 才會把這個口子打開給更多
人」的舊字句更正掉，避免誤導後來的人）：T3.3/T3.4 都已經跑完，但**都沒有**
打開這個口子——T3.3 做的是 per-owner 配額／janitor（跟誰能建 local: 任務無關），
T3.4 做的是 engine_spec_ok() 從只認 `local:codex` 一般化成 `local:<tool>`
正則（見該函式 docstring），存取門檻本身仍是 `roles.is_creator(user)`，逐字節
沒動。是否要真的開放給更多使用者是一個獨立、明確的產品決策，尚未有任何一輪
任務書排定要做這件事。

Ownership：GET／POST 走既有 `login_required` 天然限定在呼叫者自己的
owner_user_id（建立時寫的就是 `g.user["id"]`，列表查詢的 WHERE 子句同理，
不可能看到別人的）；DELETE 對「不是你的 worker id」回 404——同
app/views_modules.py 對「這個 id 不是你的」在 GET/PUT 端點的既定處理，理由
同樣是不暴露路徑存在性。

⚠ 與 views_modules.py 的一處不同，特別記一筆：views_modules.py 的
`api_delete_module` 對「刪除別人的模組」其實回 200（DB 層 WHERE user_id 過濾
掉、rowcount=0，端點本身不特意回錯，見 tests/test_modules.py 對應斷言）——
不是本檔案抄錯了那個先例。這裡刻意選擇明確的 404（架構指南對這個端點的
原始描述也是這樣寫的），因為撤銷是終態、且撤銷動作本身涉及一個機敏憑證的
生死，讓呼叫端能區分「成功撤銷」與「這裡什麼也沒發生」比模組刪除那種
單純的資料清理更有價值。"""
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import agent_tasks as at
from . import bridge_db

bp = Blueprint("bridge_workers", __name__)

_NAME_MAX = 60
# 「online-ish」判斷用的近期窗口——260811 T3.7 起改讀 app/agent_tasks.py 的
# ONLINE_WINDOW_SECONDS（單一權威常量，取代這裡原本自己硬編碼的 180；
# 那個常量的 docstring 記錄了為什麼要收斂、跟哪幾處對齊）。


def _worker_to_dict(row) -> dict:
    """對外序列化——**絕不**包含 `token_hash`（連雜湊都不對外露，沒有理由讓
    使用者自己的瀏覽器看到這個值，即使只是雜湊；資料層 `list_workers()` 給
    的是全部欄位，過濾在這裡做，同 views_agent.py `_task_json()` 對 result
    欄位的既定作法）。"""
    online = False
    if row["last_seen_at"] and not row["revoked_at"]:
        try:
            last_seen = datetime.fromisoformat(row["last_seen_at"])
            online = (datetime.now(timezone.utc) - last_seen).total_seconds() <= at.ONLINE_WINDOW_SECONDS
        except ValueError:
            online = False
    return {
        "id": row["id"],
        "name": row["name"],
        "protocol_version": row["protocol_version"],
        "last_seen_at": row["last_seen_at"],
        "revoked": bool(row["revoked_at"]),
        "revoked_at": row["revoked_at"],
        "online": online,
        "created_at": row["created_at"],
    }


@bp.route("/api/bridge/workers", methods=["GET"])
@login_required
def api_list_workers():
    conn = bridge_db.get_conn()
    rows = at.list_workers(conn, g.user["id"])
    conn.close()
    # 260811 T3.7：附帶 min_protocol_version——供 templates/preferences.html
    # 判斷要不要對某個 worker 的 protocol_version 標「協定版本過舊」徽章。
    # 前端不該自己硬編碼這個數字（那會變成第二份不會跟著 app/agent_tasks.py
    # 的 MIN_PROTOCOL_VERSION 一起改的複本），直接把伺服端這個唯一權威值
    # 隨列表回應帶出去。
    return jsonify({
        "workers": [_worker_to_dict(r) for r in rows],
        "min_protocol_version": at.MIN_PROTOCOL_VERSION,
    })


@bp.route("/api/bridge/workers", methods=["POST"])
@login_required
def api_create_worker():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:_NAME_MAX]
    if not name:
        return jsonify({"error": "請輸入名稱"}), 400

    conn = bridge_db.get_conn()
    with conn:
        worker_id, token = at.create_worker(conn, owner_user_id=g.user["id"], name=name)
    conn.close()
    # ⚠ token 只在這個回應裡出現一次——沒有任何 GET 端點能再拿回它，見
    # app/agent_tasks.py create_worker() 與模組頂部說明。
    return jsonify({"ok": True, "worker_id": worker_id, "token": token})


@bp.route("/api/bridge/workers/<int:worker_id>", methods=["DELETE"])
@login_required
def api_revoke_worker(worker_id):
    conn = bridge_db.get_conn()
    with conn:
        ok = at.revoke_worker(conn, g.user["id"], worker_id)
    conn.close()
    if not ok:
        # 不是你的／不存在／早已撤銷過，一律 404、不特意區分——見模組頂部
        # 與 app/agent_tasks.py revoke_worker() 對這個選擇的說明。
        return jsonify({"error": "not_found"}), 404
    return jsonify({"ok": True})
