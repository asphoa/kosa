# -*- coding: utf-8 -*-
"""Typhoon（泰國本土 LLM，opentyphoon.ai）薄封裝——只做一件事：把一段英文（通常是
MITRA 梵→英的輸出，或書本身就有的英譯）轉成道地的泰語。

260804 為 KOSA Reading Library 加泰語翻譯功能而建。API 呼叫方式沿用
~/Claude/Spoken Sanskrit/_work/translate_typhoon_check.py 已驗證過的寫法
（urllib + Bearer token；金鑰：環境變數 TYPHOON_API_KEY，macOS 開發機退而讀鑰匙圈
llm-typhoon）。呼叫端（views_ai_demo.py）自己負責走 ai_cache 快取，這裡不做快取。
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

BASE_URL = "https://api.opentyphoon.ai/v1/chat/completions"
MODEL = "typhoon-v2.5-30b-a3b-instruct"

SYSTEM_PROMPT = (
    "คุณเป็นนักแปลมืออาชีพที่แปลข้อความภาษาอังกฤษ (ซึ่งแปลถอดความมาจากคัมภีร์ภาษาสันสกฤต/บาลี) "
    "ให้เป็นภาษาไทยที่อ่านลื่น เป็นธรรมชาติ ไม่ใช่การแปลคำต่อคำแบบแข็งกระด้าง "
    "ตอบกลับเฉพาะคำแปลภาษาไทยเท่านั้น ห้ามใส่คำอธิบายเพิ่มเติม ห้ามใส่ข้อความภาษาอังกฤษต้นฉบับซ้ำ "
    "ห้ามใช้ markdown หรือเครื่องหมายคำพูดครอบคำแปล"
)


def _keychain(service: str) -> str:
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", f"llm-{service}", "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"鑰匙圈裡沒有 llm-{service}（exit {r.returncode}）")
    return r.stdout.strip()


def _key() -> str:
    k = os.environ.get("TYPHOON_API_KEY")
    if k:
        return k
    if sys.platform == "darwin":
        return _keychain("typhoon")
    raise RuntimeError("TYPHOON_API_KEY 未設定，且非 macOS 無鑰匙圈可讀")


def translate_to_thai(english_text: str, timeout: int = 60) -> str:
    """英文 → 泰語。失敗時拋出例外，由呼叫端統一轉成 502 回應。"""
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": english_text},
        ],
        "temperature": 0.3,
        "max_tokens": 2000,
    }).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL, data=body,
        headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from e
    return out["choices"][0]["message"]["content"].strip()
