# -*- coding: utf-8 -*-
"""階段2：拿階段1 抓回來的**真實**截斷回應，餵進實際出貨的程式碼，一路驗到資料庫。

三條紀律：
  · 截斷訊號本身不是我編的——real_*.json 是階段1 對真 API 打出來的原始回應
    （Gemini finishReason='MAX_TOKENS' / OpenRouter finish_reason='length'）。
  · 只 stub 傳輸層（urlopen），不 stub 被測的判斷邏輯。
  · 資料庫用臨時目錄（KOSA_DB env），**絕不寫進本機真的 discussions.db**。

為什麼 translate() 用 stub 傳輸而不是打真的 Vertex：Vertex 是計費通道，用戶對
Google 計費有明確紅線（~/.claude/CLAUDE.md「零計費✅，Vertex/付費❌」）。回應
形狀與 finishReason 欄位跟免費層完全相同（同一個 generateContent 契約），所以
用免費層抓到的真實 MAX_TOKENS payload 回放，驗的是同一段判斷程式碼。這一點在
報告裡如實標註，不宣稱它是 live Vertex 測試。
"""
import io, json, os, pathlib, sys, tempfile, traceback

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")

_TMP = tempfile.mkdtemp(prefix="kosa_trunc_test_")
os.environ["KOSA_DB"] = str(pathlib.Path(_TMP) / "kosa.db")   # 隔離資料庫，先於 import
os.environ.setdefault("KOSA_SECRET", "test-secret")
sys.path.insert(0, str(SITE))

from app import gemini_client, llm_chat, discussions  # noqa: E402

REAL_TRUNC = json.loads((SP / "fixtures" / "real_gemini_truncated.json").read_text())
REAL_OK = json.loads((SP / "fixtures" / "real_gemini_complete.json").read_text())
REAL_OR_TRUNC = json.loads((SP / "fixtures" / "real_openrouter_truncated.json").read_text())

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


class _FakeResp(io.BytesIO):
    """夠像 urlopen 回傳物件的最小替身（支援 with / .read()）。"""
    def __enter__(self): return self
    def __exit__(self, *a): return False


def stub_urlopen(payload):
    def _f(req, timeout=None):
        return _FakeResp(json.dumps(payload).encode())
    return _f


def section(t):
    print(f"\n── {t} " + "─" * max(0, 58 - len(t)))


# ══ 1. 純判斷函式（真 payload）════════════════════════════════════════════
section("1. gemini_is_truncated 對真實 payload")
print(f"  （真實 finishReason：截斷={gemini_client.gemini_finish_reason(REAL_TRUNC)!r} "
      f"／正常={gemini_client.gemini_finish_reason(REAL_OK)!r}）")
check("真截斷 payload → True", gemini_client.gemini_is_truncated(REAL_TRUNC) is True)
check("真正常 payload → False", gemini_client.gemini_is_truncated(REAL_OK) is False)
check("finishReason 缺席 → False（不誤報）", gemini_client.gemini_is_truncated({"candidates": [{}]}) is False)
check("空 payload → False（不誤報）", gemini_client.gemini_is_truncated({}) is False)
check("SAFETY 不算截斷", gemini_client.gemini_is_truncated({"candidates": [{"finishReason": "SAFETY"}]}) is False)

# ══ 2. llm_chat._generate：討論／圓桌／自訂動作的共同心臟 ══════════════════
section("2. llm_chat._generate（討論路徑：標記後保留）")
import urllib.request  # noqa: E402
_orig = urllib.request.urlopen
try:
    urllib.request.urlopen = stub_urlopen(REAL_TRUNC)
    llm_chat._key = lambda: "stub"
    gemini_client._vertex_token = lambda: "stub"
    text, truncated = llm_chat._generate("sys", [{"role": "user", "parts": [{"text": "q"}]}],
                                          max_output_tokens=16)
    check("回傳 truncated=True", truncated is True)
    check("正文帶截斷警告", llm_chat.TRUNCATION_SENTINEL in text)
    check("原始內容沒被丟掉", len(text) > len(llm_chat.TRUNCATION_NOTICE))
    print(f"        存進 DB 的樣子：…{text[-120:]!r}")

    urllib.request.urlopen = stub_urlopen(REAL_OK)
    text2, truncated2 = llm_chat._generate("sys", [{"role": "user", "parts": [{"text": "q"}]}])
    check("正常回應 truncated=False", truncated2 is False)
    check("正常回應不被加警告", llm_chat.TRUNCATION_SENTINEL not in text2)

    check("mark_truncated 不重複疊加",
          llm_chat.mark_truncated(llm_chat.mark_truncated("x")).count(llm_chat.TRUNCATION_SENTINEL) == 1)

    # ══ 3. gemini_client.translate：共享快取路徑 → 拒收 ══════════════════
    section("3. gemini_client.translate（共享 ai_cache 路徑：拒收）")
    urllib.request.urlopen = stub_urlopen(REAL_TRUNC)
    try:
        gemini_client.translate("rājā gacchati", "en")
        check("截斷時拋 TruncatedReply", False, "沒有拋錯——半句譯文會進共享快取")
    except gemini_client.TruncatedReply as e:
        check("截斷時拋 TruncatedReply", True, str(e)[:70])
        check("TruncatedReply 是 RuntimeError 子類（既有 except 接得住）",
              isinstance(e, RuntimeError))
        check("殘文保留在例外上供排查", bool(e.partial_text))
    urllib.request.urlopen = stub_urlopen(REAL_OK)
    check("正常回應照舊回字串", isinstance(gemini_client.translate("rājā", "en"), str))
finally:
    urllib.request.urlopen = _orig

# ══ 4. 端到端：真的存進資料庫之後長什麼樣 ════════════════════════════════
section("4. 端到端 → discussions.db（隔離的臨時庫）")
print(f"  測試資料庫：{discussions.DB_PATH}")
discussions.init_db()
conn = discussions.get_conn()
cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
check("遷移建出 truncated 欄位", "truncated" in cols)

tid = discussions.create_thread(conn, 1, "Nala", 0, "test")
marked = llm_chat.mark_truncated("The compound rājaputra is a tatpuruṣa, and the")
discussions.add_message(conn, tid, "assistant", marked, engine="gemini_flash_lite", truncated=True)
discussions.add_message(conn, tid, "assistant", "A complete answer.", engine="gemini_flash_lite")
rows = conn.execute("SELECT content, truncated FROM messages WHERE thread_id=? ORDER BY id",
                    (tid,)).fetchall()
check("截斷訊息 truncated=1", rows[0]["truncated"] == 1)
check("完整訊息 truncated=0", rows[1]["truncated"] == 0)
check("截斷訊息正文永久帶著警告", llm_chat.TRUNCATION_SENTINEL in rows[0]["content"])
conn.close()

# 遷移冪等性——線上是真的資料庫，跑第二次不能炸
discussions.init_db()
discussions.init_db()
check("init_db 重複執行不炸（遷移冪等）", True)

# ══ 5. 跨語言哨兵一致性（伺服器反查靠它）═══════════════════════════════
section("5. byok.js 哨兵 vs llm_chat.TRUNCATION_SENTINEL")
js = (SITE / "static/reader/byok.js").read_text(encoding="utf-8")
import re  # noqa: E402
m = re.search(r"var KOSA_TRUNC_SENTINEL = '([^']*)'", js)
check("byok.js 有哨兵常量", bool(m))
if m:
    check("兩邊逐字一致（否則伺服器反查失效）",
          m.group(1) == llm_chat.TRUNCATION_SENTINEL,
          f"js={m.group(1)!r}")

# ══ 6. OpenRouter 真實截斷回應的欄位（給 JS 測試用，這裡先確認抓對了）═════
section("6. OpenRouter 真實回應欄位")
ch = REAL_OR_TRUNC["choices"][0]
check("真實 finish_reason == 'length'", ch.get("finish_reason") == "length",
      f"native={ch.get('native_finish_reason')!r}")

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
