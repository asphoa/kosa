# -*- coding: utf-8 -*-
"""跨庫和解冪等升級（260811 Phase 3 T3.5）新增測試。

背景：bridge.db 的 agent_tasks 與 discussions.db 的 messages 是兩個獨立
SQLite 檔案，和解（把已終結的 local:codex 任務結果寫回討論串）沒辦法一次
交易跨兩個檔案原子完成。260811 T3.5 之前是「先 mark_delivered（bridge.db）
後 add_message（discussions.db）」——若進程死在兩步中間，那則回覆永久遺失
（見 app/agent_tasks.py mark_delivered() 260811 T3.5 前的 docstring）。

T3.5 反過來：先寫 discussions.db（帶 agent_public_id 當冪等錨點），後標
bridge.db 定案；messages(agent_public_id) 上的 partial UNIQUE index 讓「重寫
同一個 public_id」變成安全的 no-op（撞 IntegrityError，接住當「已送達」）。

這裡直接呼叫 app.views_roundtable._reconcile() 而不是走 /agent-sync HTTP
端點——只有直接呼叫才能精準模擬「訊息已經寫了、mark_delivered 還沒跑」這個
崩潰中間態，HTTP 端點做不到這麼細的控制，貼近既有測試（test_bridge_workers.py
等）直接操作資料層的慣例。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import os, pathlib, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_reconcile_idem_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, discussions, bridge_db, agent_tasks as at  # noqa: E402
from app.views_roundtable import _reconcile  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

conn = db.get_db()
with conn:
    db.create_user(conn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
uid = db.get_user_by_name(conn, "asphodelus")["id"]
conn.close()


def _make_done_roundtable_task(dconn, bconn, thread_id, participant_id, result_text):
    """建一筆已經跑完（status='done'）、還沒定案（delivered_at IS NULL）的
    圓桌任務——供下面兩個情境測試直接操作，繞過真的 codex 呼叫。"""
    with bconn:
        public_id = at.create_roundtable_task(
            bconn, created_by="asphodelus", owner_user_id=uid,
            thread_id=thread_id, participant_id=participant_id, prompt="q")
        claimed = at.claim_next(bconn, capacity=True, owner_user_id=uid)
    with bconn:
        outcome = at.submit_result(
            bconn, public_id=public_id, lease_token=claimed["lease_token"],
            outcome="done", result=result_text, engine="codex-cli", exit_code=0)
    assert outcome == "ok", outcome
    return public_id


print("═" * 20 + " 情境① 崩潰模擬：訊息已寫、mark_delivered 還沒跑 " + "═" * 20)
dconn = discussions.get_conn()
thread_id = discussions.create_roundtable(
    dconn, uid, "nala", 1, "reconcile test", [{"name": "Codex", "engine_spec": "local:codex"}])
participant_id = discussions.list_participants(dconn, thread_id)[0]["id"]

bconn = bridge_db.get_conn()
public_id = _make_done_roundtable_task(dconn, bconn, thread_id, participant_id, "the real reply")

# 模擬「上一輪和解在 add_message 成功、mark_delivered 之前被殺」——直接呼叫
# discussions.add_message() 帶上 agent_public_id，刻意不呼叫 mark_delivered。
discussions.add_message(
    dconn, thread_id, "assistant", "the real reply",
    engine="local:codex", participant_id=participant_id, agent_public_id=public_id)

task_before = at.get_task(bconn, public_id)
check("模擬崩潰後：任務在 bridge.db 裡仍是未定案（delivered_at IS NULL）——這就是崩潰中間態",
      task_before["delivered_at"] is None, task_before["delivered_at"])
msgs_before = discussions.list_messages(dconn, thread_id)
check("模擬崩潰後：discussions.db 裡確實已經有這則訊息（1 則）", len(msgs_before) == 1, len(msgs_before))

# 重跑完整的和解流程——這就是「進程重啟後下一次 agent-sync」。
n = _reconcile(bconn, dconn, thread_id, uid)
check("重跑 _reconcile() 後回傳 1（這次呼叫確實把這筆任務處理完了）", n == 1, n)

msgs_after = discussions.list_messages(dconn, thread_id)
check("重跑之後：discussions.db 裡『恰好』還是 1 則訊息（不是 0，也不是 2）",
      len(msgs_after) == 1, len(msgs_after))
check("那則訊息的內容還是原本那則（沒有被憑空覆寫成別的東西）",
      msgs_after[0]["content"] == "the real reply", msgs_after[0]["content"])
check("那則訊息帶著正確的 agent_public_id", msgs_after[0]["agent_public_id"] == public_id,
      msgs_after[0]["agent_public_id"])

task_after = at.get_task(bconn, public_id)
check("重跑之後：任務在 bridge.db 裡終於被正確標成已定案（delivered_at 非 NULL）",
      task_after["delivered_at"] is not None, task_after["delivered_at"])

print("\n" + "═" * 20 + " 情境② 兩次「併發」和解：連續呼叫兩次，第二次安全 no-op " + "═" * 20)
public_id2 = _make_done_roundtable_task(dconn, bconn, thread_id, participant_id, "second reply")

n1 = _reconcile(bconn, dconn, thread_id, uid)
check("第一次 _reconcile() 呼叫 → 回傳 1（真的送達了一則新回覆）", n1 == 1, n1)
msgs_mid = discussions.list_messages(dconn, thread_id)
check("第一次呼叫後：discussions.db 累計恰好 2 則訊息（第一則 + 這一則）",
      len(msgs_mid) == 2, len(msgs_mid))

# 「兩個幾乎同時的請求」不需要真的併發——第二次呼叫時，第一次已經把這筆任務
# 定案（delivered_at 非 NULL），undelivered_finished() 天然查不到它了，這正是
# 「第二次呼叫是安全 no-op」要驗證的東西：不靠併發也能證明冪等成立。
n2 = _reconcile(bconn, dconn, thread_id, uid)
check("第二次連續呼叫 _reconcile()（模擬併發的另一個請求）→ 回傳 0（沒有東西可處理，安全 no-op）",
      n2 == 0, n2)
msgs_final = discussions.list_messages(dconn, thread_id)
check("第二次呼叫之後：discussions.db 仍然恰好 2 則訊息（沒有被第二次呼叫多寫出一則重複的）",
      len(msgs_final) == 2, len(msgs_final))

print("\n" + "═" * 20 + " 情境③ 直接撞唯一索引：手動重放同一個 public_id 應該被拒收 " + "═" * 20)
try:
    discussions.add_message(
        dconn, thread_id, "assistant", "duplicate attempt",
        engine="local:codex", participant_id=participant_id, agent_public_id=public_id2)
    check("對已存在的 agent_public_id 再次 add_message() → 應該拋 IntegrityError，卻沒有拋",
          False, "沒有拋出例外")
except Exception as e:
    import sqlite3
    check("對已存在的 agent_public_id 再次 add_message() → 拋出 sqlite3.IntegrityError",
          isinstance(e, sqlite3.IntegrityError), type(e).__name__)
msgs_after_manual = discussions.list_messages(dconn, thread_id)
check("手動重放撞索引失敗後，訊息數量沒有變化（仍是 2 則，不是 3）",
      len(msgs_after_manual) == 2, len(msgs_after_manual))

bconn.close()
dconn.close()

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
