# -*- coding: utf-8 -*-
"""範圍管理（260806a/c）——建立章/整書/跨書線程、範圍 item 增減，全部零 AI 調用。

`build_context_for_thread()` 是本檔案真正被其他四個入口（views_discuss.py／
views_roundtable.py／views_actions.py）消費的部分——統一組裝邏輯只寫一份，
不讓 site/BYOK/圓桌各自重新判斷一次「這個 item 是不是 source、要不要注入
user_id」。verse 範圍的線程完全不經過這裡，呼叫端自行判斷 thread['scope']，
繼續走 llm_chat.assemble_context() 舊路徑（260806a 的第一條迴歸紅線）。
"""
from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db
from . import discussions
from . import llm_chat

bp = Blueprint("scope", __name__)


def _item_from_payload(d: dict) -> dict:
    """把前端送來的一個 item 描述轉成 discussions.create_scoped_thread /
    add_scope_item 要的字典形狀，順手清一次型別。"""
    kind = d.get("kind") or "canon"
    return {
        "kind": kind,
        "book_id": d.get("book_id") if kind == "canon" else None,
        "source_id": int(d["source_id"]) if kind == "source" and d.get("source_id") else None,
        "s": int(d["s"]), "n": int(d["n"]), "label": (d.get("label") or "")[:200],
    }


def scope_items_to_context_items(conn, user_id: int, rows) -> list:
    """discussions.list_scope_items() 的 sqlite3.Row 列表 → llm_chat 要的字典
    列表，source 項注入 user_id（scope_items 表本身沒有這一列，見 260806b §3.3：
    落盤路徑靠 user_id/source_id 兩段式定位，thread 的擁有者就是這裡的 user_id，
    呼叫端已經核過 thread 歸屬，這裡不用再查一次)。"""
    out = []
    for r in rows:
        item = {"kind": r["kind"], "book_id": r["book_id"], "s": r["s"], "n": r["n"], "label": r["label"]}
        if r["kind"] == "source":
            item["user_id"] = user_id
            item["source_id"] = r["source_id"]
        out.append(item)
    return out


def build_context_for_thread(conn, thread, site_tier: bool = False):
    """260806c CP4：非 verse 線程的統一組裝入口。回傳
    {"ok": True, "context", "fidelity", "has_gold", "has_source"} 或
    {"ok": False, "rejection": {...}}——呼叫端據 ok 分支，rejection 直接透傳
    給前端組三選項訊息（各入口站方/BYOK 文案不同，不寫死在這裡）。"""
    rows = discussions.list_scope_items(conn, thread["id"], include_removed=False)
    items = scope_items_to_context_items(conn, thread["user_id"], rows)
    fidelity, rejection = llm_chat.resolve_scope_fidelity(items, site_tier=site_tier)
    if fidelity is None:
        return {"ok": False, "rejection": rejection}
    context = llm_chat.assemble_scope_context(items, fidelity)
    return {
        "ok": True, "context": context, "fidelity": fidelity,
        "has_gold": fidelity == "F1",
        "has_source": any(it["kind"] == "source" for it in items),
        "has_digest": fidelity == "F3",
    }


@bp.route("/ai-demo/api/scope/thread", methods=["POST"])
@login_required
def api_create_scope_thread():
    """建章/整書/跨書線程（單 AI，非圓桌——圓桌走 views_roundtable.py 既有的
    建線程端點，260806c CP1 已經給它加了 scope/items 參數）。"""
    data = request.get_json(silent=True) or {}
    scope = data.get("scope")
    if scope not in ("chapter", "book", "set"):
        return jsonify({"error": "scope 必須是 chapter/book/set"}), 400
    items_in = data.get("items") or []
    if not items_in:
        return jsonify({"error": "範圍至少要一個 item"}), 400
    try:
        items = [_item_from_payload(it) for it in items_in]
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "item 格式不正確"}), 400

    scope_label = (data.get("scope_label") or items[0]["label"])[:200]
    title = (data.get("title") or scope_label)[:60]
    book_id = items[0].get("book_id") or ""  # 代表性書名（跨書時取第一項），僅供展示，權威在 scope_items

    conn = discussions.get_conn()
    thread_id = discussions.create_scoped_thread(
        conn, g.user["id"], book_id, -1, title, scope, scope_label, items)
    conn.close()
    # 260806c CP5-2：連帶回傳保真度/token 估值，前端 chip 才有東西可顯示——
    # 不用再多打一次 fake-key prepare 才知道「這個範圍打算怎麼讀」。
    # BYOK 上限用來估（一般夠用），site_ok 另外算一次站方硬頂，供成本卡/chip
    # 標「站方免費檔進不去，要用自己的金鑰」的判斷用。
    fidelity, _rej = llm_chat.resolve_scope_fidelity(items, site_tier=False)
    estimated_tokens = llm_chat.estimate_scope_tokens(items, fidelity or "F2")
    site_fidelity, _site_rej = llm_chat.resolve_scope_fidelity(items, site_tier=True)
    return jsonify({
        "ok": True, "thread_id": thread_id,
        "fidelity": fidelity, "estimated_tokens": estimated_tokens,
        "site_ok": site_fidelity is not None,
    })


@bp.route("/ai-demo/api/scope/thread/<int:thread_id>/items", methods=["GET"])
@login_required
def api_list_scope_items(thread_id):
    """260806c CP5-2：重開既有範圍線程（歷史列表點入／討論面板重載）時，前端
    要能重建 chip／浮層——回傳 item 列表＋同一份 fidelity/estimated_tokens/
    site_ok（跟建線程時同一份計算，不建兩套口徑）。"""
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    rows = discussions.list_scope_items(conn, thread_id, include_removed=False)
    items = scope_items_to_context_items(conn, thread["user_id"], rows)
    conn.close()
    fidelity, _rej = llm_chat.resolve_scope_fidelity(items, site_tier=False)
    estimated_tokens = llm_chat.estimate_scope_tokens(items, fidelity or "F2")
    site_fidelity, _site_rej = llm_chat.resolve_scope_fidelity(items, site_tier=True)
    # 260806c CP5-2/6-2：source 項若對應的 user_sources 行已被刪（軟刪，見
    # db.delete_user_source），前端 chip 浮層要能看出來——跟 llm_chat._source_block()
    # 送給 AI 的「來源已由用戶刪除」替換行是同一件事的兩處呈現，不能只有 AI 那邊
    # 知道、UI 這邊還裝作文獻還在。kosa.db 跟 discussions.db 是兩個連接，這裡另開一個。
    kconn = db.get_db()
    out_items = []
    for r in rows:
        d = dict(r)
        if d["kind"] == "source":
            src = db.get_user_source(kconn, thread["user_id"], d["source_id"])
            d["source_deleted"] = src is None
        elif d["kind"] == "canon":
            # 260806c CP8-2：前端章目錄/聚焦 UI 要知道哪個 item 是「大範圍骨架」——
            # 跟 assemble_scope_context 判斷要不要走 F3 骨架用同一個函式，不建第二套口徑。
            d["is_large"] = llm_chat._is_large_canon_item(d)  # noqa: SLF001（站內模組間既有慣例）
        out_items.append(d)
    kconn.close()
    return jsonify({
        "items": out_items,
        "fidelity": fidelity, "estimated_tokens": estimated_tokens,
        "site_ok": site_fidelity is not None,
    })


@bp.route("/ai-demo/api/scope/thread/<int:thread_id>/items", methods=["POST"])
@login_required
def api_add_scope_item(thread_id):
    data = request.get_json(silent=True) or {}
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    try:
        item = _item_from_payload(data)
    except (KeyError, ValueError, TypeError):
        conn.close()
        return jsonify({"error": "item 格式不正確"}), 400
    item_id = discussions.add_scope_item(conn, thread_id, item)
    conn.close()
    return jsonify({"ok": True, "id": item_id})


@bp.route("/ai-demo/api/scope/thread/<int:thread_id>/items/<int:item_id>", methods=["DELETE"])
@login_required
def api_remove_scope_item(thread_id, item_id):
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    discussions.remove_scope_item(conn, thread_id, item_id)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/ai-demo/api/scope/thread/<int:thread_id>/items/<int:item_id>/focus", methods=["PUT"])
@login_required
def api_set_scope_item_focus(thread_id, item_id):
    """260806a §2.3：F3 聚焦交互——CP8 才會真正用到（大書摘要樹），端點現在一併
    建好，CP4 不寫任何調用它的前端，零風險。"""
    data = request.get_json(silent=True) or {}
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    discussions.set_scope_item_focus(conn, thread_id, item_id, bool(data.get("focus", True)))
    conn.close()
    return jsonify({"ok": True})
