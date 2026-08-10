# -*- coding: utf-8 -*-
"""260808：prepare_own_discuss_request_scope() 曾對 llm_chat.build_scope_system_prompt()
多傳一個 has_digest 位置參數（CP8 摘要線尚未接線，該參數是提早寫下的半成品），
導致 own:gemini 金鑰路徑對章/整書/跨書線程一律 500，逐頌線程不受影響。這支測試
直接呼叫兩個 prepare_*_scope 姊妹函式（OpenRouter 版＋own:gemini 版）——純參數量
錯誤，任何一次真實呼叫就會炸，讀代碼看不出來（兩邊簽名分散在兩個檔案）。
"""
import os, pathlib, sys, tempfile

SP = pathlib.Path(__file__).resolve().parent
SITE = pathlib.Path("/Users/asphodelus/Claude/kosa-site")

_TMP = tempfile.mkdtemp(prefix="kosa_scope_arity_test_")
os.environ["KOSA_DB"] = str(pathlib.Path(_TMP) / "kosa.db")
os.environ.setdefault("KOSA_SECRET", "test-secret")
sys.path.insert(0, str(SITE))

from app import gemini_byok, openai_compat  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else '!! FAIL'}  {name}" + (f"   [{detail}]" if detail else ""))


HISTORY = [{"role": "user", "content": "what does this chapter mean?"}]

# ══ openai_compat（OpenRouter BYOK 路徑）══════════════════════════════════
try:
    spec = openai_compat.prepare_discuss_request_scope(
        HISTORY, "ctx block", "en", True, False, model_id="deepseek/deepseek-v4")
    check("openai_compat.prepare_discuss_request_scope 正常呼叫不炸", True)
    check("回傳含 messages", "messages" in spec.get("body", {}), str(spec)[:120])
except TypeError as e:
    check("openai_compat.prepare_discuss_request_scope 正常呼叫不炸", False, str(e))

# ══ gemini_byok（own:gemini BYOK 路徑，260808 這支就是修這裡）════════════
try:
    spec = gemini_byok.prepare_own_discuss_request_scope(
        HISTORY, "ctx block", "en", True, False)
    check("gemini_byok.prepare_own_discuss_request_scope 正常呼叫不炸", True)
    check("回傳含 system_instruction", "system_instruction" in spec.get("body", {}), str(spec)[:120])
except TypeError as e:
    check("gemini_byok.prepare_own_discuss_request_scope 正常呼叫不炸", False, str(e))

print("\n" + "=" * 66)
print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
if FAIL:
    print("失敗項：" + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
