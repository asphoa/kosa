# -*- coding: utf-8 -*-
"""階段3：真正的端到端——用 Flask test client 打**實際的路由**
POST /ai-demo/api/discuss，網路層回一份真實的截斷回應，然後直接開資料庫看
那一行到底存成什麼樣。這是「不只憑讀代碼判斷」的那一步：前面兩階段驗的是
函式，這一階段驗的是「學生按下送出之後，資料庫裡真的留下了什麼」。

同時跑一次**反事實對照**：把偵測關掉（模擬修復前的程式碼），確認同一份回應
在修復前確實會被靜默存成一則看起來正常的完整回覆——證明這個 bug 真的存在、
且這次改動真的是它的解，而不是在修一個不會發生的事。

資料庫用臨時目錄，不碰本機真的 kosa.db / discussions.db。
"""
import io, json, os, pathlib, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="kosa_route_e2e_"))
os.environ["KOSA_DB"] = str(_TMP / "kosa.db")
os.environ["KOSA_SECRET"] = "test-secret"
os.environ["KOSA_ALLOW_DB_INIT"] = "1"   # 臨時空庫，本站對此有一道刻意的防呆
sys.path.insert(0, str(SITE))

import urllib.request  # noqa: E402
from app import create_app, db, discussions, llm_chat, gemini_client  # noqa: E402

REAL_TRUNC = json.loads((SP / "fixtures" / "real_gemini_truncated.json").read_text())

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


class _FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


urllib.request.urlopen = lambda req, timeout=None: _FakeResp(json.dumps(REAL_TRUNC).encode())
llm_chat._key = lambda: "stub"

app = create_app()
app.config["TESTING"] = True

# 建一個測試帳號
conn = db.get_db()
with conn:                      # ⚠ create_user 自己不 commit，少了這層新連接看不到
    uid = db.create_user(conn, "trunctest", "pw-not-used-x9", email="t@example.com")
row = db.get_user_by_id(conn, uid)
epoch = row["session_epoch"]
print(f"  測試用戶 id={uid} is_active={row['is_active']} session_epoch={epoch}")
conn.close()

client = app.test_client()
with client.session_transaction() as s:
    s["uid"] = uid
    s["epoch"] = epoch
    s["_csrf_token"] = "tok"          # 名稱若不同，下方會自動改用實際 key


def _post(payload):
    """帶上 CSRF token（session 裡那份的 key 用實際的），Origin 設成本站。"""
    from app import csrf as csrf_mod
    key = getattr(csrf_mod, "_SESSION_KEY", "_csrf_token")
    with client.session_transaction() as s:
        s[key] = "tok"
    return client.post("/ai-demo/api/discuss",
                       json=payload,
                       headers={csrf_mod.HEADER_NAME: "tok", "Origin": "http://localhost"})


print("\n── 修復後：真實截斷回應走完整路由 ────────────────────────")
r = _post({"book": "Nala", "i": 0, "message": "explain the sandhi here", "ui": "en"})
print(f"  HTTP {r.status_code}")
body = r.get_json() or {}
check("路由回傳 200", r.status_code == 200, json.dumps(body, ensure_ascii=False)[:120])
check("回應帶 truncated=true", body.get("truncated") is True)
check("回應正文帶警告", llm_chat.TRUNCATION_SENTINEL in (body.get("reply") or ""))

tid = body.get("thread_id")
dconn = discussions.get_conn()
rows = dconn.execute(
    "SELECT role, content, truncated FROM messages WHERE thread_id=? ORDER BY id", (tid,)
).fetchall()
ai = [x for x in rows if x["role"] == "assistant"]
check("資料庫裡確實有 AI 訊息", len(ai) == 1)
if ai:
    check("資料庫 truncated 欄位 = 1", ai[0]["truncated"] == 1)
    check("資料庫正文帶警告", llm_chat.TRUNCATION_SENTINEL in ai[0]["content"])
    print(f"        DB 內容尾巴：…{ai[0]['content'][-95:]!r}")

# 重載線程（前端 dLoadThread 走的那條）也要看得見
r2 = client.get(f"/ai-demo/api/discuss/thread/{tid}")
msgs = (r2.get_json() or {}).get("messages", [])
ai2 = [m for m in msgs if m["role"] == "assistant"]
check("重載線程 API 帶回 truncated=true", bool(ai2) and ai2[0].get("truncated") is True)
dconn.close()

print("\n── 反事實對照：把偵測關掉（＝修復前的程式碼）────────────")
_saved = gemini_client.gemini_is_truncated
gemini_client.gemini_is_truncated = lambda payload: False   # 模擬「成功分支不看 finishReason」
r3 = _post({"book": "Nala", "i": 1, "message": "same question again", "ui": "en"})
b3 = r3.get_json() or {}
tid3 = b3.get("thread_id")
dconn = discussions.get_conn()
ai3 = [x for x in dconn.execute(
    "SELECT content, truncated FROM messages WHERE thread_id=? AND role='assistant'", (tid3,))]
gemini_client.gemini_is_truncated = _saved
check("修復前：同一份截斷回應被存成 truncated=0",
      bool(ai3) and ai3[0]["truncated"] == 0, "← 這就是原本的 bug")
check("修復前：正文沒有任何警告",
      bool(ai3) and llm_chat.TRUNCATION_SENTINEL not in ai3[0]["content"])
if ai3:
    print(f"        修復前存進去的樣子：…{ai3[0]['content'][-95:]!r}")
    print("        （看起來就是一則正常回覆——這正是「靜默」的意思）")
dconn.close()

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
print(f"（測試資料庫在 {_TMP}，未觸碰本機真的 data/）")
sys.exit(1 if FAIL else 0)
