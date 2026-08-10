# -*- coding: utf-8 -*-
"""階段2：拿階段1 抓回來的**真實**截斷回應，餵進實際出貨的程式碼，一路驗到資料庫。

三條紀律：
  · 截斷訊號本身不是我編的——real_*.json 是階段1 對真 API 打出來的原始回應
    （Gemini finishReason='MAX_TOKENS' / OpenRouter finish_reason='length'）。
  · 只 stub 傳輸層（urlopen），不 stub 被測的判斷邏輯。
  · 資料庫用臨時目錄（KOSA_DB env），**絕不寫進本機真的 discussions.db**。

260810：Task 1.1 刪除了站方 Gemini AI 整合（site:gemini／own:gemini 兩條路徑，
見 app/retired.py）。260811：進一步刪除了 F3 範圍摘要骨架（generate_chapter_
digest／get_or_generate_digest／llm_chat._generate／app/gemini_client.py 整個
檔案），這是 _generate() 在 260810 那輪唯一的存活呼叫端，所以這次沒有半吊子
保留——gemini_client.py 已不存在。本檔案原本透過這些函式間接驗證的截斷偵測，
現在改為直接驗 llm_chat.mark_truncated()／TRUNCATION_SENTINEL 這兩個真正還在
用（伺服器端 commit 標記用）的判斷邏輯，以及跨語言哨兵一致性（第 5 節）——
這些才是截斷偵測目前唯一還有活呼叫端的部分。
"""
import json, os, pathlib, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")

_TMP = tempfile.mkdtemp(prefix="kosa_trunc_test_")
os.environ["KOSA_DB"] = str(pathlib.Path(_TMP) / "kosa.db")   # 隔離資料庫，先於 import
os.environ.setdefault("KOSA_SECRET", "test-secret")
sys.path.insert(0, str(SITE))

from app import llm_chat, discussions  # noqa: E402

REAL_OR_TRUNC = json.loads((SP / "fixtures" / "real_openrouter_truncated.json").read_text())

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


def section(t):
    print(f"\n── {t} " + "─" * max(0, 58 - len(t)))


# 260811：原本的「1. gemini_is_truncated 對真實 payload」與「2. llm_chat._generate」
# 兩節已刪除——app/gemini_client.py 整檔連同 llm_chat._generate()／
# generate_chapter_digest() 一起退役（見本檔案開頭說明），沒有任何存活呼叫端可測。
section("2. mark_truncated（伺服器端 commit 標記，唯一還活著的判斷邏輯）")
check("回傳文字帶截斷警告", llm_chat.TRUNCATION_SENTINEL in llm_chat.mark_truncated("x"))
check("mark_truncated 不重複疊加",
      llm_chat.mark_truncated(llm_chat.mark_truncated("x")).count(llm_chat.TRUNCATION_SENTINEL) == 1)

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
