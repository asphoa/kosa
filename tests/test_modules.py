# -*- coding: utf-8 -*-
"""通用「模組」端點（260811 Phase 2 T2.3/T2.1）── app/views_modules.py +
db.py 的 ai_modules/ai_module_participants CRUD + user_ai_actions 遷移 +
/start 對既有圓桌引擎的複用，一次性覆蓋。

覆蓋範圍（見任務書 §2.6）：
  ① CRUD 正常運作；另一個使用者碰第一個使用者的模組 → 404（不是 403）。
  ② 參與者數量上限（discussions.MAX_RT_PARTICIPANTS）與下限（至少 1 位）。
  ③ engine_spec 白名單——無效值拒絕，合法 or:* 接受。
  ④ 從範本建立時 template_key 正確落庫。
  ⑤ user_ai_actions → ai_modules 遷移：灌真實形狀的資料、呼叫遷移函式兩次，
     斷言只產生一份模組（不是兩份），且映射欄位正確。
  ⑥ /start 建出的線程 module_id/module_instruction 正確，且第一則訊息帶著
     觸發內容。
  ⑦ 快照不變式：/start 之後編輯模組指令，不能回頭改動已經開始的線程。
  ⑧ 圓桌 system prompt 組裝（/prepare）在模組發起的線程上，把
     module_instruction 前置進去。

資料庫用臨時目錄，不碰本機真的 data/。"""
import os, pathlib, re, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_modules_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
# local:codex 只在 config.AGENT_ENABLED（＝有設橋接 token）時對 creator 開放
# ——同 tests/test_agent_bridge.py 的既定作法，不設這個測試③會誤判成 bug。
os.environ["KOSA_BRIDGE_TOKEN"] = "test-bridge-token-abc"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, discussions  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
    db.create_user(conn, "student1", auth.hash_password("pw12345678"), email="s1@example.com")
    db.create_user(conn, "student2", auth.hash_password("pw12345678"), email="s2@example.com")
uid_s1 = db.get_user_by_name(conn, "student1")["id"]
conn.close()


def login(username):
    c = app.test_client()
    lg = c.get("/login")
    m = re.search(rb'name="_csrf" value="([^"]+)"', lg.data)
    tok = m.group(1).decode()
    r = c.post("/login", data={"username": username, "password": "pw12345678", "_csrf": tok},
               follow_redirects=False)
    if r.status_code != 302:
        raise RuntimeError(f"login({username}) 失敗: {r.status_code}")
    return c


def csrf_of(c):
    c.get("/")
    return c.get_cookie("csrf_token").value


creator_c = login("asphodelus")   # creator——可以用 local:codex
s1_c = login("student1")
s2_c = login("student2")


def post(c, url, body, tok):
    return c.post(url, json=body, headers={"X-CSRF-Token": tok})


def put(c, url, body, tok):
    return c.put(url, json=body, headers={"X-CSRF-Token": tok})


def delete(c, url, tok):
    return c.delete(url, headers={"X-CSRF-Token": tok})


print("── ① CRUD 正常運作 ────────────────────────")
tok1 = csrf_of(s1_c)
r = post(s1_c, "/api/modules", {
    "name": "討論模組", "instruction": "Discuss the passage with the reader.",
    "trigger_kind": "verse", "attach_context": True, "attach_cite": True,
    "participants": [{"name": "Claude", "engine_spec": "or:anthropic/claude-sonnet-5"}],
}, tok1)
check("建立模組 → 200", r.status_code == 200, (r.status_code, r.get_json()))
module_id = (r.get_json() or {}).get("id")
check("回傳的 id 是整數", isinstance(module_id, int), module_id)

r = s1_c.get("/api/modules", headers={"Accept": "application/json"})
check("列表 → 200", r.status_code == 200, r.status_code)
mods = (r.get_json() or {}).get("modules") or []
check("列表裡有剛建的模組", any(m["id"] == module_id for m in mods), [m["id"] for m in mods])
m0 = next(m for m in mods if m["id"] == module_id)
check("name 正確", m0["name"] == "討論模組", m0["name"])
check("participants 帶回一位", len(m0["participants"]) == 1, m0["participants"])
check("participant engine_spec 正確", m0["participants"][0]["engine_spec"] == "or:anthropic/claude-sonnet-5",
      m0["participants"][0])

tok1 = csrf_of(s1_c)
r = put(s1_c, f"/api/modules/{module_id}", {"name": "改名後", "pinned": True}, tok1)
check("編輯模組（改名+釘選）→ 200", r.status_code == 200, r.status_code)
r = s1_c.get("/api/modules", headers={"Accept": "application/json"})
m0 = next(m for m in (r.get_json() or {}).get("modules") if m["id"] == module_id)
check("改名生效", m0["name"] == "改名後", m0["name"])
check("釘選生效", m0["pinned"] is True, m0["pinned"])

print("── ① 另一個使用者碰第一個使用者的模組 → 404 ────")
tok2 = csrf_of(s2_c)
r = put(s2_c, f"/api/modules/{module_id}", {"name": "偷改"}, tok2)
check("別人 PUT 我的模組 → 404（不是 403）", r.status_code == 404, r.status_code)
r = delete(s2_c, f"/api/modules/{module_id}", tok2)
check("別人 DELETE 我的模組 → 200（db 層 WHERE user_id 過濾，rowcount=0，端點本身不特意回錯）",
      r.status_code == 200, r.status_code)
r = s1_c.get("/api/modules", headers={"Accept": "application/json"})
check("模組其實還在（上面那次別人的刪除是 no-op）",
      any(m["id"] == module_id for m in (r.get_json() or {}).get("modules") or []), r.get_json())

print("── ② 參與者數量上限/下限 ────────────────────")
tok1 = csrf_of(s1_c)
r = post(s1_c, "/api/modules", {
    "name": "零參與者", "instruction": "x", "participants": [],
}, tok1)
check("0 位參與者 → 400", r.status_code == 400, r.status_code)

too_many = [{"name": f"P{i}", "engine_spec": "or:model-x"} for i in range(discussions.MAX_RT_PARTICIPANTS + 1)]
r = post(s1_c, "/api/modules", {"name": "太多人", "instruction": "x", "participants": too_many}, tok1)
check(f"超過上限（{discussions.MAX_RT_PARTICIPANTS}）→ 400", r.status_code == 400, r.status_code)

exactly_max = [{"name": f"P{i}", "engine_spec": "or:model-x"} for i in range(discussions.MAX_RT_PARTICIPANTS)]
r = post(s1_c, "/api/modules", {"name": "剛好上限", "instruction": "x", "participants": exactly_max}, tok1)
check(f"剛好等於上限（{discussions.MAX_RT_PARTICIPANTS}）→ 200", r.status_code == 200, r.status_code)

print("── ③ engine_spec 白名單 ─────────────────────")
r = post(s1_c, "/api/modules", {
    "name": "壞引擎", "instruction": "x",
    "participants": [{"name": "X", "engine_spec": "site:gemini"}],
}, tok1)
check("engine_spec='site:gemini'（已退役）→ 400", r.status_code == 400, r.status_code)

r = post(s1_c, "/api/modules", {
    "name": "壞引擎2", "instruction": "x",
    "participants": [{"name": "X", "engine_spec": "local:codex"}],
}, tok1)
check("非 creator 用 local:codex → 400", r.status_code == 400, r.status_code)

r = post(s1_c, "/api/modules", {
    "name": "空引擎", "instruction": "x",
    "participants": [{"name": "X", "engine_spec": None}],
}, tok1)
check("engine_spec=None（跟隨主力模型）在建立階段合法 → 200", r.status_code == 200, r.status_code)
null_engine_module_id = (r.get_json() or {}).get("id")

tokc = csrf_of(creator_c)
r = post(creator_c, "/api/modules", {
    "name": "Codex模組", "instruction": "x",
    "participants": [{"name": "Codex", "engine_spec": "local:codex"}],
}, tokc)
check("creator 用 local:codex → 200", r.status_code == 200, r.status_code)

print("── ④ 從範本建立：template_key 正確落庫 ───────")
r = post(s1_c, "/api/modules", {
    "name": "翻譯（範本）", "instruction": "Translate the passage.", "template_key": "translate",
    "participants": [{"name": "X", "engine_spec": "or:model-x"}],
}, tok1)
check("帶 template_key 建立 → 200", r.status_code == 200, r.status_code)
tmpl_module_id = (r.get_json() or {}).get("id")
r = s1_c.get("/api/modules", headers={"Accept": "application/json"})
mt = next(m for m in (r.get_json() or {}).get("modules") if m["id"] == tmpl_module_id)
check("template_key 原樣落庫", mt["template_key"] == "translate", mt["template_key"])

r = s1_c.get("/api/module-templates", headers={"Accept": "application/json"})
check("/api/module-templates → 200", r.status_code == 200, r.status_code)
tpls = (r.get_json() or {}).get("templates") or []
check("至少 4 個範本", len(tpls) >= 4, len(tpls))
check("每個範本都有三語 name", all(set(t["name"].keys()) >= {"zh", "en", "th"} for t in tpls),
      [t["key"] for t in tpls])

print("── ⑤ user_ai_actions → ai_modules 遷移（灌真實資料，跑兩次）─")
kconn = db.get_db()
with kconn:
    action_id_1 = db.create_ai_action(
        kconn, 1, "舊動作A", "Analyze the grammar.", engine_spec="or:deepseek/deepseek-v4-pro",
        params_json=None, scope="verse", attach_context=True, attach_cite=True)
    action_id_2 = db.create_ai_action(
        kconn, 1, "舊動作B", "Explain the context.", engine_spec=None,
        params_json='{"temperature":0.5}', scope="general", attach_context=False, attach_cite=False)
kconn.close()

kconn = db.get_db()
before_count = kconn.execute("SELECT COUNT(*) c FROM ai_modules").fetchone()["c"]
n1 = db.migrate_actions_to_modules(kconn)
kconn.commit()
kconn.close()
check("第一次遷移：至少新增 2 筆", n1 >= 2, n1)

kconn = db.get_db()
after_count_1 = kconn.execute("SELECT COUNT(*) c FROM ai_modules").fetchone()["c"]
n2 = db.migrate_actions_to_modules(kconn)  # 第二次——冪等
kconn.commit()
after_count_2 = kconn.execute("SELECT COUNT(*) c FROM ai_modules").fetchone()["c"]
kconn.close()
check("第一次遷移確實新增了模組", after_count_1 - before_count == n1, (before_count, after_count_1, n1))
check("第二次遷移新增 0 筆（冪等）", n2 == 0, n2)
check("第二次遷移之後模組總數沒變（不是重複產生）", after_count_2 == after_count_1,
      (after_count_1, after_count_2))

kconn = db.get_db()
row1 = kconn.execute("SELECT migrated_module_id FROM user_ai_actions WHERE id=?", (action_id_1,)).fetchone()
row2 = kconn.execute("SELECT migrated_module_id FROM user_ai_actions WHERE id=?", (action_id_2,)).fetchone()
check("動作A回填了 migrated_module_id", row1["migrated_module_id"] is not None, dict(row1))
check("動作B回填了 migrated_module_id", row2["migrated_module_id"] is not None, dict(row2))

mod1 = kconn.execute("SELECT * FROM ai_modules WHERE id=?", (row1["migrated_module_id"],)).fetchone()
mod2 = kconn.execute("SELECT * FROM ai_modules WHERE id=?", (row2["migrated_module_id"],)).fetchone()
check("動作A映射：name", mod1["name"] == "舊動作A", mod1["name"])
check("動作A映射：instruction=prompt_text", mod1["instruction"] == "Analyze the grammar.", mod1["instruction"])
check("動作A映射：trigger_kind=scope('verse')", mod1["trigger_kind"] == "verse", mod1["trigger_kind"])
check("動作B映射：trigger_kind=scope('general')", mod2["trigger_kind"] == "general", mod2["trigger_kind"])
check("動作B映射：attach_context=0", mod2["attach_context"] == 0, mod2["attach_context"])
p1 = kconn.execute("SELECT * FROM ai_module_participants WHERE module_id=?", (mod1["id"],)).fetchall()
p2 = kconn.execute("SELECT * FROM ai_module_participants WHERE module_id=?", (mod2["id"],)).fetchall()
check("動作A→恰好一位參與者", len(p1) == 1, len(p1))
check("動作A映射：participant.name=action.name", p1[0]["name"] == "舊動作A", p1[0]["name"])
check("動作A映射：participant.engine_spec=action.engine_spec",
      p1[0]["engine_spec"] == "or:deepseek/deepseek-v4-pro", p1[0]["engine_spec"])
check("動作B→恰好一位參與者，engine_spec 為 None（跟隨主力模型）",
      len(p2) == 1 and p2[0]["engine_spec"] is None, [dict(x) for x in p2])
kconn.close()

print("── ⑥ /start：建出的線程 module_id/module_instruction 正確 + 第一則訊息帶觸發內容 ─")
r = post(s1_c, "/api/modules/%d/start" % module_id, {"book": "Nala", "i": 0}, tok1)
check("/start（verse 模式）→ 200", r.status_code == 200, (r.status_code, r.get_json()))
start_data = r.get_json() or {}
thread_id = start_data.get("thread_id")
check("回傳 thread_id", isinstance(thread_id, int), thread_id)
check("回傳 participants 帶回 1 位", len(start_data.get("participants") or []) == 1, start_data.get("participants"))

dconn = discussions.get_conn()
thread = discussions.get_thread(dconn, uid_s1, thread_id)
check("thread.module_id 正確", thread["module_id"] == module_id, thread["module_id"])
check("thread.module_instruction 非空（有指令快照）", bool(thread["module_instruction"]),
      thread["module_instruction"])
check("module_instruction 裡含模組本身的指令文字",
      "Discuss the passage" in (thread["module_instruction"] or ""), thread["module_instruction"])
msgs = discussions.list_messages(dconn, thread_id)
check("線程有第一則訊息（觸發內容）", len(msgs) >= 1, len(msgs))
check("第一則訊息角色是 user（主持人視角，同 /say 慣例）", msgs[0]["role"] == "user", msgs[0]["role"] if msgs else None)
snapshot_instruction = thread["module_instruction"]
dconn.close()

print("── ⑥b /start：engine_spec=NULL 的參與者由 resolved_specs 解析 ─")
kconn = db.get_db()
null_participants = db.list_module_participants(kconn, null_engine_module_id)
kconn.close()
pid0 = null_participants[0]["id"]
r = post(s1_c, "/api/modules/%d/start" % null_engine_module_id, {"book": "Nala", "i": 0}, tok1)
check("NULL engine_spec 沒帶 resolved_specs → 400 ENGINE_NOT_RESOLVED",
      r.status_code == 400 and (r.get_json() or {}).get("error") == "ENGINE_NOT_RESOLVED", r.get_json())
r = post(s1_c, "/api/modules/%d/start" % null_engine_module_id,
         {"book": "Nala", "i": 0, "resolved_specs": {str(pid0): "or:openai/gpt-5.6-terra"}}, tok1)
check("帶了 resolved_specs → 200", r.status_code == 200, (r.status_code, r.get_json()))
thread_id_2 = (r.get_json() or {}).get("thread_id")
check("解析出來的席位 engine_spec 確實是送進去的那個值",
      (r.get_json() or {}).get("participants", [{}])[0].get("engine_spec") == "or:openai/gpt-5.6-terra",
      r.get_json())

print("── ⑦ 快照不變式：/start 之後編輯模組指令，不影響已開始的線程 ─")
tok1 = csrf_of(s1_c)
r = put(s1_c, f"/api/modules/{module_id}", {"instruction": "COMPLETELY DIFFERENT INSTRUCTION AFTER START"}, tok1)
check("編輯模組指令 → 200", r.status_code == 200, r.status_code)
dconn = discussions.get_conn()
thread_after_edit = discussions.get_thread(dconn, uid_s1, thread_id)
dconn.close()
check("已開始線程的 module_instruction 完全沒變（快照，不是活引用）",
      thread_after_edit["module_instruction"] == snapshot_instruction, thread_after_edit["module_instruction"])
check("已開始線程的 module_instruction 不含新指令文字",
      "COMPLETELY DIFFERENT" not in (thread_after_edit["module_instruction"] or ""),
      thread_after_edit["module_instruction"])

print("── ⑧ 圓桌 system prompt 組裝：/prepare 對模組線程把 module_instruction 前置 ─")
dconn = discussions.get_conn()
parts = discussions.list_participants(dconn, thread_id, include_removed=False)
dconn.close()
pid = parts[0]["id"]
tok1 = csrf_of(s1_c)
r = post(s1_c, f"/ai-demo/api/roundtable/{thread_id}/prepare", {"participant_id": pid, "message": "", "ui": "en"}, tok1)
check("/prepare（模組線程，or:* 席位）→ 200", r.status_code == 200, (r.status_code, r.get_json()))
prep = r.get_json() or {}
sys_msg = ((prep.get("body") or {}).get("messages") or [{}])[0].get("content", "")
check("system prompt 裡含 module_instruction 的內容（原始指令，不是編輯後的）",
      "Discuss the passage" in sys_msg, sys_msg[:300])
check("system prompt 裡含 CITE_DISCIPLINE（attach_cite=True 時附加）",
      "fabricate a" in sys_msg, sys_msg[:600])

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
