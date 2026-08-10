# -*- coding: utf-8 -*-
"""多 AI 圓桌討論 API（260805b，260805c 補「自帶 Gemini 免費層金鑰」第三條路徑）。

發言權的架構保證就在這個檔案裡（260805b §4.2，不是靠 prompt 求情）：
1. 全站只有四個入口能產生模型調用——本檔案的 /call（站方）、/prepare→OpenRouter
   →/commit（OpenRouter BYOK）、/prepare_own→Gemini→/commit（自帶 Gemini 金鑰）、
   /call_local→codex（260809 新增，唯一非同步的一條，見檔案末段）。四者都要求
   恰好一個 participant_id，且都由一次人類 UI 事件（按發送）觸發。
2. AI 回覆落庫（discussions.add_message）之後沒有任何消費者——這裡沒有任何
   背景任務、事件、webhook 會讀 messages 表再觸發下一次調用。回覆是數據終點。
   （/call_local 例外一半：它的回覆由 /agent-sync 非同步寫回，但寫回本身
   仍是終點，不會觸發下一次調用——見 _reconcile。）
3. /say 端點零 AI 調用——主持人發言就是落庫，不然任何模型。
把這三點跟 260805b §5 的 prompt 層規則（vāda 五條）分清楚：prompt 只管
「怎麼說才好」，這個檔案管「誰、何時能說」，後者不靠模型自覺。

260809：codex 這條路徑額外的因果保證——四個入口任一個被呼叫前都要先過
`_codex_inflight_block()`（per-thread,不是 per-participant，理由見該函式
docstring），只有 /say 不擋。這是因為 codex 是非同步的：它排隊/執行的
那幾秒到十幾分鐘裡，如果任何其他席位被點名並立即產出回覆，codex 那份已經
凍結的 transcript 快照就在事實層面過期了。
"""
import sqlite3
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import config, db, roles
from . import discussions
from . import llm_chat
from . import openai_compat
from . import gemini_byok
from . import agent_tasks as at
from . import roundtable as rt
from . import views_scope

bp = Blueprint("roundtable", __name__)

# 260809：codex 版 stdin prompt 的軟上限（資料庫層的硬上限是 db.py 的
# CHECK，600000 字元）。這裡回 413 人話錯誤，不是讓使用者撞 IntegrityError。
_CODEX_PROMPT_SOFT_MAX = 500_000


def _engine_spec_ok(spec: str) -> bool:
    """全站唯一的席位引擎白名單，兩個入口共用（api_create_roundtable 建圓桌、
    api_add_participant 追加席位）。

    260809 新增 'local:codex'——本機 codex 席位，**只有 creator 能建**（燒的
    是站長個人的 ChatGPT Plus 訂閱額度，不是 is_admin() 三源合流裡任何一種
    admin 都能動用的東西）。⚠ 前端藏起選單按鈕不算權限控制——直接 POST 一份
    帶 local:codex 的 participants 陣列繞過 UI 是零門檻的事，閘門必須在這裡。"""
    if spec == "local:codex":
        return bool(config.AGENT_ENABLED and roles.is_creator(g.get("user")))
    return spec in ("site:gemini", "own:gemini") or spec.startswith("or:")


def _require_creator():
    """JSON API 版的 creator 閘門。回 None 表示通過，否則回 (response, status)。

    不用 roles.creator_required 裝飾器：那個對匿名訪客 redirect 到登入頁，
    在 fetch() 呼叫端會變成一份 HTML 登入頁被當成 JSON 解析——錯誤訊息毫無
    用處。這裡一律回 404 JSON，與 roles.admin_only 對受版權內容選 404（不
    暴露路徑存在性）同一條理由。"""
    if not config.AGENT_ENABLED:
        return jsonify({"error": "AGENT_DISABLED"}), 503
    if not roles.is_creator(g.get("user")):
        return jsonify({"error": "not_found"}), 404
    return None


def _codex_inflight_block(thread_id) -> bool:
    """該討論串是否有一筆 local:codex 任務在途（未定案、未終結）。

    **per-thread**，不是 per-participant——圓桌的發言權設計是「後一位點名時，
    前一位剛落下的回覆已經進了 transcript」這個因果順序（見
    static/reader/read.html 的 rtSend()，逐一 await 且有明確註解）。若在
    codex 任務排隊/執行的同時，另一個席位（不論是不是 codex）被點名，那個
    點名組出來的 prompt 是從「還沒有 codex 回覆」的 transcript 凍結出來的，
    而 codex 回覆一旦落地，這份凍結快照在事實層面就過期了。所以三個既有
    同步端點（/call /prepare /prepare_own）都要呼叫這個檢查；只有 /say
    （主持人單純打字，不觸發任何模型調用）不擋。"""
    kconn = db.get_db()
    try:
        return bool(at.inflight_for_thread(kconn, thread_id))
    finally:
        kconn.close()


def _codex_inflight_response():
    return jsonify({
        "error": "AGENT_INFLIGHT",
        "message": "這個討論串還有一筆本機 codex 任務在跑，等它結束再點名其他"
                   "席位——否則它看到的討論歷史會跟實際落庫的對不上。",
    }), 409


@bp.route("/ai-demo/api/agent/capability")
@login_required
def api_agent_capability():
    """前端在開邀請框前打一次、快取結果——決定要不要畫「+ Codex (local)」
    這顆按鈕。**這只管畫不畫按鈕**，真正的權限執行仍在 `_engine_spec_ok()`；
    這裡回 false 不代表繞不過去，只代表不主動誘導看不到全貌的人去點。

    260809：`static/reader/read.html` 是純靜態檔案，由 Flask 的靜態檔案
    處理器直接送出，全站沒有任何 `render_template` 碰過它——它沒有 Jinja
    上下文、拿不到 `g.user`，所以「伺服器端渲染旗標」這個機制在物理上不存在，
    只能靠前端另外打一個 JSON 端點問。"""
    return jsonify({
        "local_codex": bool(config.AGENT_ENABLED and roles.is_creator(g.get("user"))),
    })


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
        if not _engine_spec_ok(spec):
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
    if not _engine_spec_ok(spec):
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
        is_scope=True, has_gold=built["has_gold"], has_source=built["has_source"],
        has_digest=built["has_digest"])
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

    if _codex_inflight_block(thread_id):
        conn.close()
        return _codex_inflight_response()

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
        reply, truncated = llm_chat.generate_roundtable(system_prompt, gemini_contents)
    except RuntimeError as e:
        conn.close()
        if str(e) == "QUOTA_EXCEEDED":
            return jsonify({"error": "QUOTA_EXCEEDED", "message": "站方 AI 額度暫時耗盡，請稍後再試。"}), 429
        return jsonify({"error": f"AI 討論呼叫失敗：{e}"}), 502

    if message:
        discussions.add_message(conn, thread_id, "user", message)
    discussions.add_message(conn, thread_id, "assistant", reply,
                             engine="gemini_flash_lite", participant_id=participant["id"],
                             truncated=truncated)
    weight = 1 if thread["scope"] == "verse" else 2  # 260806a §4.1：範圍類型權重，非保真度
    discussions.bump_usage(conn, g.user["id"], by=weight)
    remaining = discussions.remaining_today(conn, g.user["id"])
    conn.close()
    return jsonify({"ok": True, "reply": reply, "truncated": truncated,
                    "remaining_today": remaining})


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
    if _codex_inflight_block(thread_id):
        conn.close()
        return _codex_inflight_response()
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
    if _codex_inflight_block(thread_id):
        conn.close()
        return _codex_inflight_response()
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
    # 260808：同 views_discuss.api_discuss_commit——前端旗標 OR 正文哨兵反查。
    # 圓桌 max_tokens=500 是全站最緊的上限，也就是這一條最常撞到截斷。
    truncated = bool(data.get("truncated")) or (llm_chat.TRUNCATION_SENTINEL in reply)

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
                             engine=engine or None, participant_id=pid,
                             truncated=truncated)
    discussions.bump_byok_usage(conn, g.user["id"], tokens_in=tokens_in, tokens_out=tokens_out)
    conn.close()
    return jsonify({"ok": True, "truncated": truncated})


# ---- local:codex 席位（260809，非同步）----
#
# 跟上面四條路徑的根本差異：那些都在同一個 HTTP 請求裡完成「呼叫 AI→落庫」，
# codex 做不到——它排隊、跑在另一台機器上，快則幾秒慢則十幾分鐘。所以這裡
# 分成兩個端點：api_call_local 只負責建任務、立刻回 202；api_agent_sync
# 負責「和解」——把已經跑完卻還沒寫回討論串的任務找出來，寫進 discussions.db。

_FAILURE_TEXT = {
    "error_timeout": "codex 執行逾時（超過 15 分鐘未完成，已強制終止）。",
    "lease_expired": "worker 未在租約內回報——Mac 可能睡眠、斷網，或已被系統終止。",
    "error_auth": "codex 認證已失效，需要在終端機重新執行 `codex login`。",
    "error_crash": "codex 執行失敗（非逾時、非認證問題）。",
    "error_oversize": "codex 的回覆超過大小上限，未回傳。",
    "error_blocked": "codex 的輸出命中敏感字串規則，已攔截未回傳（疑似間接 prompt injection）。",
    "cancelled": "任務已被取消。",
}


def _failure_text(task_row) -> str:
    """把 agent_tasks 一行失敗記錄轉成人類可讀的說明,寫進 discussions.db
    當這則訊息的 content。優先用 failure_kind(較細),没有就退回 status。"""
    key = task_row["failure_kind"] or task_row["status"]
    base = _FAILURE_TEXT.get(key, f"執行失敗（{key}）。")
    detail = task_row["failure_detail"]
    if detail:
        base += f"\n\n詳細訊息：{detail[:500]}"
    return base


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/call_local", methods=["POST"])
@login_required
def api_call_local(thread_id):
    """260809：本機 codex 席位點名。與其他四條路徑的根本差異是**非同步**——
    這裡只建任務並立刻回 202,回覆由 /agent-sync 在任務完成後寫回。

    時序刻意跟 api_call 相反(使用者訊息**先**落庫):
      · api_call 是「AI 成功之後才寫主持人訊息」,成立的前提是呼叫在同一個
        請求裡完成——失敗就整份回滾,使用者看到錯誤、訊息還在輸入框裡。
      · 非同步下這個前提消失:任務排隊/執行可能長達十幾分鐘,使用者可能
        中途關頁,若訊息沒先落庫,連「他問了什麼」都永久消失。
      · 代價要講清楚:**失敗的 codex 點名會在線程裡留下「有問無答」**。
        這不是 bug,是刻意選擇——缺一則回覆是可見的(失敗泡泡),缺一則
        提問不是。UI 必須把失敗渲染成明確的失敗泡泡,不能是靜默的空白。
    """
    guard = _require_creator()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    ui_lang = (data.get("ui") or "en").strip()
    message = (data.get("message") or "").strip()[:4000]

    conn = discussions.get_conn()
    kconn = db.get_db()
    try:
        thread = discussions.get_thread(conn, g.user["id"], thread_id)
        if not thread:
            return jsonify({"error": "討論串不存在或不屬於你"}), 404

        # ① 在途守衛(per-thread)——必須在寫任何東西之前
        if at.inflight_for_thread(kconn, thread_id):
            return _codex_inflight_response()

        # ② 席位核對
        try:
            pid = int(data.get("participant_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "缺少或無效的 participant_id"}), 400
        participant = discussions.get_participant(conn, thread_id, pid)
        if not participant or participant["removed_at"]:
            return jsonify({"error": "此席位不存在或已退席"}), 404
        if participant["engine_spec"] != "local:codex":
            return jsonify({"error": "此席位不是本機 codex 引擎"}), 400

        # ③ 限流(與 /admin/agent 共用同一池)
        ok, reason = at.under_caps(kconn)
        if not ok:
            return jsonify({"error": "AGENT_RATE_LIMIT", "message": reason}), 429

        # ══ ④ 使用者訊息先落庫 ══(與 api_call 的順序相反,理由見上面 docstring)
        if message:
            discussions.add_message(conn, thread_id, "user", message)

        # ══ ⑤ 從 DB 重讀歷史組 transcript ══
        # message='' → build_call_line 走「純邀請」分支。上一步已經把提問寫進
        # 歷史了,再帶一次 message 會讓同一句話在 transcript 裡出現兩遍。
        # _prep_call 本來就是現讀 list_messages,所以這裡零改動地拿到正解。
        prepped, err = _prep_call(conn, thread_id, {"participant_id": pid, "message": ""})
        if err:
            return err
        participant, others, transcript, _ = prepped

        system_prompt, _fidelity, prompt_err = _build_roundtable_system_prompt(
            conn, thread, participant["name"], others, ui_lang, site_tier=False)
        if prompt_err:
            return prompt_err

        # ══ ⑥ 攤平成 codex 的 stdin blob ══
        prompt = rt.flatten_for_codex(system_prompt, transcript)
        if len(prompt) > _CODEX_PROMPT_SOFT_MAX:
            return jsonify({
                "error": "PROMPT_TOO_LARGE",
                "message": f"這個討論範圍太大（約 {len(prompt)} 字元），超過本機 codex 的上限"
                           f"（{_CODEX_PROMPT_SOFT_MAX}）。試著縮小範圍或選具體章節直讀。",
                "estimated_chars": len(prompt), "limit": _CODEX_PROMPT_SOFT_MAX,
            }), 413

        # ══ ⑦ 建任務 ══
        # ⚠ 260809 事後補：上面①的在途守衛是「先查再寫」，兩個幾乎同時的請求
        # 可能都查到空、都走到這裡——db.py 的 idx_agent_tasks_one_inflight_
        # per_thread partial UNIQUE index 是真正擋住第二筆的關卡，這裡接住
        # 輸家的 IntegrityError，轉成跟①同一份 409，使用者看到的訊息一致，
        # 不會洩漏「你是撞到競態，不是撞到已存在的任務」這種內部細節。
        try:
            with kconn:
                public_id = at.create_roundtable_task(
                    kconn, created_by=g.user["username"], owner_user_id=g.user["id"],
                    thread_id=thread_id, participant_id=pid, prompt=prompt)
                row = at.get_task(kconn, public_id)
        except sqlite3.IntegrityError:
            return _codex_inflight_response()
        return jsonify({"ok": True, "public_id": public_id, "participant_id": pid,
                        "status": "pending",
                        "queue_ahead": at.queue_ahead(kconn, row["id"])}), 202
    finally:
        conn.close()
        kconn.close()


def _reconcile(kconn, dconn, thread_id, user_id) -> int:
    """把已終結但未定案的任務寫回討論串。回定案筆數。

    冪等靠 at.mark_delivered 的 rowcount==1,且**先 mark 後寫**(見該函式
    docstring)。兩個分頁同時 sync 時,輸的那一方 mark_delivered 回 False,
    直接跳過,不會寫出重複訊息。

    ⚠ 承重接縫:mark_delivered(kosa.db)與 add_message(discussions.db)跨了
    兩個獨立 SQLite 檔案,無法原子提交。若在 mark 成功、add_message 之前
    進程被殺,那則回覆會永久遺失且不會重試(任務已標定案)——這是刻意選擇:
    寧可遺失也不重複,因為重複訊息無法自動偵測,而缺失可以(agent_tasks.result
    原文還在,/admin/agent 頁面查得到)。"""
    n = 0
    for t in at.undelivered_finished(kconn, thread_id):
        # 歸屬二次核對——不依賴 discussions.db 那邊的查詢成功
        if t["owner_user_id"] is not None and t["owner_user_id"] != user_id:
            continue
        with kconn:
            if not at.mark_delivered(kconn, t["public_id"]):
                continue  # 別的請求已經定案,跳過
        if t["status"] == "done":
            discussions.add_message(
                dconn, thread_id, "assistant", t["result"],
                engine="local:codex", participant_id=t["participant_id"],
                # truncated 對 local:codex 恆為 False,且這**不代表已查證完整**:
                # codex 不回報 finishReason;橋接層對超長結果是整筆
                # error_oversize 拒收(worker MAX_RESULT=256KB),不是截斷後
                # 交付——所以此欄對本引擎「不可考」,不是「查過了沒截斷」。
                truncated=False)
        else:
            discussions.add_message(
                dconn, thread_id, "assistant", _failure_text(t),
                engine="local:codex", participant_id=t["participant_id"],
                failure_kind=t["failure_kind"] or t["status"])
        n += 1
    return n


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/agent-sync", methods=["POST"])
@login_required
def api_agent_sync(thread_id):
    """合併端點(不分開 poll / 定案),理由:①和解在「線程載入」與「輪詢」兩個
    時機都要跑,拆成兩個端點只會製造兩份同樣的邏輯;②_reconcile 構造上冪等,
    重複呼叫零副作用,不需要區分「查詢」與「動作」;③前端不必操心兩個呼叫的
    先後順序,少一類順序 bug。"""
    guard = _require_creator()
    if guard:
        return guard

    conn = discussions.get_conn()
    kconn = db.get_db()
    try:
        thread = discussions.get_thread(conn, g.user["id"], thread_id)
        if not thread:
            return jsonify({"error": "討論串不存在或不屬於你"}), 404

        # 回收過期 lease——這是 Fable 抓到的死角:reclaim_expired_leases 原本
        # 只在橋接的 /poll 端點被呼叫,只有 Mac worker 活著輪詢時才會回收。
        # Mac 睡死的話,沒有這一步,任務會永遠卡 running,討論泡泡永遠轉圈。
        at.reclaim_expired_leases(kconn)

        reconciled = _reconcile(kconn, conn, thread_id, g.user["id"])

        inflight_rows = at.inflight_for_thread(kconn, thread_id)
        inflight = [
            {"public_id": r["public_id"], "participant_id": r["participant_id"],
             "status": r["status"], "created_at": r["created_at"],
             "queue_ahead": at.queue_ahead(kconn, r["id"]) if r["status"] == "pending" else 0}
            for r in inflight_rows
        ]

        worker = at.get_worker_status(kconn)
        worker_stale = True
        if worker and worker["last_seen_at"]:
            try:
                last_seen = datetime.fromisoformat(worker["last_seen_at"])
                worker_stale = (datetime.now(timezone.utc) - last_seen).total_seconds() > 180
            except ValueError:
                worker_stale = True

        return jsonify({"ok": True, "reconciled": reconciled, "inflight": inflight,
                        "worker_stale": worker_stale})
    finally:
        conn.close()
        kconn.close()
