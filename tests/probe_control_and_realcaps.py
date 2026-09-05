# -*- coding: utf-8 -*-
"""階段1b：(a) 抓一份**真的正常結束**的回應當對照組（上一輪兩個對照組都意外
也被截斷了——問題問得太大，2000 token 一樣不夠）；(b) 用一個**普通學生會問的
問題**打本站真實的上限（圓桌500／討論1000／自訂動作800），量一下這個 bug 到底
是理論風險還是天天在發生。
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
URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
       f"gemini-flash-lite-latest:generateContent?key={GKEY}")

SHORT_ASK = "In one short sentence: what does the Sanskrit word 'dharma' literally mean?"
# 本站 system prompt 就叫模型「首答控制在 200 字以內」，所以這是一個守規矩的、
# 完全典型的提問，不是刻意刁難。
NORMAL_ASK = ("In this verse, why is 'rājā' in the nominative and how does it "
              "relate to the participle? Please explain the compound too.")


def call(ask, max_out, sysmsg="You are a Sanskrit tutor. Keep your first answer under 200 words."):
    body = {"system_instruction": {"parts": [{"text": sysmsg}]},
            "contents": [{"role": "user", "parts": [{"text": ask}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_out}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        out = json.loads(r.read().decode())
    cand = (out.get("candidates") or [{}])[0]
    fr = cand.get("finishReason")
    txt = ""
    try:
        txt = cand["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        pass
    used = (out.get("usageMetadata") or {}).get("candidatesTokenCount")
    return out, fr, txt, used


if __name__ == "__main__":
    print("(a) 對照組：短問題 + 寬上限，應該正常結束")
    out, fr, txt, used = call(SHORT_ASK, 2000)
    print(f"    finishReason={fr!r}  candidatesTokenCount={used}  文字尾: …{txt.strip()[-60:]!r}")
    (SP / "real_gemini_complete.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

    print("\n(b) 本站真實上限，配一個普通的語法提問：")
    for label, cap in [("圓桌 generate_roundtable", 500),
                       ("自訂動作 chat_custom", 1200),
                       ("討論 chat/chat_scope", 1000),
                       ("翻譯 translate", 2000)]:
        out, fr, txt, used = call(NORMAL_ASK, cap)
        flag = "← 截斷！" if fr == "MAX_TOKENS" else ""
        print(f"    {label:28s} maxOutputTokens={cap:5d} → finishReason={fr!r:12s} "
              f"用了 {used} token  {flag}")
        if fr == "MAX_TOKENS":
            print(f"        存進資料庫的會是這樣結尾：…{txt.strip()[-70:]!r}")
