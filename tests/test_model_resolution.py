# -*- coding: utf-8 -*-
"""260810：驗 resolvePrefix()/_resolve_model()/api_models 三處對 OpenRouter
`:batch` 變體的排除——bug 是「排序取最後一個」這個啟發式，把同一模型的
`:batch`（非同步 Batch API，本站同步呼叫端打不通）誤當成「最新版本」選中，
因為冒號在字母排序裡永遠排在純模型 id 後面。

三處要修（見 260810 交接文件與各檔案內的同日註解）：
  · app/openai_compat.py 的 _resolve_model()（伺服器端自動選型）
  · templates/preferences.html 的 resolvePrefix()（前端自動選型，JS，見
    test_resolve_prefix_js.js——Jinja 模板裡的行內 JS，不是獨立檔案，另開
    Node 測試用正則截出函式原始碼直接 eval，不是複製一份）
  · app/views_ai_demo.api_models（完整清單的出口）——這裡要求不同：只濾
    :batch，:free 之類正常能用的變體要留著（is_free 篩選還依賴 :free 存在）。

資料庫用臨時目錄，不碰本機真的 data/。"""
import os, pathlib, sys, tempfile

SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_model_resolution_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth, model_catalog, openai_compat  # noqa: E402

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


def login():
    c = app.test_client()
    import re
    lg = c.get("/login")
    m = re.search(rb'name="_csrf" value="([^"]+)"', lg.data)
    tok = m.group(1).decode()
    r = c.post("/login", data={"username": "asphodelus", "password": "pw12345678", "_csrf": tok},
               follow_redirects=False)
    if r.status_code != 302:
        raise RuntimeError(f"login 失敗: {r.status_code}")
    return c


# ── 灌一份帶 :batch/:free 變體的假目錄，模擬 OpenRouter 真實形狀 ──────────
FAKE_MODELS = [
    # 省錢主力 prefix：deepseek/deepseek-v4——一般版 + :free 變體，無 :batch
    {"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "context_length": 128000,
     "prompt_price": 0.0000003, "completion_price": 0.0000012, "modality": "text", "is_free": 0},
    {"id": "deepseek/deepseek-v4-pro:free", "name": "DeepSeek V4 Pro (free)", "context_length": 128000,
     "prompt_price": 0, "completion_price": 0, "modality": "text", "is_free": 1},
    # 論述最強 prefix：openai/gpt-5——一般版 + :batch 變體（本站打不通那種）
    {"id": "openai/gpt-5.6-terra", "name": "OpenAI: GPT-5.6 Terra", "context_length": 200000,
     "prompt_price": 0.000003, "completion_price": 0.000012, "modality": "text", "is_free": 0},
    {"id": "openai/gpt-5.6-terra:batch", "name": "OpenAI: GPT-5.6 Terra (batch)", "context_length": 200000,
     "prompt_price": 0.0000015, "completion_price": 0.000006, "modality": "text", "is_free": 0},
]

mcconn = model_catalog.get_conn()
with mcconn:
    mcconn.execute("DELETE FROM models")
    for m in FAKE_MODELS:
        mcconn.execute(
            """INSERT INTO models (id, name, context_length, prompt_price, completion_price,
                 modality, is_free, raw, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (m["id"], m["name"], m["context_length"], m["prompt_price"], m["completion_price"],
             m["modality"], m["is_free"], "{}", 0),
        )
    import time as _time
    model_catalog._meta_set(mcconn, "last_sync_at", str(_time.time()))
mcconn.close()

print("── ① openai_compat._resolve_model()：排除 :batch，正常匹配一般版 ────")
resolved = openai_compat._resolve_model(None)
check("沒指定模型時不誤選 :batch 變體", not resolved.endswith(":batch"), resolved)
check("沒指定模型時仍能正確解析出一般版",
      resolved == "deepseek/deepseek-v4-pro", resolved)

print("── ② openai_compat._resolve_model()：使用者明確指定時原樣放行（含 :free）────")
explicit = openai_compat._resolve_model("deepseek/deepseek-v4-pro:free")
check("使用者自己選 :free 不被攔", explicit == "deepseek/deepseek-v4-pro:free", explicit)

print("── ③ /ai-demo/api/models：完整清單濾掉 :batch，保留 :free ────")
c = login()
r = c.get("/ai-demo/api/models", headers={"Accept": "application/json"})
check("/ai-demo/api/models → 200", r.status_code == 200, r.status_code)
ids = [m["id"] for m in r.get_json()["models"]]
check("清單裡沒有任何 :batch 變體", not any(i.endswith(":batch") for i in ids), ids)
check("清單裡仍保留 :free 變體（不是一竿子打掉所有冒號後綴）",
      "deepseek/deepseek-v4-pro:free" in ids, ids)
check("清單裡仍有一般版模型", "openai/gpt-5.6-terra" in ids, ids)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
