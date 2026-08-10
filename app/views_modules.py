# -*- coding: utf-8 -*-
"""通用「模組」端點（260811 Phase 2）——把 translate／單 AI 討論／自訂動作／
圓桌四個舊概念收斂成一個：指令（system prompt 核心）＋觸發方式＋一或多位
AI 參與者。「圓桌」作為獨立 UI 概念就此消融——它只是「參與者數 > 1 的模組」
長什麼樣，底層的圓桌引擎（發言權架構、BYOK prepare/瀏覽器直呼/commit、
local:codex 非同步橋接）100% 複用，不重寫。

本檔案自己**零 AI 調用**——CRUD 純粹是資料操作；唯一的例外是 /start，它把
一個模組定義變成一個既有意義上的圓桌線程（discussions.create_roundtable），
之後每一輪真正的模型呼叫，前端一律走既有的 app/views_roundtable.py 端點
（/prepare /commit /call_local /say），這裡完全不碰。

Ownership：一律 404（不是 403）——同 app/views_actions.py 對「這個 id 不是你的」
的既定處理，理由同樣是不暴露路徑存在性（見 app/roles.py 對 admin_only 的
同一條理由）。"""
import json

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db, discussions, engines, llm_chat, module_templates, openai_compat, views_scope

bp = Blueprint("modules", __name__)

# 跟 app/views_actions.py 的 user_ai_actions 同一組上限（名稱 chip 顯示、指令
# 核心長度）——模組是那個功能的收斂延伸，不另立一套經濟學。
_NAME_MAX = 24
_INSTRUCTION_MAX = 8000
_TEMPLATE_KEY_MAX = 60
# 席位顯示名上限跟既有圓桌席位（discussions.add_participant 的 name[:40]）一致。
_PARTICIPANT_NAME_MAX = 40
_TRIGGER_KINDS = ("verse", "word", "scope", "general")
# 觸發時送進第一則訊息的文字上限——跟站內其餘 message 欄位（/say、/call 的
# message）同一口徑（4000 字元），不單獨開一套。
_TRIGGER_MESSAGE_MAX = 4000


def _module_to_dict(conn, m):
    participants = db.list_module_participants(conn, m["id"])
    return {
        "id": m["id"], "name": m["name"], "instruction": m["instruction"],
        "trigger_kind": m["trigger_kind"],
        "attach_context": bool(m["attach_context"]), "attach_cite": bool(m["attach_cite"]),
        "params_json": m["params_json"], "template_key": m["template_key"],
        "pinned": bool(m["pinned"]), "sort_order": m["sort_order"],
        "created_at": m["created_at"], "updated_at": m["updated_at"],
        "participants": [
            {"id": p["id"], "name": p["name"], "engine_spec": p["engine_spec"],
             "sort_order": p["sort_order"]}
            for p in participants
        ],
    }


def _normalize_params_json(data):
    """接受 dict（前端表單直接送物件）或已序列化的字串，兩者都正規化成一個
    可以直接存進 params_json 欄位的字串或 None——跟 views_actions.create_action
    的 `json.dumps(data.get("params"))` 同一寬鬆度，但這裡欄位名是
    `params_json`（跟 db 欄位同名，前端不用再記一個不同的鍵）。"""
    params = data.get("params_json")
    if isinstance(params, dict):
        return json.dumps(params) if params else None
    if isinstance(params, str) and params.strip():
        return params.strip()
    return None


def _validate_participants(data):
    """回傳 (cleaned, error_response_or_None)。cleaned 是
    [{"name":str,"engine_spec":str|None}, ...]——engine_spec 允許 None（＝跟隨
    使用者主力模型），只在 /start 真的要建線程時才需要解析出一個具體值
    （見 _resolve_participants_for_start），建立/編輯模組階段不強制。"""
    participants_in = data.get("participants")
    if not isinstance(participants_in, list) or not participants_in:
        return None, (jsonify({"error": "至少要一位參與者"}), 400)
    if len(participants_in) > discussions.MAX_RT_PARTICIPANTS:
        return None, (jsonify({"error": f"最多 {discussions.MAX_RT_PARTICIPANTS} 位參與者"}), 400)
    cleaned = []
    for p in participants_in:
        if not isinstance(p, dict):
            return None, (jsonify({"error": "participants 格式不正確"}), 400)
        spec = p.get("engine_spec")
        spec = spec.strip() if isinstance(spec, str) and spec.strip() else None
        if spec is not None and not engines.engine_spec_ok(spec, g.get("user")):
            return None, (jsonify({"error": f"無效的 engine_spec：{spec}"}), 400)
        name = (p.get("name") or "").strip()[:_PARTICIPANT_NAME_MAX]
        if not name:
            return None, (jsonify({"error": "每位參與者都要有名字"}), 400)
        cleaned.append({"name": name, "engine_spec": spec})
    return cleaned, None


@bp.route("/api/modules", methods=["GET"])
@login_required
def api_list_modules():
    conn = db.get_db()
    rows = db.list_modules(conn, g.user["id"])
    out = [_module_to_dict(conn, m) for m in rows]
    conn.close()
    return jsonify({"modules": out})


@bp.route("/api/modules", methods=["POST"])
@login_required
def api_create_module():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()[:_NAME_MAX]
    instruction = (data.get("instruction") or "").strip()[:_INSTRUCTION_MAX]
    if not name or not instruction:
        return jsonify({"error": "請填名稱與指令"}), 400
    trigger_kind = data.get("trigger_kind") if data.get("trigger_kind") in _TRIGGER_KINDS else "verse"
    cleaned, err = _validate_participants(data)
    if err:
        return err
    template_key = (data.get("template_key") or "").strip()[:_TEMPLATE_KEY_MAX] or None

    conn = db.get_db()
    with conn:
        module_id = db.create_module(
            conn, g.user["id"], name, instruction, trigger_kind,
            attach_context=bool(data.get("attach_context", True)),
            attach_cite=bool(data.get("attach_cite", True)),
            params_json=_normalize_params_json(data), template_key=template_key,
        )
        db.replace_module_participants(conn, module_id, cleaned)
    conn.close()
    return jsonify({"ok": True, "id": module_id})


@bp.route("/api/modules/<int:module_id>", methods=["PUT"])
@login_required
def api_update_module(module_id):
    data = request.get_json(silent=True) or {}
    conn = db.get_db()
    if not db.get_module(conn, g.user["id"], module_id):
        conn.close()
        return jsonify({"error": "找不到這個模組"}), 404

    fields = {}
    if "name" in data:
        name = (data.get("name") or "").strip()[:_NAME_MAX]
        if not name:
            conn.close()
            return jsonify({"error": "名稱不能是空的"}), 400
        fields["name"] = name
    if "instruction" in data:
        instruction = (data.get("instruction") or "").strip()[:_INSTRUCTION_MAX]
        if not instruction:
            conn.close()
            return jsonify({"error": "指令不能是空的"}), 400
        fields["instruction"] = instruction
    if "trigger_kind" in data:
        if data["trigger_kind"] not in _TRIGGER_KINDS:
            conn.close()
            return jsonify({"error": "無效的 trigger_kind"}), 400
        fields["trigger_kind"] = data["trigger_kind"]
    if "attach_context" in data:
        fields["attach_context"] = int(bool(data["attach_context"]))
    if "attach_cite" in data:
        fields["attach_cite"] = int(bool(data["attach_cite"]))
    if "pinned" in data:
        fields["pinned"] = int(bool(data["pinned"]))
    if "sort_order" in data:
        try:
            fields["sort_order"] = int(data["sort_order"])
        except (TypeError, ValueError):
            conn.close()
            return jsonify({"error": "無效的 sort_order"}), 400
    if "params_json" in data:
        fields["params_json"] = _normalize_params_json(data)

    cleaned = None
    if "participants" in data:
        cleaned, err = _validate_participants(data)
        if err:
            conn.close()
            return err

    with conn:
        if fields:
            db.update_module(conn, g.user["id"], module_id, **fields)
        if cleaned is not None:
            db.replace_module_participants(conn, module_id, cleaned)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/api/modules/<int:module_id>", methods=["DELETE"])
@login_required
def api_delete_module(module_id):
    conn = db.get_db()
    with conn:
        db.delete_module(conn, g.user["id"], module_id)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/api/module-templates", methods=["GET"])
@login_required
def api_list_module_templates():
    return jsonify({"templates": module_templates.TEMPLATES})


def _resolve_participants_for_start(conn, module_id, data):
    """回傳 (cleaned_participants, error_response_or_None)。cleaned 元素形狀
    是 discussions.create_roundtable 要的 {"name","engine_spec"}——engine_spec
    到這一步必須已經是具體值（'or:...' 或 'local:codex'），NULL 不能再往下傳，
    圓桌的席位身份跟既有圓桌一樣「邀請時就綁死一個模型」（見
    app/views_roundtable.py api_prepare 的同一句話）。

    resolved_specs：{"<participant_id>": "or:<model-id>", ...}，前端對每個
    engine_spec=NULL 的參與者，用瀏覽器 localStorage 裡使用者自己的主力模型
    設定（kosaResolveEngine）解出來再送上來——伺服器端沒有金鑰、也不知道
    是哪一台瀏覽器在按這個按鈕，這一步在架構上就是不可能在伺服器完成的。"""
    participants = db.list_module_participants(conn, module_id)
    if not participants:
        return None, (jsonify({"error": "這個模組沒有參與者"}), 400)
    resolved_specs = data.get("resolved_specs") or {}
    cleaned = []
    for p in participants:
        spec = p["engine_spec"]
        if not spec:
            raw = resolved_specs.get(str(p["id"]))
            spec = raw.strip() if isinstance(raw, str) and raw.strip() else None
        if not spec:
            return None, (jsonify({
                "error": "ENGINE_NOT_RESOLVED",
                "message": f"席位「{p['name']}」沒有指定模型，且這台瀏覽器沒有可用的預設引擎。",
            }), 400)
        if not engines.engine_spec_ok(spec, g.get("user")):
            return None, (jsonify({"error": f"無效的 engine_spec：{spec}"}), 400)
        cleaned.append({"name": p["name"], "engine_spec": spec})
    return cleaned, None


@bp.route("/api/modules/<int:module_id>/start", methods=["POST"])
@login_required
def api_start_module(module_id):
    """把一個模組定義變成一個圓桌線程——模組概念唯一真正「執行」的地方，本身
    零 AI 調用。回傳 {thread_id, participants}，前端用既有的 dLoadThread()
    打開既有的圓桌面板，之後完全走既有端點驅動，這裡不重複那套邏輯。

    請求體三選一（由存在哪些鍵決定，不看 module 自己的 trigger_kind——一個
    模組的按鈕可能出現在不只一種介面，body 形狀由呼叫它的那個介面決定，跟
    api_create_roundtable 判斷 scope 存在與否的既定作法一致）：
      · verse：{book, i}
      · scope：{scope, items, scope_label}（scope ∈ chapter/book/set，跟
        views_roundtable.api_create_roundtable 的既有分支同形狀）
      · general：{text}——自由文字，沒有書/頌固定，見下方 trigger_message。
    """
    data = request.get_json(silent=True) or {}
    conn = db.get_db()
    module = db.get_module(conn, g.user["id"], module_id)
    if not module:
        conn.close()
        return jsonify({"error": "找不到這個模組"}), 404
    cleaned, err = _resolve_participants_for_start(conn, module_id, data)
    conn.close()
    if err:
        return err

    dconn = discussions.get_conn()
    try:
        title = module["name"]
        if isinstance(data.get("scope"), str) and data.get("scope") in ("chapter", "book", "set"):
            items_in = data.get("items") or []
            if not items_in:
                return jsonify({"error": "範圍至少要一個 item"}), 400
            try:
                items = [views_scope._item_from_payload(it) for it in items_in]  # noqa: SLF001（站內模組間既有慣例，同 views_roundtable.api_create_roundtable 的用法）
            except (KeyError, ValueError, TypeError):
                return jsonify({"error": "item 格式不正確"}), 400
            scope_label = (data.get("scope_label") or items[0]["label"])[:200]
            book_id = items[0].get("book_id") or ""
            thread_id = discussions.create_roundtable(
                dconn, g.user["id"], book_id, -1, title, cleaned,
                scope=data["scope"], scope_label=scope_label, items=items)
            # 範圍模式的完整內容已經走 system prompt（build_context_for_thread），
            # 第一則訊息只放範圍標籤當留痕行——把整段範圍文字再貼一次進訊息，
            # 既是重複，也很容易撞上 message 4000 字元的上限（範圍可以是整書）。
            trigger_message = scope_label
        elif data.get("book") is not None and data.get("i") is not None:
            book = (data.get("book") or "").strip()[:200]
            try:
                sent_i = int(data.get("i"))
            except (TypeError, ValueError):
                return jsonify({"error": "缺少或無效的句號 i"}), 400
            thread_id = discussions.create_roundtable(dconn, g.user["id"], book, sent_i, title, cleaned)
            # verse 模式下這句原文本身就短，直接當第一則訊息——讓人類主持人一眼
            # 看到「這輪在討論哪一句」，跟範圍模式的權衡（見上面）不衝突。
            trigger_message = llm_chat.verse_text(book, sent_i)
        elif (data.get("text") or "").strip():
            text = data["text"].strip()[:_TRIGGER_MESSAGE_MAX]
            thread_id = discussions.create_roundtable(
                dconn, g.user["id"], "", -1, title, cleaned,
                scope="general", scope_label=None, items=[])
            trigger_message = text
        else:
            return jsonify({"error": "缺少觸發內容（book+i／scope+items／text 三選一）"}), 400

        # 260811：module_instruction 是**快照**，不是活引用——組好之後就是這個
        # 值，模組事後被編輯或刪除都不會回頭改動這個已經開始的線程（見
        # discussions.set_thread_module 與 tests/test_modules.py 的快照不變式）。
        instruction = module["instruction"].strip()
        if module["attach_cite"]:
            instruction = f"{instruction}\n\n{openai_compat.CITE_DISCIPLINE}"
        discussions.set_thread_module(dconn, thread_id, module_id, instruction)

        if trigger_message:
            discussions.add_message(dconn, thread_id, "user", trigger_message)

        participants_out = [
            {"id": p["id"], "name": p["name"], "engine_spec": p["engine_spec"],
             "color_idx": p["color_idx"], "removed": bool(p["removed_at"])}
            for p in discussions.list_participants(dconn, thread_id)
        ]
        return jsonify({"ok": True, "thread_id": thread_id, "participants": participants_out})
    finally:
        dconn.close()
