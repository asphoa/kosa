# -*- coding: utf-8 -*-
"""260811 Phase 3 T3.8——local:<tool> 橋接存取門檻的分階段 rollout flag。

涵蓋：
  ① `KOSA_AGENT_ACCESS` 未設時（預設 "creator"），`roles.agent_allowed()`
     對任何 user 的判斷逐字節等同舊行為 `roles.is_creator()`——這是這一輪
     任務書明確要求的驗收標準：純粹的開放機制，不能連帶改變今天的實際
     存取範圍。
  ② `KOSA_AGENT_ACCESS=list` + `KOSA_AGENT_USERS=alice,bob`：只有
     creator、alice、bob 三人通過，其餘（含一般 admin）不通過。
  ③ `KOSA_AGENT_ACCESS=all`：任何登入使用者都通過；匿名（user=None）仍然
     不通過。
  ④ creator 在三種模式下都恆為 True，不依賴白名單有沒有列到他——對照
     `KOSA_ADMINS` 白名單對 creator 的既有先例（is_admin() 的 creator 分支
     同樣不依賴白名單命中）。
  ⑤ `app/engines.py::engine_spec_ok()` 端到端核一次：repoint 到
     `agent_allowed()` 之後，'local:<tool>' 的判斷確實跟著 `config.
     AGENT_ACCESS_MODE`／`config.AGENT_USER_WHITELIST` 變化，不是判斷邏輯
     换了地方掛但呼叫端沒接上。

⚠ 測試手法：`app/config.py` 在 import 時就把 `KOSA_AGENT_ACCESS`／
`KOSA_AGENT_USERS` 這兩個環境變量解析成模組層級常量
（`config.AGENT_ACCESS_MODE`／`config.AGENT_USER_WHITELIST`）——同一個
測試進程裡想核對「不同模式下的行為」，不能靠中途改 os.environ 再指望它
生效（import 早就跑完了），必須在 import 之後直接對這兩個模組屬性賦值。
這是白盒手法，但這兩個屬性本來就是設計成「按需從配置計算，不落庫」的
單純模組級常量（同 ADMIN_WHITELIST／PROJECT_MEMBERS 的既有慣例，見
app/config.py 頂部说明），直接賦值改的就是它們在生產環境裡唯一會有的來源
（環境變量解析結果），語意上等價於「換一次部署配置、重啟服務」。

資料庫用臨時目錄，不碰本機真的 kosa.db / bridge.db。"""
import os
import pathlib
import re
import sys
import tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_agent_access_rollout_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_BRIDGE_DB"] = str(_TMP / "bridge.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
os.environ["KOSA_ADMINS"] = "admin2"
# ⚠ 刻意不在這裡設 KOSA_AGENT_ACCESS/KOSA_AGENT_USERS——①要驗證的正是
# 「完全不設時」的預設行為，設了反而測不到這個分支。
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, config, roles, engines  # noqa: E402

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
    db.create_user(conn, "alice", auth.hash_password("pw12345678"), email="alice@example.com")
    db.create_user(conn, "bob", auth.hash_password("pw12345678"), email="bob@example.com")
    db.create_user(conn, "carol", auth.hash_password("pw12345678"), email="carol@example.com")
creator_user = db.get_user_by_name(conn, "asphodelus")
admin_user = db.get_user_by_name(conn, "admin2")
alice_user = db.get_user_by_name(conn, "alice")
bob_user = db.get_user_by_name(conn, "bob")
carol_user = db.get_user_by_name(conn, "carol")
conn.close()

print("═" * 20 + " ① 預設（未設 KOSA_AGENT_ACCESS）：逐字節等同 is_creator " + "═" * 20)
check("啟動時 config.AGENT_ACCESS_MODE 預設是 'creator'",
      config.AGENT_ACCESS_MODE == "creator", config.AGENT_ACCESS_MODE)
check("啟動時 config.AGENT_USER_WHITELIST 預設是空集合",
      config.AGENT_USER_WHITELIST == frozenset(), config.AGENT_USER_WHITELIST)

for label, user in [("creator", creator_user), ("一般 admin（KOSA_ADMINS 命中）", admin_user),
                     ("普通登入使用者", alice_user), ("匿名（None）", None)]:
    got = roles.agent_allowed(user)
    want = roles.is_creator(user)
    check(f"預設模式：{label} 的 agent_allowed() 與 is_creator() 判斷一致（{want}）",
          got == want, (label, got, want))

check("預設模式：admin（非 creator）不通過——舊行為是 is_creator 不是 is_admin，"
      "這條門檻本來就比一般 admin 更窄，repoint 不該意外放寬它",
      roles.agent_allowed(admin_user) is False)

print("\n" + "═" * 20 + " ② KOSA_AGENT_ACCESS=list + KOSA_AGENT_USERS=alice,bob " + "═" * 20)
# 見模組頂部說明：直接賦值模組屬性，模擬「換一次部署配置」。
config.AGENT_ACCESS_MODE = "list"
config.AGENT_USER_WHITELIST = frozenset({"alice", "bob"})

check("list 模式：alice 通過（在白名單裡）", roles.agent_allowed(alice_user) is True)
check("list 模式：bob 通過（在白名單裡）", roles.agent_allowed(bob_user) is True)
check("list 模式：carol 不通過（不在白名單裡）", roles.agent_allowed(carol_user) is False)
check("list 模式：一般 admin 不通過（KOSA_ADMINS 命中不等於 KOSA_AGENT_USERS 命中，"
      "兩份白名單刻意分開）", roles.agent_allowed(admin_user) is False)
check("list 模式：creator 仍然通過，即使他不在 KOSA_AGENT_USERS 白名單裡"
      "（creator 判斷優先於白名單，同 is_admin() 對 creator 的既有先例）",
      roles.agent_allowed(creator_user) is True)
check("list 模式：匿名仍然不通過", roles.agent_allowed(None) is False)

# 白名單比對同時認 username 與 email（同 KOSA_ADMINS 的既定規則，_identities()
# 兩者都比對）——構造一個 username 不在白名單裡、但 email 在白名單裡的
# 使用者，確認命中的是 email 這條路徑，不是碰巧 username 也對上。
config.AGENT_USER_WHITELIST = frozenset({"alice", "bob@example.com"})
someone_matched_by_email = dict(bob_user)
someone_matched_by_email["username"] = "someone-else-not-in-list"
check("list 模式：白名單比對也認 email（不只 username）",
      roles.agent_allowed(someone_matched_by_email) is True, someone_matched_by_email)
config.AGENT_USER_WHITELIST = frozenset({"alice", "bob"})  # 復原成 username 白名單，供後續斷言使用

print("\n" + "═" * 20 + " ③ KOSA_AGENT_ACCESS=all " + "═" * 20)
config.AGENT_ACCESS_MODE = "all"
config.AGENT_USER_WHITELIST = frozenset()  # all 模式下白名單應該完全不影響結果

for label, user in [("creator", creator_user), ("一般 admin", admin_user),
                     ("普通使用者 carol（不在任何白名單）", carol_user)]:
    check(f"all 模式：{label} 通過（任何登入使用者皆可）", roles.agent_allowed(user) is True, label)
check("all 模式：匿名（None）仍然不通過——'任何登入使用者' 不含未登入",
      roles.agent_allowed(None) is False)

print("\n" + "═" * 20 + " ④ 未知模式值 → fail-closed，等同 creator 模式 " + "═" * 20)
config.AGENT_ACCESS_MODE = "some_typo_value"
config.AGENT_USER_WHITELIST = frozenset({"alice"})
check("未知模式：alice 不通過（即使在白名單裡——未知值不該被當成 list 模式解讀）",
      roles.agent_allowed(alice_user) is False)
check("未知模式：creator 仍然通過（防呆線不該連 creator 自己都鎖在外面）",
      roles.agent_allowed(creator_user) is True)

print("\n" + "═" * 20 + " ⑤ engines.engine_spec_ok() 端到端核一次 repoint 生效 " + "═" * 20)
config.AGENT_ACCESS_MODE = "list"
config.AGENT_USER_WHITELIST = frozenset({"alice"})
check("engine_spec_ok('local:codex', alice) → True（list 模式命中白名單）",
      engines.engine_spec_ok("local:codex", alice_user) is True)
check("engine_spec_ok('local:codex', carol) → False（list 模式沒命中）",
      engines.engine_spec_ok("local:codex", carol_user) is False)
check("engine_spec_ok('local:codex', creator) → True（creator 恆過）",
      engines.engine_spec_ok("local:codex", creator_user) is True)
check("or:* 系列的判斷不受這個 repoint 影響（跟 agent_allowed 完全無關的分支）",
      engines.engine_spec_ok("or:deepseek/deepseek-v4", carol_user) is True)

# 復原成預設值，避免這個測試檔案的模組級 side effect 影響同一 test runner
# 裡後面才 import 這個 config 模組的其他測試檔案（各測試檔案各自起一個新
# tempdir/新 process 執行時無此顧慮，但這裡照樣復原，養成不留手尾的習慣）。
config.AGENT_ACCESS_MODE = "creator"
config.AGENT_USER_WHITELIST = frozenset()

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
