# -*- coding: utf-8 -*-
"""260811 Task 1.4 改版：本檔案原本驗的是 resolvePrefix()/_resolve_model()/
api_models 三處對 OpenRouter `:batch` 變體的排除（260810 那輪 bug 修復）。
_resolve_model() 的「沒指定模型就用前綴在目錄裡自動挑一個」這條隱性預設本身
已經整條刪除（連同 templates/preferences.html 的 RECOMMENDED_CARDS／
AI_FUNCTIONS[*].hintPrefix 一起——都是站方替用戶做模型分級/推薦的機制），
改成：**沒有 model_id 就是使用者錯誤**，`_resolve_model(None)` 直接拋
`ValueError("MODEL_REQUIRED")`，由每個 `prepare_*` 端點接住轉成 400。

三件事要驗：
  ① app/openai_compat._resolve_model()：沒給 model_id → ValueError；給了就原樣
     放行（含 :free 這類冒號後綴變體，不做任何過濾——那是使用者自己明確選的）。
  ② 端到端：真的打一個活著的 prepare_* 路由（/ai-demo/api/prepare_or_translate），
     不帶 model 欄位，應該回 400 {"error":"MODEL_REQUIRED"}，不是 500（驗證
     ValueError 有被每個呼叫端接住，不是裸露傳播）。
  ③ app/views_ai_demo.api_models（完整清單的出口，這部分**沒有變**，:batch
     排除邏輯依然存在，跟 _resolve_model 的刪除無關）——只濾 :batch，:free
     之類正常能用的變體要留著（is_free 篩選還依賴 :free 存在）。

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


def csrf_of(c):
    c.get("/")
    return c.get_cookie("csrf_token").value


# ── 灌一份帶 :batch/:free 變體的假目錄，模擬 OpenRouter 真實形狀 ──────────
FAKE_MODELS = [
    {"id": "deepseek/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "context_length": 128000,
     "prompt_price": 0.0000003, "completion_price": 0.0000012, "modality": "text", "is_free": 0},
    {"id": "deepseek/deepseek-v4-pro:free", "name": "DeepSeek V4 Pro (free)", "context_length": 128000,
     "prompt_price": 0, "completion_price": 0, "modality": "text", "is_free": 1},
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

print("── ① openai_compat._resolve_model()：沒給 model_id → ValueError('MODEL_REQUIRED') ────")
try:
    openai_compat._resolve_model(None)
    check("沒給 model_id 應該拋 ValueError", False, "沒有拋錯——站方不該再自動猜一個模型")
except ValueError as e:
    check("沒給 model_id 拋 ValueError", True, str(e))
    check("錯誤訊息是 MODEL_REQUIRED", str(e) == "MODEL_REQUIRED", str(e))

print("── ② openai_compat._resolve_model()：給了就原樣放行（不做任何過濾，含 :free/:batch）────")
explicit = openai_compat._resolve_model("deepseek/deepseek-v4-pro:free")
check("使用者自己選 :free 原樣放行", explicit == "deepseek/deepseek-v4-pro:free", explicit)
explicit2 = openai_compat._resolve_model("openai/gpt-5.6-terra:batch")
check("使用者自己選 :batch 也原樣放行（伺服器不做任何隱性過濾/選型，選錯是使用者的事）",
      explicit2 == "openai/gpt-5.6-terra:batch", explicit2)

print("── ③ 端到端：prepare_* 路由沒帶 model → 400 MODEL_REQUIRED（不是 500）────")
c = login()
tok = csrf_of(c)
r = c.post("/ai-demo/api/prepare_or_translate",
           json={"text": "dharmakṣetre kurukṣetre", "target_lang": "en"},
           headers={"X-CSRF-Token": tok})
check("/ai-demo/api/prepare_or_translate 沒帶 model → 400", r.status_code == 400, r.status_code)
check("body.error == MODEL_REQUIRED", (r.get_json() or {}).get("error") == "MODEL_REQUIRED", r.get_json())

r2 = c.post("/ai-demo/api/prepare_or_translate",
            json={"text": "dharmakṣetre kurukṣetre", "target_lang": "en",
                  "model": "deepseek/deepseek-v4-pro"},
            headers={"X-CSRF-Token": tok})
check("同一路由帶了 model → 200（確認 400 分支不是誤傷正常請求）", r2.status_code == 200, r2.status_code)

print("── ③b 其餘三個 prepare_* 呼叫端也要接住 ValueError（260811 新加的 try/except）────")
# /ai-demo/api/discuss/prepare：verse 模式，不帶 model。
r = c.post("/ai-demo/api/discuss/prepare",
           json={"book": "Nala", "i": 0, "message": "what does this mean?", "ui": "en"},
           headers={"X-CSRF-Token": tok})
check("/ai-demo/api/discuss/prepare 沒帶 model → 400 MODEL_REQUIRED",
      r.status_code == 400 and (r.get_json() or {}).get("error") == "MODEL_REQUIRED", (r.status_code, r.get_json()))

# /api/ai-actions/<id>/prepare：一個沒綁定 engine_spec 的自訂動作，不帶 model。
r = c.post("/api/ai-actions", json={"name": "測試動作", "prompt_text": "分析這句話"},
           headers={"X-CSRF-Token": tok})
check("建自訂動作 → 200", r.status_code == 200, r.status_code)
action_id = r.get_json()["id"]
r = c.post(f"/api/ai-actions/{action_id}/prepare",
           json={"book": "Nala", "i": 0, "ui": "en"},
           headers={"X-CSRF-Token": tok})
check("/api/ai-actions/<id>/prepare（動作無 engine_spec，也沒帶 model）→ 400 MODEL_REQUIRED",
      r.status_code == 400 and (r.get_json() or {}).get("error") == "MODEL_REQUIRED", (r.status_code, r.get_json()))

print("── ④ /ai-demo/api/models：完整清單濾掉 :batch，保留 :free（跟 _resolve_model 刪除無關，未變）────")
r3 = c.get("/ai-demo/api/models", headers={"Accept": "application/json"})
check("/ai-demo/api/models → 200", r3.status_code == 200, r3.status_code)
ids = [m["id"] for m in r3.get_json()["models"]]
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
