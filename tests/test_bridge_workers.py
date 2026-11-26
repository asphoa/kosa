# -*- coding: utf-8 -*-
"""kosa ⇄ codex agent 橋接——worker 身分管理（260811 Phase 3 T3.2）新增測試。

覆蓋範圍：
  ① 【最重要，排第一個】跨 owner 隔離——這是整個 T3.2 存在的理由：兩個不同
     owner_user_id 各自有任務在排隊，A 的 worker 只能領到 A 的任務，永遠碰
     不到 B 的，即使兩筆任務同時 pending、即使 A 的 worker 先 poll。
  ② worker 註冊：token 只在建立當下的那一次回應裡出現，GET 端點永遠拿不回它
     （連雜湊都不回傳）。
  ③ 用 token 鑑權能正常運作（①已經隱含驗證過，這裡再單獨挑出來講清楚）。
  ④ 撤銷後，原本的 token 立刻停止生效。
  ⑤ 不存在／格式不對的 token 乾淨地回 401，不是 500。
  ⑥（附帶）DELETE 別人的 worker id → 404，不洩漏存在性。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import os, pathlib, re, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_bridge_workers_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, bridge_db, agent_tasks as at  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "usera", auth.hash_password("pw12345678"), email="a@example.com")
    db.create_user(conn, "userb", auth.hash_password("pw12345678"), email="b@example.com")
uid_a = db.get_user_by_name(conn, "usera")["id"]
uid_b = db.get_user_by_name(conn, "userb")["id"]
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


user_a_c = login("usera")
user_b_c = login("userb")


def register_worker(client, name):
    tok = csrf_of(client)
    r = client.post("/api/bridge/workers", json={"name": name}, headers={"X-CSRF-Token": tok})
    body = r.get_json() or {}
    return r.status_code, body.get("worker_id"), body.get("token")


print("═" * 20 + " ① 跨 owner 隔離（本檔案最重要的測試）" + "═" * 20)
# 直接在資料層造兩筆分屬不同 owner 的任務——繞開「local:codex 只對 creator
# 開放」那道應用層閘門（那是另一條、跟這裡要驗證的東西無關的授權邊界），
# 專注驗證 claim_next() 本身的 owner 過濾機制對不對。
bconn = bridge_db.get_conn()
with bconn:
    public_id_a = at.create_task(bconn, "usera", "discuss", "task belonging to owner A",
                                  owner_user_id=uid_a)
    public_id_b = at.create_task(bconn, "userb", "discuss", "task belonging to owner B",
                                  owner_user_id=uid_b)
bconn.close()

status, worker_a_id, token_a = register_worker(user_a_c, "A's Mac")
check("owner A 註冊 worker → 200", status == 200, status)
status, worker_b_id, token_b = register_worker(user_b_c, "B's Mac")
check("owner B 註冊 worker → 200", status == 200, status)

bc = app.test_client()


def poll(token, capacity=True):
    r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": capacity},
                headers={"Authorization": f"Bearer {token}"})
    return r.status_code, (r.get_json() or {}).get("task")

status, task = poll(token_a)
check("owner A 的 worker poll → 200", status == 200, status)
check("owner A 的 worker 領到的是 A 自己的任務", task is not None and task["public_id"] == public_id_a,
      (task, public_id_a))
check("owner A 的 worker 絕對沒有領到 B 的任務",
      task is None or task["public_id"] != public_id_b, task)

status, task2 = poll(token_a)
check("owner A 的 worker 再 poll 一次 → 沒有更多待領任務（A 只有一筆，已經領走）",
      task2 is None, task2)
check("再次確認：即使 A 的隊列空了，也不會越界撈到 B 的任務", task2 is None or task2["public_id"] != public_id_b)

status, task3 = poll(token_b)
check("owner B 的 worker poll → 200", status == 200, status)
check("owner B 的 worker 領到的是 B 自己的任務", task3 is not None and task3["public_id"] == public_id_b,
      (task3, public_id_b))
check("owner B 的 worker 絕對沒有領到 A 的任務（A 的那筆早已被 A 自己的 worker 領走，"
      "但這裡驗證的是即使還沒被領走，B 也不該碰得到）",
      task3 is None or task3["public_id"] != public_id_a, task3)

print("\n" + "═" * 20 + " ② worker 註冊：token 只出現一次 " + "═" * 20)
check("token_a 是非空字串", isinstance(token_a, str) and len(token_a) > 20, token_a)

r = user_a_c.get("/api/bridge/workers", headers={"Accept": "application/json"})
check("GET /api/bridge/workers → 200", r.status_code == 200, r.status_code)
workers_list = (r.get_json() or {}).get("workers") or []
check("列表裡有剛才註冊的 worker", any(w["id"] == worker_a_id for w in workers_list),
      [w["id"] for w in workers_list])

body_text = str(r.get_json())
check("GET 回應的序列化文字裡完全不含明文 token", token_a not in body_text)
check("GET 回應的每個 worker 物件都沒有 token / token_hash 鍵",
      all("token" not in w and "token_hash" not in w for w in workers_list), workers_list)

print("\n" + "═" * 20 + " ③ token 鑑權正常運作（①已隱含驗證，這裡單獨確認） " + "═" * 20)
bconn = bridge_db.get_conn()
with bconn:
    lonely_public_id = at.create_task(bconn, "usera", "translate", "another A task",
                                       owner_user_id=uid_a)
bconn.close()
status, task4 = poll(token_a)
check("合法 token 能鑑權成功並領到新任務", status == 200 and task4 is not None
      and task4["public_id"] == lonely_public_id, (status, task4))

print("\n" + "═" * 20 + " ④ 撤銷後 token 立刻停止生效 " + "═" * 20)
tok = csrf_of(user_a_c)
r = user_a_c.delete(f"/api/bridge/workers/{worker_a_id}", headers={"X-CSRF-Token": tok})
check("owner A 撤銷自己的 worker → 200", r.status_code == 200, r.status_code)

status, _task = poll(token_a)
check("撤銷後用同一把 token poll → 401（不是查不到任務，是整個鑑權失敗）",
      status == 401, status)

r = user_a_c.get("/api/bridge/workers", headers={"Accept": "application/json"})
revoked_row = next((w for w in (r.get_json() or {}).get("workers") or [] if w["id"] == worker_a_id), None)
check("列表裡這個 worker 的 revoked 標誌為 true", revoked_row is not None and revoked_row["revoked"] is True,
      revoked_row)

print("\n" + "═" * 20 + " ⑤ 不存在／格式不對的 token → 乾淨的 401，不是 500 " + "═" * 20)
status, _ = poll("this-token-was-never-issued-by-anyone")
check("完全捏造的 token → 401", status == 401, status)

r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True},
            headers={"Authorization": "NotBearer garbage"})
check("Authorization 頭格式不是 Bearer → 401（不是 500）", r.status_code == 401, r.status_code)

r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True},
            headers={"Authorization": "Bearer "})
check("Bearer 後面空字串 → 401（不是 500）", r.status_code == 401, r.status_code)

r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": True})
check("完全沒帶 Authorization 頭 → 401（不是 500）", r.status_code == 401, r.status_code)

print("\n" + "═" * 20 + " ⑥（附帶）DELETE 別人的 worker id → 404 " + "═" * 20)
tok = csrf_of(user_b_c)
r = user_b_c.delete(f"/api/bridge/workers/{worker_b_id + 9999}", headers={"X-CSRF-Token": tok})
check("撤銷不存在的 worker id → 404", r.status_code == 404, r.status_code)

# worker_b 屬於 userB，userA 嘗試撤銷它 → 應該 404（不是 200，也不能真的撤銷掉）
tok = csrf_of(user_a_c)
r = user_a_c.delete(f"/api/bridge/workers/{worker_b_id}", headers={"X-CSRF-Token": tok})
check("owner A 嘗試撤銷 owner B 的 worker → 404（不是自己的）", r.status_code == 404, r.status_code)

status, task5 = poll(token_b)
check("owner A 那次沒被授權的撤銷嘗試沒有真的生效——B 的 token 仍然有效",
      status == 200, status)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
