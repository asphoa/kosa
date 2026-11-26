# -*- coding: utf-8 -*-
"""kosa ⇄ codex agent 橋接——能力廣播 / protocol_version / 通用 local:<tool>
席位（260811 Phase 3 T3.4）新增測試。

覆蓋範圍：
  ① poll() 帶 `tools` → workers.tools_json 落庫正確。
  ② poll() 不帶 `tools`（模擬今天還沒升級的舊版 worker 腳本）→ 不炸、且落庫
     成隱含的單一 codex 工具，向下相容。
  ③ engine_spec_ok() 現在接受 local:<tool> 形狀（local:claude／local:agy），
     且仍然只對 creator 開放（access 沒有跟著放寬——這是任務書明確要求的
     範圍界線，不是遺漏）。
  ④ engine_spec_ok() 拒絕不像工具代號的字串（local:; rm -rf、local: 空
     工具名、local:UPPER 大寫）。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import json
import os, pathlib, re, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_bridge_caps_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_ADMINS"] = "admin1"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, bridge_db, engines  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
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


creator_c = login("asphodelus")  # KOSA_CREATOR 預設就是 asphodelus，見 app/config.py


def register_worker(client, name):
    tok = csrf_of(client)
    r = client.post("/api/bridge/workers", json={"name": name}, headers={"X-CSRF-Token": tok})
    body = r.get_json() or {}
    return body.get("worker_id"), body.get("token")


worker_id, token = register_worker(creator_c, "caps 測試 worker")
check("worker 註冊成功", bool(token), token)

bc = app.test_client()


def _workers_tools_json(wid):
    bconn = bridge_db.get_conn()
    row = bconn.execute("SELECT tools_json, protocol_version FROM workers WHERE id=?", (wid,)).fetchone()
    bconn.close()
    return row


print("═" * 20 + " ① poll 帶 tools → 落庫正確 " + "═" * 20)
r = bc.post("/api/agent-bridge/poll", json={
    "auth_ok": True, "capacity": False, "protocol_version": 2,
    "tools": [{"tool": "codex", "version": "0.147.0", "auth_ok": True},
              {"tool": "claude", "version": "2.1", "auth_ok": False}],
}, headers={"Authorization": f"Bearer {token}"})
check("poll 帶 tools → 200", r.status_code == 200, r.status_code)
row = _workers_tools_json(worker_id)
check("workers.protocol_version 落庫成 2", row["protocol_version"] == 2, row["protocol_version"])
tools_stored = json.loads(row["tools_json"])
check("workers.tools_json 是兩個工具",
      len(tools_stored) == 2 and {t["tool"] for t in tools_stored} == {"codex", "claude"}, tools_stored)
claude_entry = next(t for t in tools_stored if t["tool"] == "claude")
check("claude 那個工具的 auth_ok 落庫成 False", claude_entry.get("auth_ok") is False, claude_entry)

print("\n" + "═" * 20 + " ② poll 不帶 tools（模擬舊版 worker 腳本）→ 不炸、隱含單一 codex " + "═" * 20)
r = bc.post("/api/agent-bridge/poll", json={"auth_ok": True, "capacity": False},
            headers={"Authorization": f"Bearer {token}"})
check("poll 完全不帶 tools/protocol_version（今天所有既有 worker 的實際形狀）→ 200",
      r.status_code == 200, r.status_code)
row2 = _workers_tools_json(worker_id)
check("workers.protocol_version 缺席時落庫成 1（MIN_PROTOCOL_VERSION 的初始值）",
      row2["protocol_version"] == 1, row2["protocol_version"])
tools_stored2 = json.loads(row2["tools_json"])
check("workers.tools_json 落庫成隱含的單一 codex 工具", tools_stored2 == [{"tool": "codex"}], tools_stored2)

print("\n" + "═" * 20 + " ③ engine_spec_ok 接受 local:<tool>，仍然只對 creator 開放 " + "═" * 20)
conn = db.get_db()
creator_row = db.get_user_by_name(conn, "asphodelus")
student_row = db.get_user_by_name(conn, "student1")
conn.close()

check("engine_spec_ok('local:codex', creator) → True（既有行為不變）",
      engines.engine_spec_ok("local:codex", creator_row) is True)
check("engine_spec_ok('local:claude', creator) → True（T3.4 新開放的形狀）",
      engines.engine_spec_ok("local:claude", creator_row) is True)
check("engine_spec_ok('local:agy', creator) → True",
      engines.engine_spec_ok("local:agy", creator_row) is True)
check("engine_spec_ok('local:claude', student) → False（access 沒有跟著放寬，仍是 creator-only）",
      engines.engine_spec_ok("local:claude", student_row) is False)
check("engine_spec_ok('local:codex', student) → False（既有行為不變）",
      engines.engine_spec_ok("local:codex", student_row) is False)
check("engine_spec_ok('local:claude', None) → False（匿名）",
      engines.engine_spec_ok("local:claude", None) is False)

print("\n" + "═" * 20 + " ④ engine_spec_ok 拒絕不像工具代號的字串 " + "═" * 20)
check("engine_spec_ok('local:; rm -rf', creator) → False（含分號/空白，不是合法 slug）",
      engines.engine_spec_ok("local:; rm -rf", creator_row) is False)
check("engine_spec_ok('local:', creator) → False（空工具名）",
      engines.engine_spec_ok("local:", creator_row) is False)
check("engine_spec_ok('local:CODEX', creator) → False（大寫不在允許字元集內）",
      engines.engine_spec_ok("local:CODEX", creator_row) is False)
check("engine_spec_ok('local:codex/../etc', creator) → False（斜線不合法）",
      engines.engine_spec_ok("local:codex/../etc", creator_row) is False)
check("engine_spec_ok('or:deepseek/deepseek-v4', student) → True（OpenRouter 不受這次改動影響）",
      engines.engine_spec_ok("or:deepseek/deepseek-v4", student_row) is True)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
