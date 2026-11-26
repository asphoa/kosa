# -*- coding: utf-8 -*-
"""260811 Phase 3 T3.7——失步/失敗狀態具體化，測兩塊確定性後端邏輯：

  ① 失敗訊息的工具替換（app/views_roundtable.py::_failure_text()）——
     `_FAILURE_TEXT` 的每個模板從寫死「codex」改成吃 `{tool}` 佔位符，
     `error_auth` 額外有逐工具的復原步驟（`_AUTH_REMEDY`）。這裡直接呼叫
     `_failure_text()`（純函式，吃一個 dict-like task_row，不碰資料庫），
     不需要走完整個 HTTP 全鏈路。
  ② 逐 worker 能力端點（app/views_roundtable.py::api_agent_capability()）——
     回應形狀從單一全域布林 `local_codex` 改成陣列 `local_tools`：只回報
     「呼叫者本人有權限 AND 名下至少一個未撤銷、最近廣播過該工具、心跳夠
     新鮮的 worker」的交集。這裡走真實 HTTP（註冊 worker → poll 回報
     tools → 打 capability 端點），因為要驗證的正是端點之間的串接，不是
     單一函式。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db / discussions.db。"""
import json
import os
import pathlib
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_agent_ui_states_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, bridge_db, agent_tasks as at  # noqa: E402
from app.views_roundtable import _failure_text, _AUTH_REMEDY  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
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

print("═" * 20 + " ① _failure_text() 工具替換 " + "═" * 20)


def row(**kw):
    """task_row 只需要支援 `[]` 取值——`_failure_text()` 用的欄位都在這裡，
    一般 dict 就夠，不必真的造一筆 sqlite3.Row。"""
    base = {"tool": "codex", "failure_kind": None, "status": "error_crash", "failure_detail": None}
    base.update(kw)
    return base


# ── error_timeout：同一個模板，換兩種 tool，文字要換掉 ──
t_codex = _failure_text(row(tool="codex", failure_kind="error_timeout", status="error_timeout"))
t_claude = _failure_text(row(tool="claude", failure_kind="error_timeout", status="error_timeout"))
check("error_timeout：tool=codex 的訊息裡有 'codex'", "codex 執行逾時" in t_codex, t_codex)
check("error_timeout：tool=claude 的訊息裡有 'claude'，不是硬編碼的 'codex'",
      "claude 執行逾時" in t_claude and "codex" not in t_claude, t_claude)

# ── error_auth：三個工具的復原步驟要各自不同，不能是同一句泛用文字 ──
auth_codex = _failure_text(row(tool="codex", failure_kind="error_auth", status="error_auth"))
auth_claude = _failure_text(row(tool="claude", failure_kind="error_auth", status="error_auth"))
auth_agy = _failure_text(row(tool="agy", failure_kind="error_auth", status="error_auth"))
check("error_auth：codex 的訊息帶 `codex login`", "codex login" in auth_codex, auth_codex)
check("error_auth：claude 的訊息不是照抄 codex 的復原步驟",
      auth_claude != auth_codex and "codex login" not in auth_claude, auth_claude)
check("error_auth：agy 的訊息不是照抄 codex/claude 的復原步驟",
      auth_agy != auth_codex and auth_agy != auth_claude and "codex login" not in auth_agy, auth_agy)
check("三個工具的 error_auth 文字兩兩不同（不是套同一句泛用模板）",
      len({auth_codex, auth_claude, auth_agy}) == 3)
check("_AUTH_REMEDY 涵蓋 codex/claude/agy 三個轉接器",
      set(_AUTH_REMEDY) == {"codex", "claude", "agy"}, set(_AUTH_REMEDY))

# ── 沒有 {tool} 佔位符的模板（lease_expired/cancelled/never_claimed）不受影響 ──
lease_msg = _failure_text(row(tool="agy", failure_kind="lease_expired", status="error_timeout"))
check("lease_expired 文字不提任何特定 CLI 工具名（worker 睡眠/斷網跟哪個工具無關）",
      "worker 未在租約內回報" in lease_msg, lease_msg)
never_msg = _failure_text(row(tool="claude", failure_kind="never_claimed", status="cancelled"))
check("never_claimed 文字維持原樣（不含 {tool} 佔位符，格式化是安全的 no-op）",
      "排隊超過 24 小時" in never_msg, never_msg)

# ── tool 欄位缺席（防禦性——DB schema 是 NOT NULL DEFAULT 'codex'，
#    但函式自己也要對 falsy 值退回 'codex'，不是直接把 None/'' 塞進句子裡）──
none_tool_msg = _failure_text(row(tool=None, failure_kind="error_crash", status="error_crash"))
check("tool 欄位是 None 時退回 'codex'（不是印出 'None 執行失敗'）",
      "codex 執行失敗" in none_tool_msg, none_tool_msg)

# ── 未知 failure_kind：也要換成正確的 tool，不是恆寫死 codex ──
unknown_msg = _failure_text(row(tool="agy", failure_kind="some_weird_kind", status="error_crash"))
check("未知 failure_kind 的兜底訊息也帶正確的 tool", "agy 執行失敗（some_weird_kind）" in unknown_msg,
      unknown_msg)

# ── detail 仍然照舊附加在後面 ──
with_detail = _failure_text(row(tool="codex", failure_kind="error_crash", status="error_crash",
                                 failure_detail="boom exploded"))
check("failure_detail 仍然附加在訊息尾端", "詳細訊息：boom exploded" in with_detail, with_detail)


print("\n" + "═" * 20 + " ② 逐 worker 能力端點（local_tools） " + "═" * 20)


def register_worker(client, name):
    tok = csrf_of(client)
    r = client.post("/api/bridge/workers", json={"name": name}, headers={"X-CSRF-Token": tok})
    body = r.get_json() or {}
    return body.get("worker_id"), body.get("token")


def poll(token, tools):
    bc = app.test_client()
    return bc.post("/api/agent-bridge/poll", json={
        "auth_ok": True, "capacity": False, "protocol_version": 2, "tools": tools,
    }, headers={"Authorization": f"Bearer {token}"})


def capability():
    return creator_c.get("/ai-demo/api/agent/capability").get_json()


check("尚未註冊任何 worker 時，capability.local_tools 為空",
      capability()["local_tools"] == [])

wid_a, tok_a = register_worker(creator_c, "Worker A (codex)")
check("worker A 註冊成功", tok_a is not None)
r = poll(tok_a, [{"tool": "codex", "version": "1.0", "auth_ok": True}])
check("worker A poll → 200", r.status_code == 200, r.status_code)

check("worker A 廣播 codex 且剛上線 → capability 裡有 codex",
      "codex" in capability()["local_tools"], capability())
check("worker A 沒廣播過 agy → capability 裡沒有 agy",
      "agy" not in capability()["local_tools"], capability())

wid_b, tok_b = register_worker(creator_c, "Worker B (agy, 將被打成過期)")
r = poll(tok_b, [{"tool": "agy", "version": "unknown", "auth_ok": True}])
check("worker B poll → 200", r.status_code == 200, r.status_code)
check("worker B 剛上線廣播 agy → 這時 capability 裡有 agy",
      "agy" in capability()["local_tools"], capability())

# 手動把 worker B 的 last_seen_at 打成超過 ONLINE_WINDOW_SECONDS 之前——
# 模擬「這台 Mac 睡眠了很久，早該被視為離線」的情境，不必真的等 180 秒。
stale_ts = (datetime.now(timezone.utc)
            - timedelta(seconds=at.ONLINE_WINDOW_SECONDS + 30)).isoformat(timespec="seconds")
bconn = bridge_db.get_conn()
with bconn:
    bconn.execute("UPDATE workers SET last_seen_at=? WHERE id=?", (stale_ts, wid_b))
bconn.close()

caps_after_stale = capability()
check("worker B 心跳打成過期後，agy 不再出現在 capability（stale 不算在線）",
      "agy" not in caps_after_stale["local_tools"], caps_after_stale)
check("worker A（仍新鮮）的 codex 不受 worker B 過期影響，繼續出現",
      "codex" in caps_after_stale["local_tools"], caps_after_stale)

# 兩個 worker、不同工具集，都在線 → union 正確回報。
wid_c, tok_c = register_worker(creator_c, "Worker C (claude)")
r = poll(tok_c, [{"tool": "claude", "version": "1.0", "auth_ok": True}])
check("worker C poll → 200", r.status_code == 200, r.status_code)
caps_union = capability()
check("兩個都在線、工具集不同的 worker（A=codex, C=claude）→ union 正確回報兩者",
      set(caps_union["local_tools"]) == {"codex", "claude"}, caps_union)

# 撤銷 worker A 之後，它廣播過的 codex 應該從 capability 消失（即使它的
# last_seen_at 仍然新鮮——撤銷是比心跳更硬的門檻）。
tok_csrf = csrf_of(creator_c)
r = creator_c.delete(f"/api/bridge/workers/{wid_a}", headers={"X-CSRF-Token": tok_csrf})
check("撤銷 worker A → 200", r.status_code == 200, r.status_code)
caps_after_revoke = capability()
check("worker A 撤銷後，codex 從 capability 消失（撤銷比心跳新鮮度更硬）",
      "codex" not in caps_after_revoke["local_tools"], caps_after_revoke)
check("worker C 的 claude 不受 worker A 撤銷影響，仍在",
      "claude" in caps_after_revoke["local_tools"], caps_after_revoke)

print("\n" + "═" * 20 + " ③（附帶）min_protocol_version 隨 worker 列表回應帶出 " + "═" * 20)
r = creator_c.get("/api/bridge/workers", headers={"Accept": "application/json"})
body = r.get_json() or {}
check("GET /api/bridge/workers 回應帶 min_protocol_version",
      body.get("min_protocol_version") == at.MIN_PROTOCOL_VERSION, body.get("min_protocol_version"))
worker_c_row = next((w for w in body.get("workers") or [] if w["id"] == wid_c), None)
check("worker 物件本身帶 protocol_version",
      worker_c_row is not None and worker_c_row["protocol_version"] == 2, worker_c_row)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
