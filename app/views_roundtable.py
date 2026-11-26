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
import json
import sqlite3
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify, g

from .auth import login_required
from . import config, bridge_db, roles
from . import discussions
from . import engines as _engines
from . import llm_chat
from . import openai_compat
from . import agent_tasks as at
from . import roundtable as rt
from . import views_scope
from . import retired

bp = Blueprint("roundtable", __name__)

# 260809：codex 版 stdin prompt 的軟上限（資料庫層的硬上限是 bridge_db.py 的
# CHECK，600000 字元，260811 隨表遷移過去，值不變）。這裡回 413 人話錯誤，
# 不是讓使用者撞 IntegrityError。
# TODO(260811 T3.4): still codex-named — 這個常量今天對任何 local:<tool> 席位
# 都適用（限的是 stdin blob 大小，跟哪個工具無關），但沒有跟著改名，因為
# tests/test_roundtable_codex.py 直接 `from app.views_roundtable import
# _CODEX_PROMPT_SOFT_MAX`——改名要求同時改測試檔，屬於這一輪任務書沒有
# 授權的範圍（只點名了 engine_spec_ok／flatten_for_codex 兩處），留給 T3.6
# 一起處理。safe to leave：純命名問題，不影響任何行為。
_CODEX_PROMPT_SOFT_MAX = 500_000


def _engine_spec_ok(spec: str) -> bool:
    """全站席位引擎白名單——薄殼，兩個入口共用（api_create_roundtable 建圓桌、
    api_add_participant 追加席位）。260811 Task 2.3：判斷邏輯本身已抽到
    app/engines.py（app/views_modules.py 的模組參與者需要同一份驗證，見該檔案
    docstring），這裡只是保留呼叫端零改動的同名薄殼。

    ⚠ `g.get("user")` 只在 spec 是 'local:<tool>' 形狀時才求值——不是圖省事，是
    延續原本實作的短路特性：`g` 是 Flask 的請求期 proxy，在沒有 app/request
    context 的地方（例如 tests/test_engine_retired.py 直接 import 這個函式、
    在模組層級呼叫）連 `g.get(...)` 這個表達式本身都會拋
    RuntimeError('Working outside of application context')，不只是拋在
    「真的用到那個值」的時候。site:gemini／own:gemini／or:* 三種 spec 從不
    走到這個分支，維持這條線不去碰 g，那幾個呼叫點才能繼續在無 context 環境
    下正常運作（260811 T2.3 抽出共用函式時第一版誤把它改成無條件求值，
    被這個既有測試當場抓到）。260811 T3.4：判斷改成前綴而非字面值相等——
    engine_spec_ok() 本身已經一般化成 local:<tool> 正則，這裡的短路條件要
    跟著寬，否則 local:claude／local:agy 這類新形狀會落到 else 分支、被
    g=None 呼叫，白白拿到一個必然是 False 的結果（因為 is_creator(None)
    恆假），跟 engine_spec_ok() 內部真正的判斷邏輯不一致。"""
    if spec.startswith("local:"):
        return _engines.engine_spec_ok(spec, g.get("user"))
    return _engines.engine_spec_ok(spec, None)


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
    kconn = bridge_db.get_conn()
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


def _local_tools_online(kconn, owner_user_id) -> list:
    """260811 T3.7：這個 owner 名下，哪些 local:<tool> 目前至少有一個未撤銷、
    最近廣播過該工具、且心跳夠新鮮的 worker 在撐着。

    **按 owner_user_id 範圍**（不是全站）——這跟 `claim_next()` 的 owner
    過濾同一條理由：一個使用者能不能真的把 local:<tool> 任務派出去，只看
    他自己名下的 worker，看到「別人的 worker 廣播過這個工具」不代表自己的
    任務排得到它，回報出去只會誘導使用者點一個永遠不會被領走的按鈕。

    「在線」的判斷用 `at.ONLINE_WINDOW_SECONDS`（單一權威常量，見該常量
    docstring 對三處呼叫點的說明），不是這裡另定一個窗口。"""
    tools = set()
    now = datetime.now(timezone.utc)
    for w in at.list_workers(kconn, owner_user_id):
        if w["revoked_at"] or not w["last_seen_at"]:
            continue
        try:
            last_seen = datetime.fromisoformat(w["last_seen_at"])
        except ValueError:
            continue
        if (now - last_seen).total_seconds() > at.ONLINE_WINDOW_SECONDS:
            continue
        try:
            entries = json.loads(w["tools_json"] or "[]")
        except (TypeError, ValueError):
            entries = []
        if not isinstance(entries, list):
            continue
        for entry in entries:
            name = entry.get("tool") if isinstance(entry, dict) else None
            if name:
                tools.add(name)
    return sorted(tools)


@bp.route("/ai-demo/api/agent/capability")
@login_required
def api_agent_capability():
    """前端在開邀請框前打一次、快取結果——決定要不要畫「+ <工具> (local)」
    這幾顆按鈕。**這只管畫不畫按鈕**，真正的權限執行仍在 `_engine_spec_ok()`
    （進而是 `roles.agent_allowed()`）；這裡回的清單漏掉某個工具不代表繞不
    過去，只代表不主動誘導看不到全貌的人去點。

    260809：`static/reader/read.html` 是純靜態檔案，由 Flask 的靜態檔案
    處理器直接送出，全站沒有任何 `render_template` 碰過它——它沒有 Jinja
    上下文、拿不到 `g.user`，所以「伺服器端渲染旗標」這個機制在物理上不存在，
    只能靠前端另外打一個 JSON 端點問。

    260811 T3.7：回應形狀從單一全域布林 `local_codex` 改成陣列
    `local_tools`——多 worker、多工具的世界裡，「能不能用本機引擎」不再是
    一個布林，是「這個使用者名下，哪幾個工具**目前**有人撐着」。只回報
    「本人有權限 AND 目前在線至少一個 worker 支援」的交集：沒有權限的人
    看到的永遠是空清單（不主動誘導），有權限但目前沒有任何 worker 上線的
    人也看到空清單（不誘導點一個必然排隊排到天荒地老的按鈕，是排隊本身
    不是這個端點該擋的錯誤，但這個端點負責的是「畫不畫按鈕」，不是「擋不
    擋操作」，兩者標準不同是刻意的）。"""
    user = g.get("user")
    local_tools = []
    if config.AGENT_ENABLED and roles.agent_allowed(user):
        kconn = bridge_db.get_conn()
        try:
            local_tools = _local_tools_online(kconn, user["id"])
        finally:
            kconn.close()
    return jsonify({"local_tools": local_tools})


def _others_desc(participants, self_id):
    """給 build_roundtable_system_prompt 用的「其他席位」描述行——
    誠實原則：連 system prompt 內部都不裝作有專線（260805b §8.4，260805c 補
    第三種來源時同樣不能含糊帶過）。

    260810：site:gemini／own:gemini 兩條分支拿掉（整條退役）。既有圓桌裡若
    還殘留這兩種舊 engine_spec 的席位（歷史資料，未被 _engine_spec_ok 白名單
    重新核驗），落到 else 分支會被當成 or:* 處理、切掉前 3 字元顯示——這是
    已知的、對存量舊資料的顯示降級（多半只會讓 spec[3:] 顯示得不好看，不會
    炸），不影響新席位（新席位只能是 local:codex 或 or:*）。"""
    out = []
    for p in participants:
        if p["id"] == self_id or p["removed_at"]:
            continue
        spec = p["engine_spec"]
        # TODO(260811 T3.4): still codex-named — 同 app/roundtable.py
        # derive_display_name() 的同款 TODO：engine_spec_ok() 已經一般化，
        # 但 /call_local 今天仍只認字面值 'local:codex'（見下方 api_call_local
        # 的席位核對），其他 local:<tool> 連建席位之後都叫不動，這裡只描述
        # 「今天唯一存在的本機席位」，cosmetic-only，safe to leave 給 T3.6。
        if spec == "local:codex":
            out.append(f"{p['name']} (local codex CLI)")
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
    呼叫端算配額權重（verse 固定 None，呼叫端當作權重 1 處理）。

    260811 Phase 2 T2.3：模組（app/views_modules.py）發起的線程在 threads.
    module_instruction 存了一份**快照**指令——非 NULL 時前置在核心 system
    prompt 之前，是這個函式唯一新增的分支；座位機制本身（intro/rules/
    CITE_DISCIPLINE，見 app/roundtable.py）一個字不改，跟範圍軸正交接入
    （260806c CP4-4）同一個做法。"""
    if thread["scope"] == "verse":
        context_block = llm_chat.assemble_context(thread["book_id"], thread["sent_i"])
        prompt = rt.build_roundtable_system_prompt(participant_name, others, context_block, ui_lang)
        fidelity = None
    else:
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
        fidelity = built["fidelity"]

    module_instruction = thread["module_instruction"] if "module_instruction" in thread.keys() else None
    if module_instruction:
        prompt = f"{module_instruction}\n\n{prompt}"
    return prompt, fidelity, None


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/call", methods=["POST"])
@login_required
def api_call(thread_id):
    """260810 退役：站方（site:gemini）席位點名——站方金鑰已吊銷，整條路徑
    刪除，改用 BYOK（/prepare，走 OpenRouter）。見 app/retired.py。"""
    return retired.gone("Site-engine roundtable seat")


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
    try:
        spec = openai_compat.prepare_roundtable_request(transcript, system_prompt, model_id=model_id)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(spec)


@bp.route("/ai-demo/api/roundtable/<int:thread_id>/prepare_own", methods=["POST"])
@login_required
def api_prepare_own(thread_id):
    """260810 退役：自帶 Gemini 免費層金鑰的席位點名——own:gemini 整條刪除，
    改用 OpenRouter BYOK（/prepare）。見 app/retired.py。"""
    return retired.gone("Own-key Gemini roundtable seat")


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
    # 260811 補：圓桌 max_tokens 原本是 500（全站最緊），使用者自訂模組（例如
    # 「哲學含意分析」這類要求長篇分析的指令）常態撞到截斷——已放寬到 2000
    # （見 app/openai_compat.py::prepare_roundtable_request），這裡仍是全站
    # 少數幾個上限之一，還是最常撞到截斷的一條，只是門檻鬆了。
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


# ---- local:<tool> 席位（260809，非同步；260811 T3.6 起可以是 codex／
# claude／agy 任一個）----
#
# 跟上面四條路徑的根本差異：那些都在同一個 HTTP 請求裡完成「呼叫 AI→落庫」，
# 本機工具做不到——它排隊、跑在另一台機器上，快則幾秒慢則十幾分鐘。所以這裡
# 分成兩個端點：api_call_local 只負責建任務、立刻回 202；api_agent_sync
# 負責「和解」——把已經跑完卻還沒寫回討論串的任務找出來，寫進 discussions.db。

# 260811 T3.7：_FAILURE_TEXT 的每個模板都吃一個 `{tool}` 佔位符，不再寫死
# 「codex」——task_row['tool'] 這一欄從 T3.1 就存在（見 app/bridge_db.py
# schema），T3.6 之前恆為 'codex'，所以這次改動對既有訊息文字逐字不變
# （'codex'.format 出來就是原文那句話），純粹是把「今天只有一種工具」這個
# 假設從文字模板裡拿掉，讓 claude／agy 任務失敗時看到的也是講真話的訊息，
# 不是一句唸錯工具名字的說明。
_FAILURE_TEXT = {
    "error_timeout": "{tool} 執行逾時（超過 15 分鐘未完成，已強制終止）。",
    "lease_expired": "worker 未在租約內回報——Mac 可能睡眠、斷網，或已被系統終止。",
    "error_auth": "{tool} 認證已失效，{remedy}",
    "error_crash": "{tool} 執行失敗（非逾時、非認證問題）。",
    "error_oversize": "{tool} 的回覆超過大小上限，未回傳。",
    "error_blocked": "{tool} 的輸出命中敏感字串規則，已攔截未回傳（疑似間接 prompt injection）。",
    "cancelled": "任務已被取消。",
    # 260811 T3.3：agent_tasks.cancel_never_claimed_pending() 的機讀短碼——
    # 跟一般的「使用者按了取消」（status='cancelled'、failure_kind=NULL，
    # 落到上面那條泛用 'cancelled' 分支）區分開來，讓使用者知道這不是自己
    # 手動取消的，是系統判定「沒有 worker 會來領」才自動收掉的。
    "never_claimed": "排隊超過 24 小時，始終沒有本機 worker 上線領取，已自動取消。",
    # 260811：worker 端逐工具每日上限（見 bridge_worker/kosa_bridge_worker.py
    # TOOL_DAILY_CAPS）——跟 QUOTA_EXCEEDED（伺服端 per-owner 建立任務上限）
    # 是兩層不同的限制,這裡指的是 worker 自己那台機器今天已經跑過幾次這個
    # 工具,不是網站這邊的配額。
    "tool_quota_exceeded": "{tool} 今天在這台 worker 上已達每日執行上限，明天再試，或請站長調整上限。",
}

# 260811 T3.7：error_auth 的具體重新登入步驟——三個工具的實際流程不一樣
# （見 bridge_worker/kosa_bridge_worker.py 各自的 *_auth_probe()），不該
# 只套一句「重新登入」了事。
#
# ⚠ codex 這一句是唯一一個有把握逐字正確的——`codex login status` 與
# `codex login` 是這個專案其他地方（deploy/RUNBOOK.md「codex login 失效的
# 復原步驟」一節）已經實測寫下來的既有復原步驟，照抄。claude／agy 兩句刻意
# 沒有斷言一個沒被現場驗證過的精確子命令：claude_auth_probe() 只現場核對過
# `claude auth status` 這個查詢子命令存在（見該函式 docstring「260811 現場
# 核對 claude auth --help 確認存在」），沒有核對對應的登入子命令叫什麼；
# agy_auth_probe() 本身就沒有可靠的健康探測（只能看 ~/.gemini 目錄在不在，
# 見該函式 docstring），更談不上有一個查證過的登入子命令。與其寫一個聽起來
# 篤定、實際上沒有現場驗證過的指令（例如猜測性的「claude auth login」），
# 這裡誠實地只指向「用哪個探測失敗」與「去哪裡核對真正的指令」，避免使用者
# 照着一個可能是錯的指令在終端機裡撞牆——這個誠實的不確定性本身也記在
# T3.8 的任務報告裡，不是這裡漏做，是核實不到就不編。
_AUTH_REMEDY = {
    "codex": "需要在終端機重新執行 `codex login`（見 deploy/RUNBOOK.md「codex "
             "login 失效的復原步驟」一節）。",
    "claude": "需要在終端機重新登入 claude——健康探測是 `claude auth status`"
              "（未回報已登入），實際的登入子命令請執行 `claude auth --help` "
              "現場核對，不同版本可能不同。",
    "agy": "agy 沒有可靠的線上探測子命令，這裡只是偵測到 `~/.gemini` 認證"
           "目錄不存在或是空的——需要在終端機手動跑一次 agy 的登入流程重新"
           "確認 Google 帳號登入狀態；這台 worker 只用單一帳號，批量/高頻"
           "呼叫本身有觸發封號的風險，重新登入前建議先讀過 "
           "bridge_worker/README.md 的 agy 風險警告一節。",
}


def _failure_text(task_row) -> str:
    """把 agent_tasks 一行失敗記錄轉成人類可讀的說明,寫進 discussions.db
    當這則訊息的 content。優先用 failure_kind(較細),没有就退回 status。

    260811 T3.7：帶入 task_row['tool']（T3.1 就有的欄位，T3.6 之前恆為
    'codex'）替換模板裡的 `{tool}` 佔位符——多工具的世界裡，一則失敗訊息
    該講的是「這筆任務實際指定的那個工具」，不是寫死的字面值。"""
    tool = task_row["tool"] or "codex"
    key = task_row["failure_kind"] or task_row["status"]
    template = _FAILURE_TEXT.get(key)
    if template is None:
        base = f"{tool} 執行失敗（{key}）。"
    elif key == "error_auth":
        base = template.format(tool=tool, remedy=_AUTH_REMEDY.get(
            tool, f"需要在終端機重新登入 {tool}（沒有查到這個工具對應的既定復原步驟）。"))
    else:
        base = template.format(tool=tool)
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
    kconn = bridge_db.get_conn()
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
        # 260811 T3.6：從只認字面值 'local:codex' 放寬成 local:<tool> 一般化
        # 派工——engine_spec_ok() 在 T3.4 就已經接受任何 local:<tool>，但建任務
        # 這裡當時仍卡死字面值，等於「席位建得出來，永遠叫不動」，T3.6 的
        # 多工具 worker（codex/claude/agy 轉接器）跑完才把這個缺口補上，見
        # bridge_worker/kosa_bridge_worker.py 的 TOOL_ADAPTERS 與
        # views_agent_bridge.py poll() 對 claim_next() 的 tools 過濾。
        # 是否真的有 worker 在跑這個 tool，不在這裡判斷——沒有 worker 會領，
        # 任務就停在 pending，跟「worker 離線」是同一種可見的排隊狀態，不是
        # 這裡該擋的錯誤。
        spec = participant["engine_spec"] or ""
        if not (spec.startswith("local:") and _engines.engine_spec_ok(spec, g.get("user"))):
            return jsonify({"error": "此席位不是有效的本機引擎"}), 400
        tool = spec.split(":", 1)[1]

        # ③ 限流(與 /admin/agent 共用同一池)——260811 T3.3 起 per-owner。
        ok, reason = at.under_caps(kconn, g.user["id"])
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

        # ══ ⑥ 攤平成本機 CLI 工具的 stdin blob ══（260811 T3.4：flatten_for_codex
        # 已一般化重命名為 flatten_for_local，見 app/roundtable.py 模組頂部）
        prompt = rt.flatten_for_local(system_prompt, transcript)
        if len(prompt) > _CODEX_PROMPT_SOFT_MAX:
            return jsonify({
                "error": "PROMPT_TOO_LARGE",
                "message": f"這個討論範圍太大（約 {len(prompt)} 字元），超過本機 codex 的上限"
                           f"（{_CODEX_PROMPT_SOFT_MAX}）。試著縮小範圍或選具體章節直讀。",
                "estimated_chars": len(prompt), "limit": _CODEX_PROMPT_SOFT_MAX,
            }), 413

        # ══ ⑦ 建任務 ══
        # ⚠ 260809 事後補（260811 遷移後索引改在 app/bridge_db.py 的 SCHEMA 裡，
        # 名稱/語意不變）：上面①的在途守衛是「先查再寫」，兩個幾乎同時的請求
        # 可能都查到空、都走到這裡——idx_agent_tasks_one_inflight_
        # per_thread partial UNIQUE index 是真正擋住第二筆的關卡，這裡接住
        # 輸家的 IntegrityError，轉成跟①同一份 409，使用者看到的訊息一致，
        # 不會洩漏「你是撞到競態，不是撞到已存在的任務」這種內部細節。
        try:
            with kconn:
                public_id = at.create_roundtable_task(
                    kconn, created_by=g.user["username"], owner_user_id=g.user["id"],
                    thread_id=thread_id, participant_id=pid, prompt=prompt, tool=tool)
                row = at.get_task(kconn, public_id)
        except sqlite3.IntegrityError:
            return _codex_inflight_response()
        return jsonify({"ok": True, "public_id": public_id, "participant_id": pid,
                        "status": "pending",
                        "queue_ahead": at.queue_ahead(kconn, row["id"], g.user["id"])}), 202
    finally:
        conn.close()
        kconn.close()


def _reconcile(kconn, dconn, thread_id, user_id) -> int:
    """把已終結但未定案的任務寫回討論串。回定案筆數。

    260811 T3.5 重寫：舊版是「先 mark_delivered（bridge.db）、後 add_message
    （discussions.db）」——兩個獨立 SQLite 檔案，無法原子提交，若進程死在
    兩步之間，那則回覆永久遺失（見本函式 260809 版 docstring 的原始論證，
    當時是刻意選擇「寧可遺失也不重複」，因為重複訊息無法自動偵測）。

    現在反過來，靠 `messages.agent_public_id` 上的 partial UNIQUE index
    （見 app/discussions.py _migrate()）當冪等錨點，兩步都做但順序、失敗處理
    都變了：

    ① **先寫 discussions.db**，且把 agent_tasks.public_id 原樣帶進
       `agent_public_id`。如果這則訊息**已經**被寫過（可能是這個執行緒上一次
       跑到一半就死掉、也可能是另一個幾乎同時的請求剛寫完），唯一索引會讓這
       次 INSERT 拋 `sqlite3.IntegrityError`——接住它，當成「已經送達，不是
       錯誤」，不往下傳。
    ② **後 mark_delivered（bridge.db）**——不論①是真的寫了新訊息、還是撞到
       ①的 IntegrityError 恢復,這一步都要做,把任務標成已定案,讓它退出
       `undelivered_finished()` 的查詢範圍。`mark_delivered` 本身仍是冪等的
       (rowcount==0 代表別人已經標過,忽略即可,不需要靠它的回傳值來決定
       要不要繼續——判斷「這則訊息寫過沒有」的責任已經整個轉移給①的唯一
       索引,這裡不需要再靠一次「誰先標到」的競賽結果來決定流程)。

    這樣一來，崩潰只可能落在①之前（那筆任務下次 undelivered_finished() 還
    會撈到，重新來過一次，等同什麼都沒發生）或②之後（已經完全定案，也沒
    問題）——①和②之間如果死掉,①已經真的寫進 discussions.db 了,下次重跑
    只是撞一次 IntegrityError 然後把②補上,不會遺失也不會重複。"""
    n = 0
    for t in at.undelivered_finished(kconn, thread_id):
        # 歸屬二次核對——不依賴 discussions.db 那邊的查詢成功。260811 T3.1
        # 起 owner_user_id 已是 NOT NULL,`is not None` 這個分支恆真,但刻意
        # 保留這個防禦性寫法(不改成無條件比對)——belt-and-suspenders,萬一
        # 未來有路徑繞過 schema 約束寫出 NULL,這裡不會因為假設「不可能是
        # None」而悄悄放行。
        if t["owner_user_id"] is not None and t["owner_user_id"] != user_id:
            continue

        # 260811 T3.7：engine 標籤跟着任務實際的 tool 走，不再寫死
        # 'local:codex'——t['tool'] 從 T3.1 就是這張表的欄位（T3.6 之前恆為
        # 'codex'，所以既有 codex 任務的行為逐字不變，只有 T3.6 之後真的跑
        # 出來的 claude/agy 任務才會顯示不同的 engine 標籤）。這個標籤是
        # static/reader/read.html 判斷「這則訊息是哪個引擎回的」的依據
        # （`m.engine`），寫死成 codex 會讓 claude/agy 的回覆在畫面上被誤標
        # 成 codex，不只是說明文字不準——是連消息本身的出處都記錯了。
        engine_tag = f"local:{t['tool'] or 'codex'}"
        if t["status"] == "done":
            content, failure_kind, truncated = t["result"], None, False
            # truncated 對本機工具恆為 False,且這**不代表已查證完整**:
            # 這幾個本機 CLI 工具都不回報 finishReason;橋接層對超長結果是
            # 整筆 error_oversize 拒收(worker MAX_RESULT=256KB),不是截斷後
            # 交付——所以此欄對這一類引擎「不可考」,不是「查過了沒截斷」。
        else:
            content, failure_kind, truncated = (
                _failure_text(t), t["failure_kind"] or t["status"], False)

        try:
            discussions.add_message(
                dconn, thread_id, "assistant", content,
                engine=engine_tag, participant_id=t["participant_id"],
                truncated=truncated, failure_kind=failure_kind,
                agent_public_id=t["public_id"])
        except sqlite3.IntegrityError:
            # 這個 public_id 已經在 messages 裡——上一輪(可能是這個 thread
            # 自己之前跑到一半崩潰、也可能是另一個幾乎同時的請求)已經寫過了,
            # 這次重試在①這一步是安全的 no-op,不當錯誤處理。
            pass

        with kconn:
            at.mark_delivered(kconn, t["public_id"])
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
    kconn = bridge_db.get_conn()
    try:
        thread = discussions.get_thread(conn, g.user["id"], thread_id)
        if not thread:
            return jsonify({"error": "討論串不存在或不屬於你"}), 404

        # 回收過期 lease——這是 Fable 抓到的死角:reclaim_expired_leases 原本
        # 只在橋接的 /poll 端點被呼叫,只有 Mac worker 活著輪詢時才會回收。
        # Mac 睡死的話,沒有這一步,任務會永遠卡 running,討論泡泡永遠轉圈。
        # 260811 T3.3：同一批連帶跑 cancel_never_claimed_pending()——這是
        # reclaim_expired_leases 補不到的另一個死角（從未被領走過的 pending
        # 任務，見該函式 docstring）。⚠ 這裡順手補一個既有小坑：這兩個呼叫
        # 原本各自裸調用（不在任何 `with kconn:` 內），sqlite3 預設
        # isolation_level 下它們各自隱式開的交易要等**之後某次**
        # `with kconn:` 才會被連帶提交——今天全靠下面 _reconcile() 迴圈裡
        # 那個 `with kconn:`（mark_delivered）順手接住；一旦某次呼叫剛好
        # 沒有任何未定案任務（迴圈一次都不進），這兩個 UPDATE 就會在
        # `finally: kconn.close()` 時被沒提交、直接遺失。用一個顯式
        # `with kconn:` 包住這兩個呼叫，讓提交不依賴迴圈裡恰好有沒有東西可
        # 定案這個不相關的條件。
        with kconn:
            at.reclaim_expired_leases(kconn)
            at.cancel_never_claimed_pending(kconn)

        reconciled = _reconcile(kconn, conn, thread_id, g.user["id"])

        inflight_rows = at.inflight_for_thread(kconn, thread_id)
        inflight = [
            {"public_id": r["public_id"], "participant_id": r["participant_id"],
             "status": r["status"], "created_at": r["created_at"],
             "queue_ahead": at.queue_ahead(kconn, r["id"], g.user["id"]) if r["status"] == "pending" else 0}
            for r in inflight_rows
        ]

        worker = at.get_worker_status(kconn)
        worker_stale = True
        if worker and worker["last_seen_at"]:
            try:
                last_seen = datetime.fromisoformat(worker["last_seen_at"])
                # 260811 T3.7：改讀 at.ONLINE_WINDOW_SECONDS（單一權威常量），
                # 不再自己硬編碼 180——完成 agent_tasks.ONLINE_WINDOW_SECONDS
                # docstring 承諾要收斂的三處之一（另兩處：views_bridge_workers.py
                # 的單一 worker online 徽章、本檔案 _local_tools_online() 的
                # 逐工具在線判斷）。數值不變（180），純粹是拿掉第三份重複字面值。
                worker_stale = (datetime.now(timezone.utc) - last_seen).total_seconds() > at.ONLINE_WINDOW_SECONDS
            except ValueError:
                worker_stale = True

        return jsonify({"ok": True, "reconciled": reconciled, "inflight": inflight,
                        "worker_stale": worker_stale})
    finally:
        conn.close()
        kconn.close()
