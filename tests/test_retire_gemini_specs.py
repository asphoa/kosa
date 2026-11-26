# -*- coding: utf-8 -*-
"""260810：驗 scripts/retire_gemini_engine_specs.py——Task 1.1 刪除站方
site:gemini／用戶自帶 own:gemini 兩條 AI 引擎路徑後，資料庫裡已經存在的舊
engine_spec 值不會自己好，這支腳本負責一次性清乾淨（user_ai_actions 設回
NULL，user_prefs.aiEngines 裡的鍵整個刪掉）。

跟 tests/test_fix_batch_engine_specs.py 同一套紀律：用真實的 app 函式
（db.create_ai_action）建種子資料，不手刻 SQL；資料庫用臨時目錄，不碰本機
真的 data/；先 --dry-run 確認不寫入，再真的執行，最後驗冪等（第二次執行
0 筆變更）；並額外驗「不相關的正常值不受影響」與「discussions.db 的
participants 表刻意不被這支腳本碰」。"""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_retire_gemini_"))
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
    # 一個帶已退役 site:gemini engine_spec 的自訂動作，一個正常值不該被動到。
    bad_action_id = db.create_ai_action(
        kconn, uid, "壞掉的動作", "分析這句話", "site:gemini",
        None, "verse", True, True)
    ok_action_id = db.create_ai_action(
        kconn, uid, "正常動作", "翻譯這句話", "or:deepseek/deepseek-v4",
        None, "verse", True, True)
    unset_action_id = db.create_ai_action(
        kconn, uid, "沒綁定的動作", "隨便問問", None,
        None, "verse", True, True)
    kconn.execute(
        "INSERT INTO user_prefs (user_id, data, updated) VALUES (?, ?, ?)",
        (uid, json.dumps({"aiEngines": {
            "default": "own:gemini",
            "translate": "site:gemini",
            "background": "or:deepseek/deepseek-v4-pro",  # 正常值，不該被動到
        }}), 0),
    )
kconn.close()

# discussions.db 的圓桌歷史發言記錄——腳本應該完全不碰這個表。
dconn = discussions.get_conn()
with dconn:
    thread_id = discussions.create_thread(dconn, uid, "Nala", 0, "test")
    hist_pid = discussions.add_participant(dconn, thread_id, "Gemini", "site:gemini")
dconn.close()

# ── 動態載入腳本（檔名不是合法模組名，路徑含底線沒問題，但沿用既有慣例用 importlib）───
spec = importlib.util.spec_from_file_location(
    "retire_gemini_engine_specs", SITE / "scripts" / "retire_gemini_engine_specs.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

KOSA_DB = _TMP / "kosa.db"

print("── dry-run：只回報筆數，不寫入 ────")
n1 = mod.fix_user_ai_actions(KOSA_DB, dry_run=True)
n2 = mod.fix_user_prefs(KOSA_DB, dry_run=True)
check("dry-run 抓到 1 筆壞 user_ai_actions", n1 == 1, n1)
check("dry-run 抓到 1 筆壞 user_prefs（該 user 的 blob 裡有 2 個壞值，算 1 筆 user）", n2 == 1, n2)

kconn = db.get_db()
bad_action = db.get_ai_action(kconn, uid, bad_action_id)
kconn.close()
check("dry-run 之後 user_ai_actions 資料庫裡原值未變", bad_action["engine_spec"] == "site:gemini",
      bad_action["engine_spec"])

print("── 真的執行 ────")
mod.fix_user_ai_actions(KOSA_DB, dry_run=False)
mod.fix_user_prefs(KOSA_DB, dry_run=False)

kconn = db.get_db()
bad_action = db.get_ai_action(kconn, uid, bad_action_id)
ok_action = db.get_ai_action(kconn, uid, ok_action_id)
unset_action = db.get_ai_action(kconn, uid, unset_action_id)
prefs_row = kconn.execute("SELECT data FROM user_prefs WHERE user_id=?", (uid,)).fetchone()
kconn.close()

check("壞自訂動作的 engine_spec 被設回 NULL", bad_action["engine_spec"] is None, bad_action["engine_spec"])
check("正常自訂動作沒被動到", ok_action["engine_spec"] == "or:deepseek/deepseek-v4", ok_action["engine_spec"])
check("本來就沒綁定的動作仍是 NULL（沒被誤動）", unset_action["engine_spec"] is None)

prefs_data = json.loads(prefs_row["data"])
check("user_prefs.aiEngines.default 鍵已整個刪除",
      "default" not in prefs_data["aiEngines"], prefs_data["aiEngines"])
check("user_prefs.aiEngines.translate 鍵已整個刪除",
      "translate" not in prefs_data["aiEngines"], prefs_data["aiEngines"])
check("user_prefs.aiEngines.background（本來就正常）沒被動到",
      prefs_data["aiEngines"].get("background") == "or:deepseek/deepseek-v4-pro", prefs_data["aiEngines"])

print("── discussions.db 的 participants 表刻意不被這支腳本碰 ────")
dconn = discussions.get_conn()
hist_p = discussions.get_participant(dconn, thread_id, hist_pid)
dconn.close()
check("歷史圓桌席位的 engine_spec 原封不動（不竄改歷史記錄）",
      hist_p["engine_spec"] == "site:gemini", hist_p["engine_spec"])

print("── 冪等：再跑一次應該 0 筆變更 ────")
n1b = mod.fix_user_ai_actions(KOSA_DB, dry_run=True)
n2b = mod.fix_user_prefs(KOSA_DB, dry_run=True)
check("第二次執行 0 筆變更（冪等）", (n1b, n2b) == (0, 0), (n1b, n2b))

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
