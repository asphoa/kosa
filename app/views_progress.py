"""每用戶偏好 / 學生站進度 的同步 API（登錄用戶；匿名返回 401 JSON）。

- /api/prefs           顯示偏好 {script, trLang, …}——跨設備漫遊，主站 read.html / preferences
                       與學生站 /learn 共用一份。
- /api/learn/progress  學生站進度 {kosa:[], done:[], week:N}——把 /learn 的 localStorage 上雲。

存取範式與 views_srs 一致：整量 JSON blob、最後寫入勝、未登錄 401（不能用 login_required 的
302，靜態頁 fetch 會跟去登錄頁）。合併策略在前端 pull 時做（並集 / 取較新）。
"""
import json
from flask import Blueprint, g, jsonify, request
from . import db

bp = Blueprint("progress", __name__)

_MAX_PREFS = 32 * 1024     # 偏好很小，32KB 綽綽有餘
_MAX_LEARN = 256 * 1024    # 進度（認領詞 id + 完成課 slug + 週）幾百項，256KB 足夠


def _get_blob(table):
    if g.get("user") is None:
        return jsonify({"auth": False}), 401
    conn = db.get_db()
    row = db.get_blob(conn, table, g.user["id"])
    conn.close()
    if not row:
        return jsonify({"auth": True, "data": None, "updated": 0})
    return jsonify({"auth": True, "data": json.loads(row["data"]), "updated": row["updated"]})


def _post_blob(table, cap):
    if g.get("user") is None:
        return jsonify({"auth": False}), 401
    payload = request.get_json(silent=True) or {}
    data = payload.get("data")
    if not isinstance(data, (dict, list)):
        return jsonify({"ok": False}), 400
    blob = json.dumps(data, ensure_ascii=False)
    if len(blob) > cap:
        return jsonify({"ok": False, "error": "too large"}), 413
    conn = db.get_db()
    with conn:
        db.upsert_blob(conn, table, g.user["id"], blob, payload.get("updated") or 0)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/api/prefs", methods=["GET"])
def prefs_get():
    return _get_blob("user_prefs")


@bp.route("/api/prefs", methods=["POST"])
def prefs_post():
    return _post_blob("user_prefs", _MAX_PREFS)


@bp.route("/api/learn/progress", methods=["GET"])
def learn_get():
    return _get_blob("learn_data")


@bp.route("/api/learn/progress", methods=["POST"])
def learn_post():
    return _post_blob("learn_data", _MAX_LEARN)
