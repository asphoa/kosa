# -*- coding: utf-8 -*-
"""kosa ⇄ codex agent 橋接——per-owner 配額 + 從未被領走任務的janitor（260811
Phase 3 T3.3）新增測試。

覆蓋範圍：
  ① per-owner 限流隔離——owner A 撞到自己的每小時上限，不影響 owner B 建任務
     （這是 T3.3 存在的理由：舊版全站共用一組配額，A 跑滿額度會連帶鎖住 B）。
  ② 全域天花板——多個 owner 各自都沒超過自己的配額，但合計超過
     GLOBAL_HOURLY_CAP 時，即使是全新的、額度尚未用滿的 owner 也會被擋。
  ③ 從未被領取的 pending 任務 janitor：cancel_never_claimed_pending() 把
     排隊超過 24 小時的 pending 任務標成 cancelled/never_claimed，24 小時內
     的新任務不受影響。

直接呼叫 app.agent_tasks 的函式，不透過 HTTP——這裡要精準控制 created_at
（模擬「24 小時前建立」），透過 HTTP 端點做不到這件事，貼近
tests/test_bridge_workers.py 直接在資料層操作的既有先例。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import os, pathlib, sys, tempfile
from datetime import datetime, timedelta, timezone

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_bridge_quotas_"))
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
    for i in range(12):
        db.create_user(conn, f"owner{i}", auth.hash_password("pw12345678"), email=f"o{i}@example.com")
owner_ids = {}
for i in range(12):
    owner_ids[i] = db.get_user_by_name(conn, f"owner{i}")["id"]
conn.close()


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(dt):
    return dt.isoformat(timespec="seconds")


print("═" * 20 + " ① per-owner 限流隔離 " + "═" * 20)
bconn = bridge_db.get_conn()
with bconn:
    for i in range(at.HOURLY_CAP):
        at.create_task(bconn, "ownerA", "discuss", f"A task {i}", owner_user_id=owner_ids[0])
ok_a, reason_a = at.under_caps(bconn, owner_ids[0])
check(f"owner A 建滿 {at.HOURLY_CAP} 筆後自己再建 → 被擋", ok_a is False, (ok_a, reason_a))
check("擋下的理由是 per-owner 訊息（不是全站訊息）", reason_a == f"已達每小時上限（{at.HOURLY_CAP} 次）", reason_a)

ok_b, reason_b = at.under_caps(bconn, owner_ids[1])
check("owner B（全新、沒建過任何任務）完全不受 owner A 額度用滿影響 → 通過",
      ok_b is True and reason_b is None, (ok_b, reason_b))
with bconn:
    pid_b = at.create_task(bconn, "ownerB", "discuss", "B's first task", owner_user_id=owner_ids[1])
check("owner B 確實能建立任務", bool(pid_b))
bconn.close()

print("\n" + "═" * 20 + " ② 全域天花板 " + "═" * 20)
bconn = bridge_db.get_conn()
# 已經用了：owner A 的 6 筆 + owner B 的 1 筆 = 7 筆。分散用 owner 2..11
# （10 個不同 owner，每人幾筆、輪流建，避開任何單一 owner 撞到自己的
# HOURLY_CAP）填到全站合計 >= GLOBAL_HOURLY_CAP——驗證天花板確實是全站合計，
# 不是逐 owner 判斷（filler 本身不呼叫 under_caps，直接寫資料層，所以填充
# 過程不受任何個別 owner 的配額影響，這裡只是刻意分散避免混淆）。
existing = at.count_created_since(bconn, at.hours_ago_iso(1))
check(f"目前全站計數 {existing} 小於 GLOBAL_HOURLY_CAP {at.GLOBAL_HOURLY_CAP}（測試前提）",
      existing < at.GLOBAL_HOURLY_CAP, (existing, at.GLOBAL_HOURLY_CAP))

with bconn:
    i = 2
    while at.count_created_since(bconn, at.hours_ago_iso(1)) < at.GLOBAL_HOURLY_CAP:
        at.create_task(bconn, f"owner{i % 12}", "discuss", "filler",
                        owner_user_id=owner_ids[i % 12])
        i += 1

total_now = at.count_created_since(bconn, at.hours_ago_iso(1))
check(f"全站計數已達到/超過 GLOBAL_HOURLY_CAP（{total_now} vs {at.GLOBAL_HOURLY_CAP}）",
      total_now >= at.GLOBAL_HOURLY_CAP, (total_now, at.GLOBAL_HOURLY_CAP))

# 開一個全新的、這一小時內從未建過任何任務的 owner——它自己的 per-owner
# 額度絕對沒用過，仍應該被全域天花板擋下,證明擋下的是全域那一關而非
# per-owner 那一關。
conn2 = db.get_db()
with conn2:
    db.create_user(conn2, "owner_fresh", auth.hash_password("pw12345678"), email="fresh@example.com")
brand_new_owner = db.get_user_by_name(conn2, "owner_fresh")["id"]
conn2.close()

count_fresh = at.count_created_since_by_owner(bconn, at.hours_ago_iso(1), brand_new_owner)
check(f"這個 owner 自己的計數（{count_fresh}）是 0（測試前提，確保接下來的擋不可能是 per-owner 那一關）",
      count_fresh == 0, count_fresh)
ok_global, reason_global = at.under_caps(bconn, brand_new_owner)
check("全站合計超過 GLOBAL_HOURLY_CAP 時，即使這個 owner 自己額度全新未用也被擋",
      ok_global is False, (ok_global, reason_global))
check("擋下的理由是全站訊息（不是「你的」上限那句）", "全站" in (reason_global or ""), reason_global)
bconn.close()

print("\n" + "═" * 20 + " ③ 從未被領走的 pending 任務 janitor " + "═" * 20)
bconn = bridge_db.get_conn()
owner_j = owner_ids[6]
with bconn:
    old_pid = at.create_task(bconn, "ownerJ", "discuss", "stale pending", owner_user_id=owner_j)
    recent_pid = at.create_task(bconn, "ownerJ", "discuss", "fresh pending", owner_user_id=owner_j)
    # 直接改 created_at，模擬「25 小時前建立、始終沒有 worker 來領」。
    old_created = _iso(datetime.now(timezone.utc) - timedelta(hours=25))
    bconn.execute("UPDATE agent_tasks SET created_at=? WHERE public_id=?", (old_created, old_pid))

with bconn:
    n_cancelled = at.cancel_never_claimed_pending(bconn)
check("janitor 恰好取消了 1 筆（那筆 25 小時前的，不是 0 筆也不是把新的也殺了）",
      n_cancelled == 1, n_cancelled)

old_row = at.get_task(bconn, old_pid)
check("舊任務 status 變成 cancelled", old_row["status"] == "cancelled", old_row["status"])
check("舊任務 failure_kind 是 never_claimed", old_row["failure_kind"] == "never_claimed", old_row["failure_kind"])
check("舊任務 delivered_at 仍是 NULL（還沒和解寫回 discussions.db，等 _reconcile 去處理）",
      old_row["delivered_at"] is None, old_row["delivered_at"])

recent_row = at.get_task(bconn, recent_pid)
check("24 小時內的新任務完全不受影響，仍是 pending", recent_row["status"] == "pending", recent_row["status"])
check("新任務 failure_kind 仍是 NULL", recent_row["failure_kind"] is None, recent_row["failure_kind"])

with bconn:
    n_cancelled2 = at.cancel_never_claimed_pending(bconn)
check("再跑一次 janitor → 0 筆（已經處理過的不會被重複計數，冪等）", n_cancelled2 == 0, n_cancelled2)
bconn.close()

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
