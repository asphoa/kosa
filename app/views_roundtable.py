# -*- coding: utf-8 -*-
"""多 AI 圓桌討論 API（260805b，260805c 補「自帶 Gemini 免費層金鑰」第三條路徑）。

發言權的架構保證就在這個檔案裡（260805b §4.2，不是靠 prompt 求情）：
1. 全站只有三個入口能產生模型調用——本檔案的 /call（站方）、/prepare→OpenRouter
   →/commit（OpenRouter BYOK）、/prepare_own→Gemini→/commit（自帶 Gemini 金鑰）。
   三者都要求恰好一個 participant_id，且都由一次人類 UI 事件（按發送）觸發。
2. AI 回覆落庫（discussions.add_message）之後沒有任何消費者——這裡沒有任何
   背景任務、事件、webhook 會讀 messages 表再觸發下一次調用。回覆是數據終點。
3. /say 端點零 AI 調用——主持人發言就是落庫，不然任何模型。
把這三點跟 260805b §5 的 prompt 層規則（vāda 五條）分清楚：prompt 只管
「怎麼說才好」，這個檔案管「誰、何時能說」，後者不靠模型自覺。
"""
from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import db
from . import discussions
from . import llm_chat
from . import openai_compat
from . import gemini_byok
from . import roundtable as rt
from . import views_scope

bp = Blueprint("roundtable", __name__)

_ENGINE_SPEC_OK = lambda s: s in ("site:gemini", "own:gemini") or s.startswith("or:")


def _others_desc(participants, self_id):
    """給 build_roundtable_system_prompt 用的「其他席位」描述行——
    誠實原則：連 system prompt 內部都不裝作有專線（260805b §8.4，260805c 補
    第三種來源時同樣不能含糊帶過）。"""
    out = []
    for p in participants:
        if p["id"] == self_id or p["removed_at"]:
            continue
        spec = p["engine_spec"]
        if spec == "site:gemini":
            out.append(f"{p['name']} (site engine)")
        elif spec == "own:gemini":
            out.append(f"{p['name']} (their own Gemini API key)")
        else:
            out.append(f"{p['name']} ({spec[3:]} via OpenRouter)")
    return out


@bp.route("/ai-demo/api/roundtable", methods=["POST"])
@login_required
def api_create_roundtable():
    """260806c CP4-4：verse 圓桌（book+i）與範圍圓桌（scope+items）走同一個
    端點——scope 存在就是範圍圓桌，不存在就是既有 verse 行為，逐字節不變。
    「跨書合起來給 AI 研究，我點名誰說」正是 scope=set 的圓桌線程本身。"""
    data = request.get_json(silent=True) or {}
    participants_in = data.get("participants") or []
    if not participants_in:
        return jsonify({"error": "至少要邀請一位參與者"}), 400
    if len(participants_in) > discussions.MAX_RT_PARTICIPANTS:
        return jsonify({"error": f"最多 {discussions.MAX_RT_PARTICIPANTS} 席"}), 400
    cleaned = []
    for p in participants_in:
        spec = (p.get("engine_spec") or "").strip()
        if not _ENGINE_SPEC_OK(spec):
            return jsonify({"error": f"無效的 engine_spec：{spec}"}), 400
        name = (p.get("name") or rt.derive_display_name(spec)).strip()[:40]
        cleaned.append({"name": name, "engine_spec": spec})

    scope = data.get("scope")
    if scope in ("chapter", "book", "set"):
        items_in = data.get("items") or []
        if not items_in:
            return jsonify({"error": "範圍至少要一個 item"}), 400
        try:
            items = [views_scope._item_from_payload(it) for it in items_in]
        except (KeyError, ValueError, TypeError):
            return jsonify({"error": "item 格式不正確"}), 400
        scope_label = (data.get("scope_label") or items[0]["label"])[:200]
        title = (data.get("title") or "").strip() or f"Roundtable · {scope_label}"
        book_id = items[0].get("book_id") or ""
        conn = discussions.get_conn()
        thread_id = discussions.create_roundtable(
            conn, g.user["id"], book_id, -1, title, cleaned,
            scope=scope, scope_label=scope_label, items=items)
        conn.close()
        return jsonify({"ok": True, "thread_id": thread_id})

    book = (data.get("book") or "").strip()[:200]
    try:
        sent_i = int(data.get("i"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的句號 i"}), 400
    title = (data.get("title") or "").strip() or f"Roundtable · {book} {sent_i + 1}"

    conn = discussions.get_conn()
    thread_id = discussions.create_roundtable(conn, g.user["id"], book, sent_i, title, cleaned)
    conn.close()
    return jsonify({"ok": True, "thread_id": thread_id})


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/participants", methods=["POST"])
@login_required
def api_add_participant(thread_id):
    data = request.get_json(silent=True) or {}
    spec = (data.get("engine_spec") or "").strip()
    if not _ENGINE_SPEC_OK(spec):
        return jsonify({"error": f"無效的 engine_spec：{spec}"}), 400
    name = (data.get("name") or rt.derive_display_name(spec)).strip()[:40]

    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    try:
        pid = discussions.add_participant(conn, thread_id, name, spec)
    except ValueError as e:
        conn.close()
        return jsonify({"error": str(e)}), 400
    conn.close()
    return jsonify({"ok": True, "id": pid})


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/participants/<int:pid>", methods=["DELETE"])
@login_required
def api_remove_participant(thread_id, pid):
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    discussions.remove_participant(conn, thread_id, pid)
    conn.close()
    return jsonify({"ok": True})


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/say", methods=["POST"])
@login_required
def api_say(thread_id):
    """主持人發言，零 AI 調用——260805b §4.1「無受話人」分支。"""
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:4000]
    if not message:
        return jsonify({"error": "缺少 message"}), 400
    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    discussions.add_message(conn, thread_id, "user", message)
    conn.close()
    return jsonify({"ok": True})


def _prep_call(conn, thread_id, data):
    """/call 與 /prepare 共用的準備邏輯：核參與者歸屬、組 transcript。
    回傳 (participant, others, transcript, message) 或先行 return 的錯誤 tuple。"""
    try:
        pid = int(data.get("participant_id"))
    except (TypeError, ValueError):
        return None, (jsonify({"error": "缺少或無效的 participant_id"}), 400)
    participant = discussions.get_participant(conn, thread_id, pid)
    if not participant or participant["removed_at"]:
        return None, (jsonify({"error": "此席位不存在或已退席"}), 404)
    message = (data.get("message") or "").strip()[:4000]
    participants = discussions.list_participants(conn, thread_id)
    history = discussions.list_messages(conn, thread_id)
    call_line = rt.build_call_line(participant["name"], message)
    transcript = rt.serialize_transcript(history, participants, pid, call_line)
    others = _others_desc(participants, pid)
    return (participant, others, transcript, message), None


def _build_roundtable_system_prompt(conn, thread, participant_name, others, ui_lang, site_tier):
    """260806c CP4-4：三個入口（/call、/prepare、/prepare_own）共用——verse 線程
    走舊的 assemble_context+build_roundtable_system_prompt(is_scope=False)，
    範圍線程走 build_context_for_thread+is_scope=True。回傳
    (system_prompt, fidelity_or_None, None) 或
    (None, None, (json_response, status)) 表示要直接回應拒絕。fidelity 供
    呼叫端算配額權重（verse 固定 None，呼叫端當作權重 1 處理）。"""
    if thread["scope"] == "verse":
        context_block = llm_chat.assemble_context(thread["book_id"], thread["sent_i"])
        prompt = rt.build_roundtable_system_prompt(participant_name, others, context_block, ui_lang)
        return prompt, None, None

    built = views_scope.build_context_for_thread(conn, thread, site_tier=site_tier)
    if not built["ok"]:
        r = built["rejection"]
        return None, None, (jsonify({
            "error": "SCOPE_TOO_LARGE",
            "message": f"此範圍約 {r['estimated_tokens']} token，超出直讀上限（{r['budget']} token）。",
            "estimated_tokens": r["estimated_tokens"], "budget": r["budget"],
        }), 413)
    prompt = rt.build_roundtable_system_prompt(
        participant_name, others, built["context"], ui_lang,
        is_scope=True, has_gold=built["has_gold"], has_source=built["has_source"])
    return prompt, built["fidelity"], None


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/call", methods=["POST"])
@login_required
def api_call(thread_id):
    """站方（site:gemini）席位點名——一步完成：組裝→Gemini→落庫。"""
    data = request.get_json(silent=True) or {}
    ui_lang = (data.get("ui") or "en").strip()

    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404

    remaining = discussions.remaining_today(conn, g.user["id"])
    if remaining <= 0:
        conn.close()
        return jsonify({"error": "QUOTA_EXCEEDED", "message": "今日 AI 討論額度已用盡，明日重置。"}), 429

    prepped, err = _prep_call(conn, thread_id, data)
    if err:
        conn.close()
        return err
    participant, others, transcript, message = prepped
    if participant["engine_spec"] != "site:gemini":
        conn.close()
        return jsonify({"error": "此席位不是站方引擎，請走 /prepare 或 /prepare_own 路徑"}), 400

    system_prompt, _fidelity, prompt_err = _build_roundtable_system_prompt(
        conn, thread, participant["name"], others, ui_lang, site_tier=True)
    if prompt_err:
        conn.close()
        return prompt_err
    gemini_contents = rt.openai_to_gemini_contents(transcript)
    try:
        reply = llm_chat.generate_roundtable(system_prompt, gemini_contents)
    except RuntimeError as e:
        conn.close()
        if str(e) == "QUOTA_EXCEEDED":
            return jsonify({"error": "QUOTA_EXCEEDED", "message": "站方 AI 額度暫時耗盡，請稍後再試。"}), 429
        return jsonify({"error": f"AI 討論呼叫失敗：{e}"}), 502

    if message:
        discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply,
                             engine="gemini_flash_lite", participant_id=participant["id"])
    weight = 1 if thread["scope"] == "verse" else 2  # 260806a §4.1：範圍類型權重，非保真度
    discussions.bump_usage(conn, g.user["id"], by=weight)
    remaining = discussions.remaining_today(conn, g.user["id"])
    conn.close()
    return jsonify({"ok": True, "reply": reply, "remaining_today": remaining})


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/prepare", methods=["POST"])
@login_required
def api_prepare(thread_id):
    """BYOK 席位點名第一步——組裝請求規格，不碰金鑰不落庫（260805a 定式）。

    model_id **不**從請求體讀——一個席位邀請時就綁死了一個模型（誠實原則，
    260805b §8.4：席位=身份=模型，不是每次點名都能換臉）。唯一的來源是
    participant['engine_spec'] 本身，跟 prepare_action_request 的
    engine_spec 優先序同一道理，但這裡連「呼叫端可覆蓋」的口子都不留，
    因為圓桌的席位身份比單次動作的引擎選擇更貼近「這一位是誰」。"""
    data = request.get_json(silent=True) or {}

    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    if not discussions.byok_under_abuse_cap(conn, g.user["id"]):
        conn.close()
        return jsonify({"error": "QUOTA_EXCEEDED", "message": "今日這個功能用量已達防濫用上限，明日重置。"}), 429

    prepped, err = _prep_call(conn, thread_id, data)
    if err:
        conn.close()
        return err
    participant, others, transcript, _message = prepped
    if not participant["engine_spec"].startswith("or:"):
        conn.close()
        return jsonify({"error": "此席位不是 OpenRouter 引擎，請走 /call 或 /prepare_own 路徑"}), 400

    ui_lang = (data.get("ui") or "en").strip()
    system_prompt, _fidelity, prompt_err = _build_roundtable_system_prompt(
        conn, thread, participant["name"], others, ui_lang, site_tier=False)
    conn.close()
    if prompt_err:
        return prompt_err
    model_id = participant["engine_spec"][3:]  # 'or:<model>' → '<model>'
    spec = openai_compat.prepare_roundtable_request(transcript, system_prompt, model_id=model_id)
    return jsonify(spec)


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/prepare_own", methods=["POST"])
@login_required
def api_prepare_own(thread_id):
    """260805c：自帶 Gemini 免費層金鑰的席位點名——跟上面 /prepare（OpenRouter）
    同一套核對邏輯，只是回傳 Gemini 形狀請求規格，且模型固定（不像 OpenRouter
    有目錄可挑，這裡只有站方同一顆 gemini_client.MODEL，見 gemini_byok.py）。"""
    data = request.get_json(silent=True) or {}

    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    if not discussions.byok_under_abuse_cap(conn, g.user["id"]):
        conn.close()
        return jsonify({"error": "QUOTA_EXCEEDED", "message": "今日這個功能用量已達防濫用上限，明日重置。"}), 429

    prepped, err = _prep_call(conn, thread_id, data)
    if err:
        conn.close()
        return err
    participant, others, transcript, _message = prepped
    if participant["engine_spec"] != "own:gemini":
        conn.close()
        return jsonify({"error": "此席位不是自帶 Gemini 金鑰引擎，請走 /call 或 /prepare 路徑"}), 400

    ui_lang = (data.get("ui") or "en").strip()
    system_prompt, _fidelity, prompt_err = _build_roundtable_system_prompt(
        conn, thread, participant["name"], others, ui_lang, site_tier=False)
    conn.close()
    if prompt_err:
        return prompt_err
    spec = gemini_byok.prepare_own_roundtable_request(transcript, system_prompt)
    return jsonify(spec)


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/commit", methods=["POST"])
@login_required
def api_commit(thread_id):
    """BYOK 席位點名第二步——OpenRouter 呼叫在瀏覽器完成後，落庫。"""
    data = request.get_json(silent=True) or {}
    try:
        pid = int(data.get("participant_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "缺少或無效的 participant_id"}), 400
    message = (data.get("message") or "").strip()[:4000]
    reply = (data.get("reply") or "").strip()[:16000]
    engine = (data.get("engine") or "").strip()[:100]
    if not reply:
        return jsonify({"error": "缺少 reply"}), 400
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
    tokens_out = int(usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0

    conn = discussions.get_conn()
    thread = discussions.get_thread(conn, g.user["id"], thread_id)
    if not thread:
        conn.close()
        return jsonify({"error": "討論串不存在或不屬於你"}), 404
    participant = discussions.get_participant(conn, thread_id, pid)
    if not participant:
        conn.close()
        return jsonify({"error": "此席位不存在"}), 404

    if message:
        discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply,
                             engine=engine or None, participant_id=pid)
    discussions.bump_byok_usage(conn, g.user["id"], tokens_in=tokens_in, tokens_out=tokens_out)
    conn.close()
    return jsonify({"ok": True})
