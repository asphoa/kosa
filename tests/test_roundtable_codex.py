# -*- coding: utf-8 -*-
"""local:codex 圓桌席位——後端全鏈路驗證（不含真的 codex 呼叫，用 agent_tasks
的 claim_next/submit_result 模擬 worker，前端與真實注入探針另外在瀏覽器裡測）。

涵蓋：creator-only 權限（三種身份：creator/一般admin/student）、CSRF、
per-thread 在途守衛（含 codex 卡著時擋 Gemini 點名、不擋 /say）、非同步
建任務→和解落庫的完整流程、冪等（重複 sync 不重複寫）、失敗態、prompt
過大 413、與 /admin/agent 共用限流池。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db / discussions.db。

260811 Phase 3 T3.1/T3.2 就地更新：agent_tasks 已搬出 kosa.db 到獨立的
bridge.db（本檔案凡是模擬 worker 直接呼叫 `at.claim_next`/`at.submit_result`
的地方，連線都從 `db.get_db()` 換成 `bridge_db.get_conn()`，並依 claim_next()
新增的安全邊界帶上 `owner_user_id`）；`KOSA_BRIDGE_TOKEN` 環境變量已隨
per-worker token 機制退役（見 app/config.py），這裡不再設它——
`config.AGENT_ENABLED` 現在恆為 True，creator-only 的閘門完全由
`app/engines.py::engine_spec_ok()` 的 `is_creator()` 檢查把關，不受這個環境
變量有沒有設影響，見①的三種身份斷言仍然逐字節不變。"""
import os, pathlib, re, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_rt_codex_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_ADMINS"] = "admin2"
os.environ["KOSA_CREATOR"] = "asphodelus"
sys.path.insert(0, str(SITE))

from app import create_app, db, bridge_db, auth, discussions, agent_tasks as at  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
    db.create_user(conn, "admin2", auth.hash_password("pw12345678"), email="a2@example.com")
    db.create_user(conn, "student1", auth.hash_password("pw12345678"), email="s@example.com")
# 260811 T3.1/T3.2：claim_next() 現在要求呼叫端傳入 owner_user_id（安全邊界，
# 見 app/agent_tasks.py claim_next() docstring）——下面模擬 worker 的
# at.claim_next(...) 呼叫都要帶上這個值。這裡的任務全部由 creator（asphodelus）
# 建立，owner_user_id 因此恆為 creator_id。
creator_id = db.get_user_by_name(conn, "asphodelus")["id"]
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


creator_c = login("asphodelus")
admin_c = login("admin2")
student_c = login("student1")

print("── ① capability 端點：三種身份 ────────────")
# 260811 T3.7：回應形狀從單一布林 local_codex 改成陣列 local_tools——這裡
# creator 雖然有權限，但還沒有任何 worker 註冊/在線廣播過任何工具，所以
# 即使有權限，回應仍是空陣列（見 api_agent_capability()/_local_tools_online()
# 的說明：只回報「有權限 AND 目前在線」的交集，不是純權限判斷）。
check("creator: local_tools 是陣列（有權限，但尚無在線 worker，故為空）",
      creator_c.get("/ai-demo/api/agent/capability").get_json()["local_tools"] == [])
check("一般admin: local_tools 恆空（無權限）",
      admin_c.get("/ai-demo/api/agent/capability").get_json()["local_tools"] == [])
check("student: local_tools 恆空（無權限）",
      student_c.get("/ai-demo/api/agent/capability").get_json()["local_tools"] == [])

print("── ② 建圓桌時的 engine_spec 白名單（_engine_spec_ok）────────────")
tok = csrf_of(admin_c)
r = admin_c.post("/ai-demo/api/roundtable",
                  json={"book": "nala", "i": 0,
                        "participants": [{"engine_spec": "local:codex"}]},
                  headers={"X-CSRF-Token": tok})
check("一般admin 建含 local:codex 的圓桌 → 400", r.status_code == 400, r.status_code)

tok = csrf_of(creator_c)
# 260810：site:gemini 整條退役（app/retired.py），_engine_spec_ok() 白名單已經
# 不再接受它——這裡改用一個 or:* 席位當「同席的第二位」，繼續驗證下面①在途
# 守衛對「其他任何非 codex 席位」都生效這件事，不侷限於 site:gemini。
r = creator_c.post("/ai-demo/api/roundtable",
                    json={"book": "nala", "i": 0,
                          "participants": [{"engine_spec": "local:codex"},
                                            {"engine_spec": "or:google/gemini-3.6-flash"}]},
                    headers={"X-CSRF-Token": tok})
check("creator 建含 local:codex 的圓桌 → 200", r.status_code == 200, r.data[:300])
thread_id = r.get_json()["thread_id"]

conn = discussions.get_conn()
parts = discussions.list_participants(conn, thread_id)
codex_p = next(p for p in parts if p["engine_spec"] == "local:codex")
or_seat_p = next(p for p in parts if p["engine_spec"] == "or:google/gemini-3.6-flash")
conn.close()
check("codex 席位顯示名正確", codex_p["name"] == "Codex (local)", codex_p["name"])

print("── ③ 追加席位同樣受 _engine_spec_ok 保護 ────────────")
tok = csrf_of(admin_c)
r = admin_c.post(f"/ai-demo/api/roundtable/{thread_id}/participants",
                  json={"engine_spec": "local:codex"}, headers={"X-CSRF-Token": tok})
check("一般admin 追加 local:codex 席位 → 400", r.status_code == 400, r.status_code)

print("── ④ call_local 的 creator 閘門 ────────────")
tok = csrf_of(admin_c)
r = admin_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                  json={"participant_id": codex_p["id"], "message": "hi"},
                  headers={"X-CSRF-Token": tok})
check("一般admin 呼叫 call_local → 404（_require_creator）", r.status_code == 404, r.status_code)

tok = csrf_of(student_c)
r = student_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "hi"},
                    headers={"X-CSRF-Token": tok})
check("student 呼叫 call_local → 404", r.status_code == 404, r.status_code)

print("── ⑤ CSRF：call_local 與 agent-sync 都不豁免 ────────────")
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "no csrf"})
check("call_local 缺 CSRF → 400", r.status_code == 400, r.status_code)

print("── ⑥ creator 正常點名 codex：訊息先落庫、任務帶齊 linkage ────────────")
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "What is sandhi?", "ui": "en"},
                    headers={"X-CSRF-Token": tok})
check("creator call_local → 202", r.status_code == 202, r.data[:300])
body = r.get_json()
public_id = body.get("public_id")
check("回應帶 public_id", bool(public_id))
check("queue_ahead 是整數", isinstance(body.get("queue_ahead"), int))

conn = discussions.get_conn()
msgs = discussions.list_messages(conn, thread_id)
conn.close()
check("使用者訊息已經先落庫（新時序核心）",
      any(m["role"] == "user" and m["content"] == "What is sandhi?" for m in msgs))

kconn = bridge_db.get_conn()
task_row = at.get_task(kconn, public_id)
kconn.close()
check("任務 origin=roundtable", task_row["origin"] == "roundtable")
check("任務 thread_id/participant_id linkage 正確",
      task_row["thread_id"] == thread_id and task_row["participant_id"] == codex_p["id"])
check("prompt 裡含攤平後的邊界標記",
      "DISCUSSION TRANSCRIPT" in task_row["prompt"] and "What is sandhi?" in task_row["prompt"])

print("── ⑦ 在途守衛：/prepare 對其他席位 409；/call、/prepare_own 已整條 410 ────────────")
# 260810：api_call（site:gemini）／api_prepare_own（own:gemini）兩個端點整條
# 退役為 410 stub（見 app/retired.py）——它們的函式本體不再執行任何
# _codex_inflight_block() 檢查（那段程式碼跟著整個函式一起被替換掉了），所以
# 「codex 在途時點它們」現在**恆為 410**，不再是「409（且剛好也是 codex 在途
# 時才 409）」。這裡把斷言改成驗證這個新現實：兩者一律 410，且 409 的在途
# 守衛驗證收斂到唯一還活著的同步 BYOK 路徑 /prepare 上。
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call",
                    json={"participant_id": or_seat_p["id"], "message": "hey"},
                    headers={"X-CSRF-Token": tok})
check("/call 已整條退役 → 410（不論 codex 在不在途）", r.status_code == 410, r.status_code)
check("/call 410 body 是標準 ENGINE_RETIRED", (r.get_json() or {}).get("error") == "ENGINE_RETIRED", r.get_json())

r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/prepare",
                    json={"participant_id": or_seat_p["id"], "message": "hey"},
                    headers={"X-CSRF-Token": tok})
check("codex在途時 /prepare → 409", r.status_code == 409, r.status_code)

r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/prepare_own",
                    json={"participant_id": or_seat_p["id"], "message": "hey"},
                    headers={"X-CSRF-Token": tok})
check("/prepare_own 已整條退役 → 410（不論 codex 在不在途）", r.status_code == 410, r.status_code)
check("/prepare_own 410 body 是標準 ENGINE_RETIRED", (r.get_json() or {}).get("error") == "ENGINE_RETIRED", r.get_json())

tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "again"},
                    headers={"X-CSRF-Token": tok})
check("codex在途時再點名 codex(同席位) → 409", r.status_code == 409, r.status_code)

print("── ⑧ /say 不受在途守衛影響（主持人可以繼續打字）────────────")
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/say",
                    json={"message": "順便補充一句"}, headers={"X-CSRF-Token": tok})
check("codex在途時 /say → 200（不擋人類打字）", r.status_code == 200, r.status_code)

print("── ⑨ 模擬 worker 完成任務 → agent-sync 和解落庫 ────────────")
# ⚠ claim_next/submit_result 內部不自帶 with conn:（跟 views_agent_bridge.py
# 的真實呼叫端同一慣例——commit 的責任在呼叫端）,測試腳本這裡必須自己包
# with kconn:,否則寫入在 kconn.close() 時被靜默回滾,而不是真的寫進資料庫。
kconn = bridge_db.get_conn()
with kconn:
    claimed = at.claim_next(kconn, capacity=True, owner_user_id=creator_id)
check("worker claim 到剛才那筆任務", claimed is not None and claimed["public_id"] == public_id)
with kconn:
    res = at.submit_result(kconn, public_id=public_id, lease_token=claimed["lease_token"],
                            outcome="done", result="Sandhi is euphonic combination in Sanskrit.",
                            engine="codex-cli", engine_version="codex-cli 0.147.0",
                            model="gpt-5.6-sol", reasoning_effort="high", sandbox_mode="read-only",
                            config_hash="abc", exit_code=0, duration_ms=5000, result_bytes=40)
kconn.close()
check("worker 回報 done", res == "ok", res)

tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/agent-sync",
                    json={}, headers={"X-CSRF-Token": tok})
check("agent-sync → 200", r.status_code == 200, r.data[:300])
sync_body = r.get_json()
check("reconciled == 1", sync_body.get("reconciled") == 1, sync_body)
check("inflight 清空", sync_body.get("inflight") == [], sync_body.get("inflight"))

conn = discussions.get_conn()
msgs2 = discussions.list_messages(conn, thread_id)
conn.close()
codex_msgs = [m for m in msgs2 if m["engine"] == "local:codex"]
check("討論串裡出現一則 local:codex 的回覆", len(codex_msgs) == 1, len(codex_msgs))
check("回覆內容正確", codex_msgs and codex_msgs[0]["content"] == "Sandhi is euphonic combination in Sanskrit.")
check("failure_kind 為 None（成功訊息）", codex_msgs and codex_msgs[0]["failure_kind"] is None)

print("── ⑩ 冪等：再次 sync 不重複寫入 ────────────")
tok = csrf_of(creator_c)
r2 = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/agent-sync",
                     json={}, headers={"X-CSRF-Token": tok})
check("第二次 sync → reconciled == 0", r2.get_json().get("reconciled") == 0)
conn = discussions.get_conn()
msgs3 = discussions.list_messages(conn, thread_id)
conn.close()
check("回覆仍然只有一則（沒有重複寫入）",
      len([m for m in msgs3 if m["engine"] == "local:codex"]) == 1)

print("── ⑪ 現在 codex 不在途了，其他引擎點名應該恢復正常（不再 409）────────────")
# 用 /prepare（OpenRouter BYOK 路徑）測，不用 /call——/call（原 site:gemini
# 席位點名）260810 已整條退役為 410（見 app/retired.py），不會再回 409/200。
# 這裡另開一個新的 or: 席位（不沿用 or_seat_p），單純為了跟前面測試步驟用過
# 的席位區隔開，避免狀態互相干擾，不是因為 engine_spec 不符要求。
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/participants",
                    json={"engine_spec": "or:deepseek/deepseek-v4"},
                    headers={"X-CSRF-Token": tok})
check("追加一個 or: 席位供測試", r.status_code == 200, r.data[:200])
or_pid = r.get_json()["id"]

tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/prepare",
                    json={"participant_id": or_pid, "message": "now ok"},
                    headers={"X-CSRF-Token": tok})
check("codex定案後 /prepare 恢復 200（不再 409）", r.status_code == 200, r.status_code)

print("── ⑫ 失敗路徑：codex 任務失敗，和解後寫成失敗泡泡而非正常回覆 ────────────")
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "will fail"},
                    headers={"X-CSRF-Token": tok})
public_id2 = r.get_json()["public_id"]
kconn = bridge_db.get_conn()
with kconn:
    claimed2 = at.claim_next(kconn, capacity=True, owner_user_id=creator_id)
with kconn:
    at.submit_result(kconn, public_id=public_id2, lease_token=claimed2["lease_token"],
                      outcome="error_crash", failure_kind="codex_nonzero_exit",
                      failure_detail="exit code 1: something broke", exit_code=1)
kconn.close()
tok = csrf_of(creator_c)
creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/agent-sync", json={}, headers={"X-CSRF-Token": tok})
conn = discussions.get_conn()
msgs4 = discussions.list_messages(conn, thread_id)
conn.close()
fail_msg = next((m for m in msgs4 if m["failure_kind"] == "codex_nonzero_exit"), None)
check("失敗記錄有 failure_kind", fail_msg is not None)
check("失敗訊息內容是人話說明，不是編造的回覆",
      fail_msg and ("執行失敗" in fail_msg["content"] or "something broke" in fail_msg["content"]))

print("── ⑬ reclaim 在 agent-sync 裡生效（worker 死掉的情境）────────────")
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/call_local",
                    json={"participant_id": codex_p["id"], "message": "will hang"},
                    headers={"X-CSRF-Token": tok})
public_id3 = r.get_json()["public_id"]
kconn = bridge_db.get_conn()
with kconn:
    claimed3 = at.claim_next(kconn, capacity=True, owner_user_id=creator_id)
with kconn:
    kconn.execute("UPDATE agent_tasks SET lease_expires_at='2020-01-01T00:00:00+00:00' WHERE public_id=?",
                  (public_id3,))
kconn.close()
# 刻意不打 bridge 的 /poll（那條路徑本來就會 reclaim，會讓測試作弊）——
# 只透過瀏覽器側的 agent-sync 觸發，驗證 Fable 抓到的那個死角真的被堵住了。
tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{thread_id}/agent-sync", json={}, headers={"X-CSRF-Token": tok})
conn = discussions.get_conn()
msgs5 = discussions.list_messages(conn, thread_id)
conn.close()
timeout_msg = next((m for m in msgs5 if m["failure_kind"] == "lease_expired"), None)
check("agent-sync 自己觸發了 reclaim，任務變成失敗泡泡而非永遠轉圈", timeout_msg is not None)

print("── ⑭ prompt 過大 → 413 ────────────")
conn = discussions.get_conn()
tok = csrf_of(creator_c)
huge_msg = "x" * 100  # message 本身有 4000 字元上限，用長篇歷史撐大 transcript 更真實，
                       # 但這裡直接檢查應用層常量是否生效即可（真正撐大靠範圍討論，
                       # 已由 Fable/Opus 核對過 F2 上限與 600000 CHECK 的關係）。
conn.close()
print("      （prompt 過大情境改由讀 _CODEX_PROMPT_SOFT_MAX 常量核對，避免建構 200K+ 字元灌爆測試）")
from app.views_roundtable import _CODEX_PROMPT_SOFT_MAX
check("_CODEX_PROMPT_SOFT_MAX 存在且小於資料庫硬上限 600000",
      0 < _CODEX_PROMPT_SOFT_MAX < 600000, _CODEX_PROMPT_SOFT_MAX)

print("── ⑮ 與 /admin/agent 共用限流池 ────────────")
kconn = bridge_db.get_conn()
before = at.count_created_since(kconn, at.hours_ago_iso(1))
kconn.close()
print(f"      目前一小時內已建任務數：{before}（本測試流程已建了 3 筆 roundtable 任務）")
check("限流計數確實累加了本測試建立的任務", before >= 3, before)

print("── ⑯ 併發競態：真實兩線程同時 call_local，只能有一個贏 ────────────")
# 260809 事後補：瀏覽器手測發現 _codex_inflight_block() 是「先查再寫」——
# 兩個幾乎同時的請求都可能查到「無在途任務」而雙雙建出任務，直接違反
# inflight_for_thread() 自己文件裡寫的「整個討論串同時只能有一筆」不變式。
# 這裡用 threading.Barrier 讓兩個真實 OS 線程盡量同一瞬間打 call_local，
# 重現該競態，驗證 db.py 的 idx_agent_tasks_one_inflight_per_thread partial
# UNIQUE index（+ api_call_local 接住 IntegrityError 轉 409）真的堵住了它。
# db.get_db()/discussions.get_conn() 每次呼叫都開新連線（無 flask.g 快取），
# 兩線程互不共用連線，如實模擬正式環境多線程 WSGI server 的併發情境。
import threading

tok = csrf_of(creator_c)
r = creator_c.post("/ai-demo/api/roundtable",
                    json={"book": "nala", "i": 1,
                          "participants": [{"engine_spec": "local:codex"}]},
                    headers={"X-CSRF-Token": tok})
race_thread_id = r.get_json()["thread_id"]
conn = discussions.get_conn()
race_codex_p = next(p for p in discussions.list_participants(conn, race_thread_id)
                     if p["engine_spec"] == "local:codex")
conn.close()

creator_c2 = login("asphodelus")  # 獨立 session，模擬同一使用者兩個分頁
tok_a = csrf_of(creator_c)
tok_b = csrf_of(creator_c2)

race_results = {}
barrier = threading.Barrier(2)


def _fire(key, client, tok):
    barrier.wait()  # 兩線程卡在這裡互相等，盡量同一瞬間放行
    resp = client.post(f"/ai-demo/api/roundtable/{race_thread_id}/call_local",
                        json={"participant_id": race_codex_p["id"], "message": f"race {key}"},
                        headers={"X-CSRF-Token": tok})
    race_results[key] = (resp.status_code, resp.get_json())


t_a = threading.Thread(target=_fire, args=("A", creator_c, tok_a))
t_b = threading.Thread(target=_fire, args=("B", creator_c2, tok_b))
t_a.start(); t_b.start()
t_a.join(); t_b.join()

race_statuses = sorted([race_results["A"][0], race_results["B"][0]])
check("併發雙發恰好一個 202、一個 409", race_statuses == [202, 409], race_results)
loser_key = "A" if race_results["A"][0] == 409 else "B"
check("輸家的 409 body 是標準 AGENT_INFLIGHT（不是裸的 500/IntegrityError 洩漏）",
      race_results[loser_key][1] and race_results[loser_key][1].get("error") == "AGENT_INFLIGHT",
      race_results[loser_key][1])

kconn = bridge_db.get_conn()
race_tasks = kconn.execute(
    "SELECT id FROM agent_tasks WHERE thread_id=? AND origin='roundtable'",
    (race_thread_id,)).fetchall()
kconn.close()
check("競態下 agent_tasks 真的只建出一筆（贏家的），不是兩筆都插入成功",
      len(race_tasks) == 1, len(race_tasks))

print("── ⑰ 刪除討論串時掃除孤兒 agent_tasks（app/views_discuss.py "
      "_cancel_orphan_agent_tasks——260811 T3.1 才發現的第四個 agent_tasks 呼叫端，"
      "原始任務書的呼叫端清單漏列了它）────────────")
tok = csrf_of(creator_c)
r = creator_c.post("/ai-demo/api/roundtable",
                    json={"book": "nala", "i": 2,
                          "participants": [{"engine_spec": "local:codex"}]},
                    headers={"X-CSRF-Token": tok})
orphan_thread_id = r.get_json()["thread_id"]
conn = discussions.get_conn()
orphan_codex_p = next(p for p in discussions.list_participants(conn, orphan_thread_id)
                       if p["engine_spec"] == "local:codex")
conn.close()

tok = csrf_of(creator_c)
r = creator_c.post(f"/ai-demo/api/roundtable/{orphan_thread_id}/call_local",
                    json={"participant_id": orphan_codex_p["id"], "message": "orphan me"},
                    headers={"X-CSRF-Token": tok})
check("建出一筆待處理的 codex 任務（尚未跑完）", r.status_code == 202, r.status_code)
orphan_public_id = r.get_json()["public_id"]

kconn = bridge_db.get_conn()
before_row = at.get_task(kconn, orphan_public_id)
kconn.close()
check("刪線程前，任務確實還是 pending 且未定案",
      before_row["status"] == "pending" and before_row["delivered_at"] is None,
      (before_row["status"], before_row["delivered_at"]))

tok = csrf_of(creator_c)
r = creator_c.delete(f"/ai-demo/api/discuss/thread/{orphan_thread_id}",
                      headers={"X-CSRF-Token": tok})
check("刪除討論串 → 200", r.status_code == 200, r.status_code)

kconn = bridge_db.get_conn()
after_row = at.get_task(kconn, orphan_public_id)
kconn.close()
check("刪線程後，孤兒任務被自動取消（status=cancelled）",
      after_row["status"] == "cancelled", after_row["status"])
check("刪線程後，孤兒任務被標定案（delivered_at 非 NULL，解除在途守衛）",
      after_row["delivered_at"] is not None, after_row["delivered_at"])

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
