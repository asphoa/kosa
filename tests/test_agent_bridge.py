# -*- coding: utf-8 -*-
"""kosa ⇄ Mac codex agent 橋接——階段0本機全鏈路驗證（見 kosa-agent 橋接方案
§6 階段0）。涵蓋鑑權負面測試、CSRF 雙向驗證、lease 競態、重複提交、
outcome/result 一致性防禦、限流。不含逾時（需真的跑 codex 子進程）、
launchd 環境可用性（需實機 launchctl）——那兩項另外用真實環境手動驗證。

260811 Phase 3 T3.1/T3.2 就地更新（原始檔案是 260809 寫的）：
  ① agent_tasks／agent_worker_status 已經搬出 kosa.db，遷到獨立的 bridge.db
     ——本檔案原本每處直接讀寫 kosa.db 的地方（`db.get_db()`）能不碰的都不碰，
     真的需要碰 agent_tasks 資料表的地方一律改走新的 KOSA_BRIDGE_DB。
  ② 單一共享的 `KOSA_BRIDGE_TOKEN` 鑑權已被 per-worker token 取代——原本
     所有 `headers={"Authorization": "Bearer test-bridge-token-abc"}` 的地方，
     改成先用 `/api/bridge/workers` 替 admin1 註冊一個 worker、拿到它專屬的
     token 再用。**每一項既有斷言的行為意圖照舊**（poll 領到任務、result
     寫回、重複回報被拒、outcome/result 一致性防禦、限流…），只是取得
     鑑權憑證的方式換了——這正是這次更新要驗證的：DB 搬遷本身沒有破壞任何
     既有的原子性保證。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import os, pathlib, re, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_agent_bridge_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_ADMINS"] = "admin1"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "admin1", auth.hash_password("pw12345678"), email="a@example.com")
    db.create_user(conn, "student1", auth.hash_password("pw12345678"), email="s@example.com")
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


admin_c = login("admin1")
student_c = login("student1")
anon_c = app.test_client()

print("── ① 鑑權負面測試（管理員面）────────────")
r = anon_c.get("/admin/agent/")
check("未登入 GET /admin/agent/ → 302 跳登入頁", r.status_code == 302, r.status_code)

tok = csrf_of(student_c)
r = student_c.post("/admin/agent/tasks", data={"task_type": "translate", "prompt": "hi", "_csrf": tok})
check("學生帳號建立任務 → 404", r.status_code == 404, r.status_code)

r = student_c.get("/admin/agent/tasks/whatever.json")
check("學生帳號查任務狀態 → 404", r.status_code == 404, r.status_code)

r = admin_c.get("/admin/agent/")
check("admin GET /admin/agent/ → 200", r.status_code == 200, r.status_code)

print("── ①b 註冊 worker（260811 T3.2：取代單一共享 KOSA_BRIDGE_TOKEN）────────────")
tok = csrf_of(admin_c)
r = admin_c.post("/api/bridge/workers", json={"name": "測試 worker"},
                  headers={"X-CSRF-Token": tok})
check("admin1 註冊 worker → 200", r.status_code == 200, (r.status_code, r.get_json()))
worker_body = r.get_json() or {}
BRIDGE_TOKEN = worker_body.get("token")
check("回應帶 worker_id 與 token", worker_body.get("worker_id") is not None and bool(BRIDGE_TOKEN))

print("── ② CSRF 雙向驗證 ────────────")
r = admin_c.post("/admin/agent/tasks", data={"task_type": "translate", "prompt": "no csrf"})
check("管理員面缺 _csrf → 400", r.status_code == 400, r.status_code)

bc = app.test_client()
r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True},
            headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
check("橋接面帶 Bearer 無 CSRF → 200（豁免登記生效）", r.status_code == 200, r.status_code)

print("── ③ 鑑權負面測試（橋接面）────────────")
r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True})
check("橋接面無 token → 401", r.status_code == 401, r.status_code)

r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True},
            headers={"Authorization": "Bearer wrong-token-not-in-workers-table"})
check("橋接面錯 token → 401", r.status_code == 401, r.status_code)

print("── ④ 建立任務 → worker 領取 → 回報結果，全鏈路 ────────────")
tok = csrf_of(admin_c)
r = admin_c.post("/admin/agent/tasks", data={"task_type": "translate", "prompt": "hello world", "_csrf": tok})
check("admin 建立任務 → 302", r.status_code == 302, r.status_code)

r = bc.post("/api/agent-bridge/poll",
            json={"worker_host": "mba", "worker_version": "1.0", "codex_version": "codex-cli 0.147.0",
                  "auth_ok": True, "capacity": True},
            headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
task = (r.get_json() or {}).get("task")
check("worker poll 領到剛建立的任務", task is not None)

if task:
    r = bc.post("/api/agent-bridge/result", json={
        "public_id": task["public_id"], "lease_token": task["lease_token"], "outcome": "done",
        "result": "translated!", "engine": "codex-cli", "engine_version": "codex-cli 0.147.0",
        "model": "gpt-5.6-sol", "reasoning_effort": "medium", "sandbox_mode": "read-only",
        "config_hash": "abc123", "exit_code": 0, "duration_ms": 1234, "result_bytes": 15,
    }, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    check("worker 回報 done 結果 → 200", r.status_code == 200, r.status_code)

    r = admin_c.get(f"/admin/agent/tasks/{task['public_id']}.json")
    data = r.get_json() or {}
    check("admin 查詢任務 → status=done", data.get("status") == "done", data.get("status"))
    check("admin 查詢任務 → result 正確帶出", data.get("result") == "translated!", data.get("result"))
    check("provenance.model 正確帶出", (data.get("provenance") or {}).get("model") == "gpt-5.6-sol")

    print("── ⑤ lease 競態：重複回報（遲到結果）────────────")
    r = bc.post("/api/agent-bridge/result", json={
        "public_id": task["public_id"], "lease_token": task["lease_token"], "outcome": "done",
        "result": "duplicate", "engine": "codex-cli", "exit_code": 0,
    }, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    check("已完成任務再次回報 → 409 stale_lease", r.status_code == 409, r.status_code)

    r = admin_c.get(f"/admin/agent/tasks/{task['public_id']}.json")
    check("重複回報後，原本的 result 沒有被覆蓋",
          r.get_json().get("result") == "translated!")

print("── ⑥ outcome/result 一致性防禦（schema CHECK 之外的第一道）────────────")
tok = csrf_of(admin_c)
admin_c.post("/admin/agent/tasks", data={"task_type": "discuss", "prompt": "q-consistency", "_csrf": tok})
r = bc.post("/api/agent-bridge/poll",
            json={"worker_host": "mba", "worker_version": "1.0", "codex_version": "x",
                  "auth_ok": True, "capacity": True},
            headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
t2 = (r.get_json() or {}).get("task")
if t2:
    r = bc.post("/api/agent-bridge/result", json={
        "public_id": t2["public_id"], "lease_token": t2["lease_token"],
        "outcome": "error_crash", "result": "不該出現在錯誤裡的內容", "failure_kind": "x",
    }, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    check("error 帶 result → 400 整請求拒收", r.status_code == 400, r.status_code)

    r = bc.post("/api/agent-bridge/result", json={
        "public_id": t2["public_id"], "lease_token": t2["lease_token"],
        "outcome": "error_crash", "failure_kind": None,
    }, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    check("error 缺 failure_kind → bad_outcome(400)", r.status_code == 400, r.status_code)

    r = bc.post("/api/agent-bridge/result", json={
        "public_id": t2["public_id"], "lease_token": t2["lease_token"],
        "outcome": "error_crash", "failure_kind": "codex_nonzero_exit",
        "failure_detail": "boom", "exit_code": 1,
    }, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"})
    check("正確的 error 回報 → 200", r.status_code == 200, r.status_code)

print("── ⑦ 建立端限流（6/小時）────────────")
for i in range(6):
    tok = csrf_of(admin_c)
    admin_c.post("/admin/agent/tasks", data={"task_type": "discuss", "prompt": f"rate-{i}", "_csrf": tok})
tok = csrf_of(admin_c)
r = admin_c.post("/admin/agent/tasks", data={"task_type": "discuss", "prompt": "over-limit", "_csrf": tok},
                  follow_redirects=True)
check("超過每小時上限 → flash 顯示上限訊息", "上限" in r.get_data(as_text=True))

print("── ⑧ 暴力猜 token 限流 ────────────")
bc2 = app.test_client()
last_status = None
for i in range(25):
    r = bc2.post("/api/agent-bridge/poll", json={}, headers={"Authorization": f"Bearer guess-{i}"})
    last_status = r.status_code
check("連續猜 token 超過 20 次/分鐘 → 最終變成 429", last_status == 429, last_status)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
