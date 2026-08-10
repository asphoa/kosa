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
from . import views_scope

bp = Blueprint("discuss", __name__)


@bp.route("/ai-demo/api/discuss", methods=["POST"])
@login_required
def api_discuss():
    data = request.get_json(silent=True) or {}
    book = (data.get("book") or "").strip()[:200]
    message = (data.get("message") or "").strip()[:4000]
    thread_id = data.get("thread_id")
    ui_lang = (data.get("ui") or "zh").strip()

    # 260806c CP4-2：sent_i 只在「新建 verse 線程」時是必填——續接既有線程
    # （尤其非 verse 範圍）不需要它，thread_id 本身就足夠定位。
    sent_i = None
    if not thread_id:
        try:
            sent_i = int(data.get("i"))
        except (TypeError, ValueError):
            return jsonify({"error": "缺少或無效的句號 i"}), 400
        if not book:
            return jsonify({"error": "缺少 book"}), 400
    if not message:
        return jsonify({"error": "缺少 message"}), 400

    conn = discussions.get_conn()
    remaining = discussions.remaining_today(conn, g.user["id"])
    if remaining <= 0:
        conn.close()
        return jsonify({
            "error": "QUOTA_EXCEEDED",
            "message": "今日 AI 討論額度已用盡，明日重置；你的對話已保存。",
        }), 429

    thread = None
    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return jsonify({"error": "討論串不存在或不屬於你"}), 404
        thread_id = thread["id"]
        book, sent_i = thread["book_id"], thread["sent_i"]
    else:
        thread_id = discussions.create_thread(conn, g.user["id"], book, sent_i, message)

    history = [
        {"role": m["role"], "content": m["content"]}
        for m in discussions.list_messages(conn, thread_id)
    ]
    history.append({"role": "user", "content": message})
    history = llm_chat.truncate_history(history)

    is_scope = thread is not None and thread["scope"] != "verse"
    if is_scope:
        built = views_scope.build_context_for_thread(conn, thread, site_tier=True)
        if not built["ok"]:
            conn.close()
            r = built["rejection"]
            return jsonify({
                "error": "SCOPE_TOO_LARGE",
                "message": f"此範圍約 {r['estimated_tokens']} token，超出站方免費檔上限"
                           f"（{r['budget']} token）。可改為：① 選具體章直讀；"
                           f"② 換到你自己的金鑰（own:gemini 免費層即可）。",
                "estimated_tokens": r["estimated_tokens"], "budget": r["budget"],
            }), 413
    try:
        if is_scope:
            reply, truncated = llm_chat.chat_scope(history, built["context"], ui_lang,
                                                    built["has_gold"], built["has_source"],
                                                    built["has_digest"])
        else:
            context_block = llm_chat.assemble_context(book, sent_i)
            reply, truncated = llm_chat.chat(history, context_block, ui_lang)
    except RuntimeError as e:
        conn.close()
        if str(e) == "QUOTA_EXCEEDED":
            return jsonify({
                "error": "QUOTA_EXCEEDED",
                "message": "站方 AI 額度暫時耗盡，請稍後再試；你的訊息未計入今日配額。",
            }), 429
        return jsonify({"error": f"AI 討論呼叫失敗：{e}"}), 502

    discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply,
                            engine=llm_chat.CHAT_ENGINE, truncated=truncated)
    # 260806a §4.1：頌計 1、章計 2、摘要級整書計 3——這是**範圍類型**的權重
    # 表，不是保真度的（一個 31 頌的小章即使剛好塞進 F1，依然算「章」計 2，
    # 不因為它恰好帶了金標就降回 1；F3/摘要級屬 CP8，尚未接線，這裡先不觸發）。
    weight = 1 if thread is None or thread["scope"] == "verse" else 2
    discussions.bump_usage(conn, g.user["id"], by=weight)
    remaining = discussions.remaining_today(conn, g.user["id"])
    conn.close()
    return jsonify({
        "thread_id": thread_id, "reply": reply, "truncated": truncated,
        "engine": llm_chat.CHAT_ENGINE, "remaining_today": remaining,
    })


def _prepare_common(data):
    """260806c CP4-2：兩個 BYOK prepare 端點（OpenRouter／own-Gemini）共用的
    history 組裝與範圍判斷，只有最後一步「組成哪種形狀的請求規格」不同，
    分岔邏輯只寫一份。回傳 (history, context_or_built, is_scope, thread, ui_lang)
    或 (None, (json_response, status), None, None, None) 表示要直接回應錯誤。"""
    book = (data.get("book") or "").strip()[:200]
    message = (data.get("message") or "").strip()[:4000]
    thread_id = data.get("thread_id")
    ui_lang = (data.get("ui") or "en").strip()

    sent_i = None
    if not thread_id:
        try:
            sent_i = int(data.get("i"))
        except (TypeError, ValueError):
            return None, (jsonify({"error": "缺少或無效的句號 i"}), 400), None, None, None
        if not book:
            return None, (jsonify({"error": "缺少 book"}), 400), None, None, None
    if not message:
        return None, (jsonify({"error": "缺少 message"}), 400), None, None, None

    conn = discussions.get_conn()
    if not discussions.byok_under_abuse_cap(conn, g.user["id"]):
        conn.close()
        return None, (jsonify({"error": "QUOTA_EXCEEDED", "message": "今日這個功能用量已達防濫用上限，明日重置。"}), 429), None, None, None

    thread = None
    history = []
    if thread_id:
        thread = discussions.get_thread(conn, g.user["id"], int(thread_id))
        if not thread:
            conn.close()
            return None, (jsonify({"error": "討論串不存在或不屬於你"}), 404), None, None, None
        history = [{"role": m["role"], "content": m["content"]}
                   for m in discussions.list_messages(conn, thread["id"])]
        book, sent_i = thread["book_id"], thread["sent_i"]

    history.append({"role": "user", "content": message})
    history = llm_chat.truncate_history(history)

    is_scope = thread is not None and thread["scope"] != "verse"
    if is_scope:
        built = views_scope.build_context_for_thread(conn, thread, site_tier=False)
        conn.close()
        if not built["ok"]:
            r = built["rejection"]
            return None, (jsonify({
                "error": "SCOPE_TOO_LARGE",
                "message": f"此範圍約 {r['estimated_tokens']} token，超出直讀上限"
                           f"（{r['budget']} token）。可改為選具體章直讀。",
                "estimated_tokens": r["estimated_tokens"], "budget": r["budget"],
            }), 413), None, None, None
        return history, built, True, thread, ui_lang

    conn.close()
    context_block = llm_chat.assemble_context(book, sent_i)
    return history, context_block, False, thread, ui_lang


@bp.route("/ai-demo/api/discuss/prepare", methods=["POST"])
@login_required
def api_discuss_prepare():
    """260805a §4.1：BYOK 討論的第一步——組裝 OpenRouter 請求規格，不呼叫任何
    AI，也不寫資料庫。金鑰只在瀏覽器，伺服器這裡連金鑰的影子都碰不到。"""
    data = request.get_json(silent=True) or {}
    model_id = (data.get("model") or "").strip() or None
    history, ctx, is_scope, thread, ui_lang = _prepare_common(data)
    if history is None:
        return ctx  # (response, status) 錯誤元組
    if is_scope:
        spec = openai_compat.prepare_discuss_request_scope(
            history, ctx["context"], ui_lang, ctx["has_gold"], ctx["has_source"], model_id=model_id,
            has_digest=ctx["has_digest"])
    else:
        spec = openai_compat.prepare_discuss_request(history, ctx, ui_lang, model_id=model_id)
    return jsonify(spec)


@bp.route("/ai-demo/api/discuss/prepare_own", methods=["POST"])
@login_required
def api_discuss_prepare_own():
    """260805c：「用戶自帶 Gemini 免費層金鑰」討論路徑的第一步——跟上面 OpenRouter
    版共用同一份 history 截斷/context 組裝，只是回傳 Gemini 形狀請求規格。
    仍套同一個 byok_usage 防濫用上限（跟「花誰的錢」無關，見 _prepare_common）。"""
    data = request.get_json(silent=True) or {}
    history, ctx, is_scope, thread, ui_lang = _prepare_common(data)
    if history is None:
        return ctx
    if is_scope:
        spec = gemini_byok.prepare_own_discuss_request_scope(
            history, ctx["context"], ui_lang, ctx["has_gold"], ctx["has_source"], ctx["has_digest"])
    else:
        spec = gemini_byok.prepare_own_discuss_request(history, ctx, ui_lang)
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
    # 260808：BYOK 路徑的 finish_reason 只有瀏覽器知道（呼叫在那邊發生，金鑰也只在
    # 那邊），伺服器無從自己重算，只能收前端報上來的旗標。但**不只信旗標**：正文
    # 裡若已帶著 byok.js 附的截斷警告，一律當截斷處理。防的是「日後有人在 read.html
    # 新增一處 commit 呼叫、忘了帶 truncated」——那正是這次要修的 bug 的複發形狀。
    truncated = bool(data.get("truncated")) or (llm_chat.TRUNCATION_SENTINEL in reply)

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
    discussions.add_message(conn, thread_id, "assistant", reply, engine=engine or None,
                            truncated=truncated)
    discussions.bump_byok_usage(conn, g.user["id"], tokens_in=tokens_in, tokens_out=tokens_out)
    conn.close()
    return jsonify({"thread_id": thread_id, "remaining_today": None,
                    "truncated": truncated})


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
         "scope": r["scope"], "scope_label": r["scope_label"],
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
                   "sent_i": thread["sent_i"], "title": thread["title"],
                   "scope": thread["scope"], "scope_label": thread["scope_label"]},
        "participants": [
            {"id": p["id"], "name": p["name"], "engine_spec": p["engine_spec"],
             "color_idx": p["color_idx"], "removed": bool(p["removed_at"])}
            for p in participants
        ],
        "messages": [
            {"role": m["role"], "content": m["content"], "engine": m["engine"],
             "participant_id": m["participant_id"], "created_at": m["created_at"],
             # 260808：重載時也要看得見截斷——否則警告只存在於「回覆剛送達那一刻」，
             # 關掉面板再打開就變回一則看起來正常的回覆（正文那行警告仍在，但
             # 樣式/旗標不在，前端無從區分）。舊訊息沒有這一欄，取 0。
             "truncated": bool(m["truncated"]) if "truncated" in m.keys() else False,
             # 260809：local:codex 非同步任務失敗的記錄——非 None 時前端要渲染
             # 成失敗泡泡而非正常回覆，見 app/roundtable.py._reconcile。
             "failure_kind": m["failure_kind"] if "failure_kind" in m.keys() else None}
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
    _cancel_orphan_agent_tasks(thread_id)
    return jsonify({"ok": True})


def _cancel_orphan_agent_tasks(thread_id) -> None:
    """260809：discussions.db 與 kosa.db（agent_tasks 所在）是兩個獨立 SQLite
    檔案，沒有外鍵可以連動 CASCADE。線程被刪除後，該線程底下沒定案的
    local:codex 任務若不處理，會有兩個後果：①已終結的任務永遠卡在
    delivered_at IS NULL，本身無害（管理頁只列最近 50 筆）；②還沒跑完的
    任務仍然算「在途」，`_codex_inflight_block()` 會對一個已經不存在的線程
    繼續回報 409——使用者永遠碰不到那個守衛想保護的線程，卻永遠被它擋著。"""
    kconn = db.get_db()
    try:
        with kconn:
            # 已終結但沒定案的：標定案，附註原因，讓管理頁看得出這不是遺漏。
            kconn.execute(
                """UPDATE agent_tasks
                     SET delivered_at=?,
                         failure_detail=COALESCE(failure_detail || ' ', '') || '[線程已刪除]'
                   WHERE origin='roundtable' AND thread_id=? AND delivered_at IS NULL
                     AND status NOT IN ('pending','running')""",
                (db.now(), thread_id))
            # 還沒跑完的：直接取消，解除在途守衛。
            kconn.execute(
                """UPDATE agent_tasks SET status='cancelled', completed_at=?, delivered_at=?
                   WHERE origin='roundtable' AND thread_id=? AND status IN ('pending','running')""",
                (db.now(), db.now(), thread_id))
    finally:
        kconn.close()


@bp.route("/ai-demo/api/discuss/marks")
@login_required
def api_discuss_marks():
    book = (request.args.get("book") or "").strip()
    if not book:
        return jsonify({"error": "缺少 book"}), 400
    conn = discussions.get_conn()
    marks = discussions.marks_for_book(conn, g.user["id"], book)
    ranges = discussions.scope_ranges_for_book(conn, g.user["id"], book)
    conn.close()
    return jsonify({"marks": marks, "scope_ranges": ranges})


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
