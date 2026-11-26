# -*- coding: utf-8 -*-
"""260810：退役端點的統一 410 回應——Gemini 整條 AI 引擎（站方 site:gemini／
用戶自帶 own:gemini）已刪除，站方金鑰已吊銷。保留 URL/路由本身（不整條拔掉），
只把處理函式的內容換成這個，讓舊前端／書籤／第三方呼叫端拿到一個明確的、
可解析的錯誤，而不是 404（看起來像路由本身消失）或更糟的 500。"""
from flask import jsonify


def gone(feature: str):
    return jsonify({"error": "ENGINE_RETIRED",
                    "message": f"{feature} has been retired. Connect your own "
                               f"OpenRouter key in Preferences."}), 410
