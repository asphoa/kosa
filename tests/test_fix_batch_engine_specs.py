# -*- coding: utf-8 -*-
"""260810：驗 scripts/fix_batch_engine_specs.py——T0.1 的 :batch 誤選 bug 修好
之前，已經寫進資料庫的壞 engine_spec（participants／user_ai_actions／
user_prefs.aiEngines）不會自己好，這支腳本負責一次性攤平成正常的 or:X。

用真實的 app 函式建種子資料（discussions.create_thread/add_participant、
db.create_ai_action），不手刻 SQL 插入，避免跟 schema 漂移。資料庫用臨時
目錄，不碰本機真的 data/；跑一次 --dry-run 確認不寫入，再跑一次真的執行，
確認冪等（第二次執行 0 筆變更）。"""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_fix_batch_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, discussions  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


app = create_app()
app.config["TESTING"] = True

kconn = db.get_db()
with kconn:
    uid = db.create_user(kconn, "asphodelus", auth.hash_password("pw12345678"), email="c@example.com")
    action_id = db.create_ai_action(
        kconn, uid, "壞掉的動作", "分析這句話", "or:openai/gpt-5.6-terra:batch",
        None, "verse", True, True)
    kconn.execute(
        "INSERT INTO user_prefs (user_id, data, updated) VALUES (?, ?, ?)",
        (uid, json.dumps({"aiEngines": {
            "default": "or:google/gemini-3.6-flash:batch",
            "translate": "or:deepseek/deepseek-v4-pro",  # 正常值，不該被動到
        }}), 0),
    )
kconn.close()

dconn = discussions.get_conn()
with dconn:
    thread_id = discussions.create_thread(dconn, uid, "Nala", 0, "test")
    pid = discussions.add_participant(dconn, thread_id, "GPT", "or:openai/gpt-5.6-terra:batch")
    pid_ok = discussions.add_participant(dconn, thread_id, "OK", "or:deepseek/deepseek-v4-pro")
dconn.close()

# ── 動態載入腳本（檔名不是合法模組名，路徑含 -，用 importlib）────────────
spec = importlib.util.spec_from_file_location(
    "fix_batch_engine_specs", SITE / "scripts" / "fix_batch_engine_specs.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

print("── dry-run：只回報筆數，不寫入 ────")
n1 = mod.fix_participants(_TMP / "discussions.db", dry_run=True)
n2 = mod.fix_user_ai_actions(_TMP / "kosa.db", dry_run=True)
n3 = mod.fix_user_prefs(_TMP / "kosa.db", dry_run=True)
check("dry-run 抓到 1 筆壞 participants", n1 == 1, n1)
check("dry-run 抓到 1 筆壞 user_ai_actions", n2 == 1, n2)
check("dry-run 抓到 1 筆壞 user_prefs（該 user 的 blob 裡有壞值）", n3 == 1, n3)

dconn = discussions.get_conn()
p = discussions.get_participant(dconn, thread_id, pid)
dconn.close()
check("dry-run 之後 participants 資料庫裡原值未變", p["engine_spec"].endswith(":batch"), p["engine_spec"])

print("── 真的執行 ────")
mod.fix_participants(_TMP / "discussions.db", dry_run=False)
mod.fix_user_ai_actions(_TMP / "kosa.db", dry_run=False)
mod.fix_user_prefs(_TMP / "kosa.db", dry_run=False)

dconn = discussions.get_conn()
p = discussions.get_participant(dconn, thread_id, pid)
p_ok = discussions.get_participant(dconn, thread_id, pid_ok)
dconn.close()
check("壞席位修好了", p["engine_spec"] == "or:openai/gpt-5.6-terra", p["engine_spec"])
check("正常席位沒被動到", p_ok["engine_spec"] == "or:deepseek/deepseek-v4-pro", p_ok["engine_spec"])

kconn = db.get_db()
action = db.get_ai_action(kconn, uid, action_id)
prefs_row = kconn.execute("SELECT data FROM user_prefs WHERE user_id=?", (uid,)).fetchone()
kconn.close()
check("壞自訂動作修好了", action["engine_spec"] == "or:openai/gpt-5.6-terra", action["engine_spec"])
prefs_data = json.loads(prefs_row["data"])
check("user_prefs.default 修好了",
      prefs_data["aiEngines"]["default"] == "or:google/gemini-3.6-flash", prefs_data["aiEngines"])
check("user_prefs.translate（本來就正常）沒被動到",
      prefs_data["aiEngines"]["translate"] == "or:deepseek/deepseek-v4-pro", prefs_data["aiEngines"])

print("── 冪等：再跑一次應該 0 筆變更 ────")
n1b = mod.fix_participants(_TMP / "discussions.db", dry_run=True)
n2b = mod.fix_user_ai_actions(_TMP / "kosa.db", dry_run=True)
n3b = mod.fix_user_prefs(_TMP / "kosa.db", dry_run=True)
check("第二次執行 0 筆變更（冪等）", (n1b, n2b, n3b) == (0, 0, 0), (n1b, n2b, n3b))

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
