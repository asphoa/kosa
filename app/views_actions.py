# -*- coding: utf-8 -*-
"""用戶自訂 AI 動作（260804f §4）——CRUD＋執行。db.py 的表/CRUD 函式已就緒
（本檔案之前就建好），這裡補 API 路由。

執行範圍（本輪刻意收斂）：只走站方免費層（Gemini），計入跟 AI 討論同一份
每日配額，結果進 discussions.db 成為新線程的第一則訊息——完全複用討論面板
的存儲與 UI，不新建第二套呈現。openai_compat.prepare_action_request()（BYOK
OpenRouter 直連路徑）已經寫好且與此處組裝邏輯同源，但**尚未接路由／UI**——
留給下一輪；現在的自訂動作介面上不會出現「用我自己的模型」選項，避免介面
承諾了做不到的事。"""
import json

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db
from . import discussions
from . import llm_chat
from . import openai_compat
from . import views_scope
from . import retired

bp = Blueprint("actions", __name__)

_MAX_ACTIONS = 50
_NAME_MAX = 24
_PROMPT_MAX = 8000


def _row_to_dict(r):
    return {
        "id": r["id"], "name": r["name"], "prompt_text": r["prompt_text"],
        "engine_spec": r["engine_spec"], "params_json": r["params_json"],
        "scope": r["scope"], "attach_context": bool(r["attach_context"]),
        "attach_cite": bool(r["attach_cite"]), "pinned": bool(r["pinned"]),
        "sort_order": r["sort_order"],
    }


@bp.route("/api/ai-actions", methods=["GET"])
@login_required
def list_actions():
    conn = db.get_db()
    rows = db.list_ai_actions(conn, g.user["id"])
    conn.close()
    return jsonify({"actions": [_row_to_dict(r) for r in rows]})


@bp.route("/api/ai-actions", methods=["POST"])
@login_required
def create_action():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:_NAME_MAX]
    prompt_text = (data.get("prompt_text") or "").strip()[:_PROMPT_MAX]
    if not name or not prompt_text:
        return jsonify({"error": "請填名稱與指令"}), 400
    scope = data.get("scope") if data.get("scope") in ("verse", "word", "general") else "verse"
    conn = db.get_db()
    existing = db.list_ai_actions(conn, g.user["id"])
    if len(existing) >= _MAX_ACTIONS:
        conn.close()
        return jsonify({"error": f"已達上限（每人最多 {_MAX_ACTIONS} 個自訂動作）"}), 400
    with conn:
        action_id = db.create_ai_action(
            conn, g.user["id"], name, prompt_text,
            engine_spec=data.get("engine_spec"),
            params_json=json.dumps(data.get("params")) if data.get("params") else None,
            scope=scope,
            attach_context=bool(data.get("attach_context", True)),
            attach_cite=bool(data.get("attach_cite", True)),
        )
    conn.close()
    return jsonify({"ok": True, "id": action_id})


@bp.route("/api/ai-actions/<int:action_id>", methods=["PUT"])
@login_required
def update_action(action_id):
    data = request.get_json(silent=True) or {}
    allowed = {"name", "prompt_text", "engine_spec", "scope", "attach_context", "attach_cite", "pinned", "sort_order"}
    fields = {k: v for k, v in data.items() if k in allowed}
    if "name" in fields:
        fields["name"] = fields["name"].strip()[:_NAME_MAX]
    if "prompt_text" in fields:
        fields["prompt_text"] = fields["prompt_text"].strip()[:_PROMPT_MAX]
    if "attach_context" in fields:
        fields["attach_context"] = int(bool(fields["attach_context"]))
    if "attach_cite" in fields:
        fields["attach_cite"] = int(bool(fields["attach_cite"]))
    if "pinned" in fields:
        fields["pinned"] = int(bool(fields["pinned"]))
    conn = db.get_db()
    if not db.get_ai_action(conn, g.user["id"], action_id):
        conn.close()
        return jsonify({"error": "找不到這個動作"}), 404
    with conn:
        db.update_ai_action(conn, g.user["id"], action_id, **fields)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/api/ai-actions/<int:action_id>", methods=["DELETE"])
@login_required
def delete_action(action_id):
    conn = db.get_db()
    with conn:
        db.delete_ai_action(conn, g.user["id"], action_id)
    conn.close()
    return jsonify({"ok": True})


def _action_text_and_context(data):
    """260806c CP4-2：自訂動作的第五入口——有 thread_id 且該線程非 verse 範圍時，
    「要對它執行動作的文本」換成整個範圍的組裝結果（views_scope 統一組裝），
    verse 模式（無 thread_id 或 thread_id 指向 verse 線程）完全走舊路徑
    （llm_chat.verse_text／assemble_context，逐字節不變）。動作本身的 prompt
    組裝（build_action_prompt）不需要另開範圍版——它沒有 verse 版的三態金標
    框架，直接把範圍組裝結果當 text 餵進去即可，attach_context 對範圍模式
    沒有意義（範圍文本本身就是「上下文」），一律不重複附加。
    回傳 (text, context, fidelity_or_None, error_or_None)。呼叫端自行負責 verse
    模式（thread_id 缺席或指向 verse 線程）的 book/i 驗證與組裝，這裡不重複做。"""
    thread_id = data.get("thread_id")
    if not thread_id:
        return None, None, None, None  # verse 模式，呼叫端自行處理

    dconn = discussions.get_conn()
    thread = discussions.get_thread(dconn, g.user["id"], int(thread_id))
    if not thread:
        dconn.close()
        return None, None, None, (jsonify({"error": "討論串不存在或不屬於你"}), 404)
    if thread["scope"] == "verse":
        dconn.close()
        return None, None, None, None  # verse 線程，走舊路徑

    built = views_scope.build_context_for_thread(dconn, thread, site_tier=False)
    dconn.close()
    if not built["ok"]:
        r = built["rejection"]
        return None, None, None, (jsonify({
            "error": "SCOPE_TOO_LARGE",
            "message": f"此範圍約 {r['estimated_tokens']} token，超出直讀上限（{r['budget']} token）。",
            "estimated_tokens": r["estimated_tokens"], "budget": r["budget"],
        }), 413)
    return built["context"], "", built["fidelity"], None


@bp.route("/api/ai-actions/<int:action_id>/prepare", methods=["POST"])
@login_required
def prepare_action(action_id):
    """260805a §5.1：自訂動作的 BYOK 版——組裝 OpenRouter 請求規格，不呼叫任何
    AI。`openai_compat.prepare_action_request()` 260804 晚間就寫好了、一直
    零呼叫（views_actions.py 當時的注釋原話：「尚未接路由／UI，留給下一輪」）
    ——這一輪就是那個下一輪，直接復用，不重寫組裝邏輯。"""
    data = request.get_json(silent=True) or {}
    ui_lang = (data.get("ui") or "en").strip()
    model_id = (data.get("model") or "").strip() or None

    conn = db.get_db()
    action = db.get_ai_action(conn, g.user["id"], action_id)
    conn.close()
    if not action:
        return jsonify({"error": "找不到這個動作"}), 404

    scope_text, scope_ctx, _fidelity, err = _action_text_and_context(data)
    if err:
        return err
    if scope_text is not None:
        vtext, ctx = scope_text, scope_ctx
    else:
        book = (data.get("book") or "").strip()[:200]
        try:
            sent_i = int(data.get("i"))
        except (TypeError, ValueError):
            return jsonify({"error": "缺少或無效的句號 i"}), 400
        vtext = llm_chat.verse_text(book, sent_i)
        ctx = llm_chat.assemble_context(book, sent_i) if action["attach_context"] else ""
    try:
        spec = openai_compat.prepare_action_request(
            dict(action), vtext, context=ctx, ui_lang=ui_lang, model_id=model_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(spec)


@bp.route("/api/ai-actions/<int:action_id>/prepare_own", methods=["POST"])
@login_required
def prepare_own_action(action_id):
    """260810 退役：自訂動作的「用戶自帶 Gemini 免費層金鑰」版——own:gemini
    整條刪除，改用 OpenRouter BYOK（/api/ai-actions/<id>/prepare）。見
    app/retired.py。"""
    return retired.gone("Own-key Gemini custom action")


@bp.route("/api/ai-actions/<int:action_id>/run", methods=["POST"])
@login_required
def run_action(action_id):
    """260810 退役：自訂動作的站方引擎執行路徑——站方 Gemini 金鑰已吊銷，改用
    OpenRouter BYOK（/api/ai-actions/<id>/prepare）。見 app/retired.py。"""
    return retired.gone("Site-engine custom action")
