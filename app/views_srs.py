"""SRS 同步 API：登錄用戶的生詞本 / FSRS 卡片 / 復習日誌，全量 JSON blob 存取。

前端（static/reader/srs-core.js）匿名時只用 localStorage；登錄後 GET 拉取合併、POST 推送。
未登錄返回 401 JSON（不能用 login_required 的 302 重定向，fetch 會跟去登錄頁）。
"""
import json
from flask import Blueprint, g, jsonify, request
from . import db, roles

bp = Blueprint("srs", __name__)

_MAX_BLOB = 800 * 1024   # 每用戶上限 800KB（幾千張卡綽綽有餘），防爆賬號庫


@bp.route("/api/whoami")
def whoami():
    """公開端點：登錄狀態（靜態頁導航條據此渲染與 Flask 頁一致的菜單）。"""
    u = g.get("user")
    unread = 0
    if u:
        conn = db.get_db()
        unread = db.unread_message_count(conn, u["id"])
        conn.close()
    return jsonify({
        "auth": bool(u),
        # ⚠ 不讀 users.is_admin 那一列（對授權永久無效，照它畫會給非 admin 的靜態頁
        # 導航亮出後台入口）。與 base.html 走同一個 roles.is_admin()——2026-08-01
        # 修 base.html 時漏了這個 JSON 端點，2026-08-03 補上。
        "admin": roles.is_admin(u),
        "name": u["username"] if u else None,
        "unread": unread,
    })


@bp.route("/api/srs", methods=["GET"])
def srs_get():
    if g.get("user") is None:
        return jsonify({"auth": False}), 401
    conn = db.get_db()
    row = conn.execute(
        "SELECT data, updated FROM srs_data WHERE user_id = ?", (g.user["id"],)
    ).fetchone()
    conn.close()
    if not row:
        return jsonify({"auth": True, "data": None, "updated": 0})
    return jsonify({"auth": True, "data": json.loads(row["data"]), "updated": row["updated"]})


@bp.route("/api/srs", methods=["POST"])
def srs_post():
    if g.get("user") is None:
        return jsonify({"auth": False}), 401
    payload = request.get_json(silent=True) or {}
    data = payload.get("data")
    if not isinstance(data, dict):
        return jsonify({"ok": False}), 400
    blob = json.dumps(data, ensure_ascii=False)
    if len(blob) > _MAX_BLOB:
        return jsonify({"ok": False, "error": "too large"}), 413
    conn = db.get_db()
    with conn:
        conn.execute(
            """INSERT INTO srs_data (user_id, data, updated) VALUES (?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated""",
            (g.user["id"], blob, int(payload.get("updated") or 0)),
        )
    conn.close()
    return jsonify({"ok": True})
