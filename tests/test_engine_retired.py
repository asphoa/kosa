# -*- coding: utf-8 -*-
"""260810 Task 1.1／1.4：驗證 Gemini AI 整合（站方 site:gemini／用戶自帶
own:gemini）退役後的兩件事：

  1. 每一個被改成 410 stub 的路由，實際打下去真的回 410，且 body 帶
     {"error": "ENGINE_RETIRED"}（app/retired.py 統一格式）。
  2. app/views_roundtable.py 的 _engine_spec_ok() 白名單拒絕 'site:gemini'／
     'own:gemini' 這兩個已退役的 engine_spec（新席位不能再選它們；歷史圓桌
     裡的舊席位不受這道白名單影響，是另一個層面的事，這裡不測）。

資料庫用臨時目錄，不碰本機真的 kosa.db / discussions.db（跟本檔案其他
test_*.py 同一套慣例：先設 KOSA_DB 環境變數再 import app）。"""
import os, pathlib, re, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_engine_retired_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_SECRET_KEY"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"
os.environ["KOSA_CREATOR"] = "asphodelus"
sys.path.insert(0, str(SITE))

from app import create_app, db, auth  # noqa: E402
from app.views_roundtable import _engine_spec_ok  # noqa: E402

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


client = login()
tok = csrf_of(client)
HEADERS = {"X-CSRF-Token": tok}

# ── ① 每一個 410 stub 路由 ──────────────────────────────────────────────
# id 值（thread_id=1／action_id=1）刻意不對應任何真實存在的資料列——這批路由
# 的函式本體已經整條換成 `return retired.gone(...)`，在碰資料庫之前就回應，
# 不存在的 id 不影響這個測試要驗的事（見各自 views_*.py 的改動）。
ROUTES = [
    ("views_discuss.api_discuss", "/ai-demo/api/discuss",
     {"book": "Nala", "i": 0, "message": "hi", "ui": "en"}),
    ("views_discuss.api_discuss_prepare_own", "/ai-demo/api/discuss/prepare_own",
     {"book": "Nala", "i": 0, "message": "hi"}),
    ("views_roundtable.api_call", "/ai-demo/api/roundtable/1/call",
     {"participant_id": 1, "message": "hi"}),
    ("views_roundtable.api_prepare_own", "/ai-demo/api/roundtable/1/prepare_own",
     {"participant_id": 1, "message": "hi"}),
    ("views_actions.run_action", "/api/ai-actions/1/run",
     {"book": "Nala", "i": 0}),
    ("views_actions.prepare_own_action", "/api/ai-actions/1/prepare_own",
     {"book": "Nala", "i": 0}),
    ("views_ai_demo.api_translate_gemini", "/ai-demo/api/translate_gemini",
     {"text": "dharma", "target_lang": "en"}),
    ("views_ai_demo.api_prepare_own_translate", "/ai-demo/api/prepare_own_translate",
     {"text": "dharma", "target_lang": "en"}),
    ("views_ai_demo.api_prepare_own_tts", "/ai-demo/api/prepare_own_tts",
     {"text": "dharma"}),
]

for label, url, payload in ROUTES:
    r = client.post(url, json=payload, headers=HEADERS)
    check(f"{label} → 410", r.status_code == 410, r.status_code)
    body = r.get_json() or {}
    check(f"{label} body.error == ENGINE_RETIRED", body.get("error") == "ENGINE_RETIRED", body)
    check(f"{label} body 帶 message", bool(body.get("message")), body)

# ── ② _engine_spec_ok 白名單拒絕已退役的兩個 spec ──────────────────────
check("_engine_spec_ok('site:gemini') → False", _engine_spec_ok("site:gemini") is False)
check("_engine_spec_ok('own:gemini') → False", _engine_spec_ok("own:gemini") is False)
check("_engine_spec_ok('or:deepseek/deepseek-v4') → True（OpenRouter 仍可用）",
      _engine_spec_ok("or:deepseek/deepseek-v4") is True)

# 端到端再核一次：建圓桌時帶已退役的 engine_spec 應該被 400 擋下，不是靜默放行。
r = client.post("/ai-demo/api/roundtable",
                 json={"book": "Nala", "i": 0, "participants": [{"engine_spec": "site:gemini"}]},
                 headers=HEADERS)
check("建圓桌時帶 site:gemini 席位 → 400", r.status_code == 400, r.status_code)
r = client.post("/ai-demo/api/roundtable",
                 json={"book": "Nala", "i": 0, "participants": [{"engine_spec": "own:gemini"}]},
                 headers=HEADERS)
check("建圓桌時帶 own:gemini 席位 → 400", r.status_code == 400, r.status_code)

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
