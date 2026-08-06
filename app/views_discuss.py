# -*- coding: utf-8 -*-
"""AI 逐頌討論 API（260804a §2.6）。全部 @login_required；thread 歸屬一律核對
user_id（discussions.get_thread/delete_thread 內建 WHERE user_id=?，不會讀寫到
別人的討論）。"""
from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db
from . import discussions
from . import llm_chat
from . import openai_compat
from . import gemini_byok

bp = Blueprint("discuss", __name__)


@bp.route("/ai-demo/api/discuss", methods=["POST"])
@login_required
def api_discuss():
    data = request.get_json(silent=True) or {}
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的句號 i"}), 400
    message = (data.get("message") or "").strip()[:4000]
    if not book or not message:
        return jsonify({"error": "缺少 book 或 message"}), 400
    thread_id = data.get("thread_id")
    ui_lang = (data.get("ui") or "zh").strip()

    conn = discussions.get_conn()
    remaining = discussions.remaining_today(conn, g.user["id"])
    if remaining <= 0:
        conn.close()
        return jsonify({
            "error": "QUOTA_EXCEEDED",
            "message": "今日 AI 討論額度已用盡，明日重置；你的對話已保存。",
        }), 429

    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return jsonify({"error": "討論串不存在或不屬於你"}), 404
        thread_id = thread["id"]
    else:
        thread_id = discussions.create_thread(conn, g.user["id"], book, sent_i, message)

    history = [
        {"role": m["role"], "content": m["content"]}
        for m in discussions.list_messages(conn, thread_id)
    ]
    history.append({"role": "user", "content": message})
    history = llm_chat.truncate_history(history)

    context_block = llm_chat.assemble_context(book, sent_i)
    try:
        reply = llm_chat.chat(history, context_block, ui_lang)
    except RuntimeError as e:
        conn.close()
        if str(e) == "QUOTA_EXCEEDED":
            return jsonify({
                "error": "QUOTA_EXCEEDED",
                "message": "站方 AI 額度暫時耗盡，請稍後再試；你的訊息未計入今日配額。",
            }), 429
        return jsonify({"error": f"AI 討論呼叫失敗：{e}"}), 502

    discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply, engine=llm_chat.CHAT_ENGINE)
    discussions.bump_usage(conn, g.user["id"])
    remaining = discussions.remaining_today(conn, g.user["id"])
    conn.close()
    return jsonify({
        "thread_id": thread_id, "reply": reply,
        "engine": llm_chat.CHAT_ENGINE, "remaining_today": remaining,
    })


@bp.route("/ai-demo/api/discuss/prepare", methods=["POST"])
@login_required
def api_discuss_prepare():
    """260805a §4.1：BYOK 討論的第一步——組裝 OpenRouter 請求規格，不呼叫任何
    AI，也不寫資料庫。金鑰只在瀏覽器，伺服器這裡連金鑰的影子都碰不到。"""
    data = request.get_json(silent=True) or {}
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的句號 i"}), 400
    message = (data.get("message") or "").strip()[:4000]
    if not book or not message:
        return jsonify({"error": "缺少 book 或 message"}), 400
    thread_id = data.get("thread_id")
    ui_lang = (data.get("ui") or "en").strip()
    model_id = (data.get("model") or "").strip() or None

    conn = discussions.get_conn()
    if not discussions.byok_under_abuse_cap(conn, g.user["id"]):
        conn.close()
        return jsonify({"error": "QUOTA_EXCEEDED", "message": "今日這個功能用量已達防濫用上限，明日重置。"}), 429

    history = []
    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return jsonify({"error": "討論串不存在或不屬於你"}), 404
        history = [{"role": m["role"], "content": m["content"]}
                   for m in discussions.list_messages(conn, thread["id"])]
    conn.close()

    history.append({"role": "user", "content": message})
    history = llm_chat.truncate_history(history)
    context_block = llm_chat.assemble_context(book, sent_i)
    spec = openai_compat.prepare_discuss_request(history, context_block, ui_lang, model_id=model_id)
    return jsonify(spec)


@bp.route("/ai-demo/api/discuss/prepare_own", methods=["POST"])
@login_required
def api_discuss_prepare_own():
    """260805c：「用戶自帶 Gemini 免費層金鑰」討論路徑的第一步——跟上面 OpenRouter
    版共用同一份 history 截斷/context 組裝，只是回傳 Gemini 形狀請求規格。
    仍套同一個 byok_usage 防濫用上限——那個上限的目的是防失控腳本狂寫
    discussions.db（見 discussions.py byok_under_abuse_cap 說明），跟「花誰的
    錢」無關，本路徑一樣會落庫，同樣的風險，不能因為金鑰是免費的就跳過。"""
    data = request.get_json(silent=True) or {}
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的句號 i"}), 400
    message = (data.get("message") or "").strip()[:4000]
    if not book or not message:
        return jsonify({"error": "缺少 book 或 message"}), 400
    thread_id = data.get("thread_id")
    ui_lang = (data.get("ui") or "en").strip()

    conn = discussions.get_conn()
    if not discussions.byok_under_abuse_cap(conn, g.user["id"]):
        conn.close()
        return jsonify({"error": "QUOTA_EXCEEDED", "message": "今日這個功能用量已達防濫用上限，明日重置。"}), 429
    history = []
    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return jsonify({"error": "討論串不存在或不屬於你"}), 404
        history = [{"role": m["role"], "content": m["content"]}
                   for m in discussions.list_messages(conn, thread["id"])]
    conn.close()

    history.append({"role": "user", "content": message})
    history = llm_chat.truncate_history(history)
    context_block = llm_chat.assemble_context(book, sent_i)
    spec = gemini_byok.prepare_own_discuss_request(history, context_block, ui_lang)
    return jsonify(spec)


@bp.route("/ai-demo/api/discuss/commit", methods=["POST"])
@login_required
def api_discuss_commit():
    """260805a §4.1：BYOK 討論的第二步——OpenRouter 呼叫在瀏覽器完成之後，把
    使用者訊息＋AI 回覆落庫。線程在這裡才建，OpenRouter 呼叫失敗就走不到
    這一步，不會像站方路徑那樣留空殼線程（見 260805a §9，那個既有小疣本輪
    刻意不動站方路徑）。"""
    data = request.get_json(silent=True) or {}
    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的句號 i"}), 400
    message = (data.get("message") or "").strip()[:4000]
    reply = (data.get("reply") or "").strip()[:16000]
    engine = (data.get("engine") or "").strip()[:100]
    title = (data.get("title") or "").strip() or message
    if not book or not message or not reply:
        return jsonify({"error": "缺少 book / message / reply"}), 400
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
    tokens_out = int(usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0

    conn = discussions.get_conn()
    thread_id = data.get("thread_id")
    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return jsonify({"error": "討論串不存在或不屬於你"}), 404
        thread_id = thread["id"]
    else:
        thread_id = discussions.create_thread(conn, g.user["id"], book, sent_i, title)

    discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply, engine=engine or None)
    discussions.bump_byok_usage(conn, g.user["id"], tokens_in=tokens_in, tokens_out=tokens_out)
    conn.close()
    return jsonify({"thread_id": thread_id, "remaining_today": None})


@bp.route("/ai-demo/api/discuss/threads")
@login_required
def api_discuss_threads():
    book = (request.args.get("book") or "").strip()
    i_arg = request.args.get("i")
    conn = discussions.get_conn()
    if book and i_arg is not None:
        try:
            sent_i = int(i_arg)
        except ValueError:
            conn.close()
            return jsonify({"error": "無效的 i"}), 400
        rows = discussions.list_threads_for_verse(conn, g.user["id"], book, sent_i)
    else:
        rows = discussions.list_all_threads(conn, g.user["id"])
    out = [
        {"id": r["id"], "book_id": r["book_id"], "sent_i": r["sent_i"],
         "title": r["title"], "updated_at": r["updated_at"],
         "roundtable": discussions.is_roundtable(conn, r["id"])}
        for r in rows
    ]
    conn.close()
    return jsonify({"threads": out})


@bp.route("/ai-demo/api/discuss/thread/<int:thread_id>")
@login_required
def api_discuss_thread(thread_id):
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    msgs = discussions.list_messages(conn, thread_id)
    participants = discussions.list_participants(conn, thread_id)
    conn.close()
    return jsonify({
        "thread": {"id": thread["id"], "book_id": thread["book_id"],
                   "sent_i": thread["sent_i"], "title": thread["title"]},
        "participants": [
            {"id": p["id"], "name": p["name"], "engine_spec": p["engine_spec"],
             "color_idx": p["color_idx"], "removed": bool(p["removed_at"])}
            for p in participants
        ],
        "messages": [
            {"role": m["role"], "content": m["content"], "engine": m["engine"],
             "participant_id": m["participant_id"], "created_at": m["created_at"]}
            for m in msgs
        ],
    })


@bp.route("/ai-demo/api/discuss/thread/<int:thread_id>", methods=["DELETE"])
@login_required
def api_discuss_thread_delete(thread_id):
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    discussions.delete_thread(conn, g.user["id"], thread_id)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/ai-demo/api/discuss/marks")
@login_required
def api_discuss_marks():
    book = (request.args.get("book") or "").strip()
    if not book:
        return jsonify({"error": "缺少 book"}), 400
    conn = discussions.get_conn()
    marks = discussions.marks_for_book(conn, g.user["id"], book)
    conn.close()
    return jsonify({"marks": marks})


# ---- AI 訊息釘選收藏（260804f §5.1，"Pin as Chapter" 判讀=收藏歸檔）----

@bp.route("/api/ai-pins", methods=["POST"])
@login_required
def api_create_pin():
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()[:16000]
    if not content:
        return jsonify({"error": "沒有可釘選的內容"}), 400
    book_id = (data.get("book_id") or "").strip()[:200] or None
    try:
        sent_i = int(data.get("sent_i")) if data.get("sent_i") is not None else None
    except (TypeError, ValueError):
        sent_i = None
    chapter_label = (data.get("chapter_label") or "").strip()[:100] or None
    engine = (data.get("engine") or "").strip()[:100] or None
    conn = db.get_db()
    with conn:
        pin_id = db.create_pin(conn, g.user["id"], content, book_id=book_id, sent_i=sent_i,
                                chapter_label=chapter_label, engine=engine)
    conn.close()
    return jsonify({"ok": True, "id": pin_id})


@bp.route("/api/ai-pins")
@login_required
def api_list_pins():
    conn = db.get_db()
    rows = db.list_pins(conn, g.user["id"])
    conn.close()
    return jsonify({"pins": [
        {"id": r["id"], "book_id": r["book_id"], "sent_i": r["sent_i"],
         "chapter_label": r["chapter_label"], "kind": r["kind"], "content": r["content"],
         "engine": r["engine"], "created_at": r["created_at"]}
        for r in rows
    ]})


@bp.route("/api/ai-pins/<int:pin_id>", methods=["DELETE"])
@login_required
def api_delete_pin(pin_id):
    conn = db.get_db()
    with conn:
        db.delete_pin(conn, g.user["id"], pin_id)
    conn.close()
    return jsonify({"ok": True})
