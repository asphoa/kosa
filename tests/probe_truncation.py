# -*- coding: utf-8 -*-
"""階段1：對真實 API 發出 max_tokens 極小的請求，抓回**真的被截斷**的原始回應。

刻意不手寫 fixture：這次要驗的正是「截斷長什麼樣」，如果連那個訊號都是我自己
編的，測試就只是在驗證我對 API 的想像，不是驗證修復。抓回來的原始 JSON 落盤，
階段2 再拿它餵進實際出貨的偵測程式碼。

零計費紀律：Gemini 走 AI Studio 免費層端點（generativelanguage.googleapis.com），
不打 Vertex（計費）。OpenRouter 優先挑 :free 模型。
"""
import json, os, pathlib, subprocess, sys, urllib.request, urllib.error

SP = pathlib.Path(__file__).resolve().parent / "fixtures"


def _keychain(service: str) -> str:
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", f"llm-{service}", "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"鑰匙圈裡沒有 llm-{service}（exit {r.returncode}）")
    return r.stdout.strip()


def _load_key(env_name: str, service: str) -> str:
    k = os.environ.get(env_name)
    if k:
        return k
    if sys.platform == "darwin":
        return _keychain(service)
    raise RuntimeError(f"{env_name} 未設定，且非 macOS 無鑰匙圈可讀")


GKEY = _load_key("GEMINI_API_KEY", "gemini-transcribe")
ORKEY = _load_key("OPENROUTER_API_KEY", "openrouter-crossverify")

# 逼模型非講很多不可的題目 —— 這樣小上限一定會撞到
LONG_ASK = ("Explain in exhaustive detail, with many examples, the full system of "
            "Sanskrit sandhi rules, covering vowel sandhi, visarga sandhi and "
            "consonant sandhi. Be thorough and long.")


def post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, {"_raw_error": e.read().decode("utf-8", "replace")[:600]}


def gemini(max_out, tag):
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"gemini-flash-lite-latest:generateContent?key={GKEY}")
    body = {
        "system_instruction": {"parts": [{"text": "You are a Sanskrit tutor."}]},
        "contents": [{"role": "user", "parts": [{"text": LONG_ASK}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_out},
    }
    st, out = post(url, body, {"Content-Type": "application/json"})
    fr = (out.get("candidates") or [{}])[0].get("finishReason") if isinstance(out, dict) else None
    print(f"  [gemini {tag}] HTTP {st}  maxOutputTokens={max_out}  finishReason={fr!r}")
    (SP / f"real_gemini_{tag}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def openrouter(max_tok, tag, model):
    body = {"model": model,
            "messages": [{"role": "system", "content": "You are a Sanskrit tutor."},
                         {"role": "user", "content": LONG_ASK}],
            "temperature": 0.4, "max_tokens": max_tok}
    st, out = post("https://openrouter.ai/api/v1/chat/completions", body,
                   {"Content-Type": "application/json", "Authorization": "Bearer " + ORKEY})
    ch = (out.get("choices") or [{}])[0] if isinstance(out, dict) else {}
    print(f"  [openrouter {tag}] HTTP {st}  model={model}  max_tokens={max_tok}  "
          f"finish_reason={ch.get('finish_reason')!r}  native={ch.get('native_finish_reason')!r}")
    (SP / f"real_openrouter_{tag}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def pick_free_model():
    """挑一個 :free 模型，避免為了測試花錢。挑不到就回 None，由呼叫端決定。"""
    req = urllib.request.Request("https://openrouter.ai/api/v1/models",
                                 headers={"Authorization": "Bearer " + ORKEY})
    with urllib.request.urlopen(req, timeout=60) as r:
        models = json.loads(r.read().decode()).get("data", [])
    free = [m["id"] for m in models if m["id"].endswith(":free")]
    for pref in ("deepseek", "google", "meta-llama", "qwen"):
        for mid in sorted(free):
            if mid.startswith(pref):
                return mid
    return free[0] if free else None


if __name__ == "__main__":
    print("→ Gemini 原生（AI Studio 免費層，零計費）")
    gemini(16, "truncated")      # 一定撞上限
    gemini(2000, "complete")     # 對照組：不該被判成截斷
    fm = pick_free_model()
    print(f"→ OpenRouter（選中免費模型：{fm}）")
    if fm:
        openrouter(16, "truncated", fm)
        openrouter(2000, "complete", fm)
    else:
        print("  找不到 :free 模型，跳過（不為測試花錢）")
