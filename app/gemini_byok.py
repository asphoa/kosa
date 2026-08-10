# -*- coding: utf-8 -*-
"""「用戶自帶 Gemini 免費層金鑰」路徑的請求組裝層（260805c）。

背景：大部分用戶是學生，多半已經有 Google 帳號自帶的 Gemini API 免費額度
（aistudio.google.com/apikey 手動申請，非 Vertex/計費 GCP）——比 OpenRouter
BYOK 門檻更低（不用先去買/儲值），該當新用戶的首推路徑，OpenRouter 留給
「想用其他模型／願意付費」的進階用戶。站方共用免費額度仍保留當最後備援。

跟 openai_compat.py 的關係：同一份安全紀律（伺服器不碰金鑰明文，只組裝請求
規格），但目標 transport 不同——這裡是 Gemini 原生 generateContent 形狀
（system_instruction + contents，見 gemini_client.py），不是 OpenAI 相容
chat/completions 形狀。兩邊各自組裝，但共用同一批 prompt 組裝邏輯：
gemini_client.build_translate_prompt / llm_chat.build_system_prompt /
llm_chat.openai_to_gemini_contents / openai_compat.build_action_prompt——
四個函式全部是 transport-agnostic 的純函式，這裡不重寫，只是換一種方式包裝。

模型：固定用站方同一顆 gemini_client.MODEL（gemini-flash-lite-latest）。
不開放用戶選別的 Gemini 模型——這輪目標是「把免費額度換成用戶自己的」，不是
「模型市集」，後者 OpenRouter BYOK 已經有（前端可選 google/gemini-* via OR）。
"""
from . import gemini_client, llm_chat, openai_compat

# 一定要用 AISTUDIO_GENERATE_URL，不是 VERTEX_GENERATE_URL：這裡帶的是學生自己
# 的免費層金鑰（byok.js ?key= 帶上去），永遠沒有路徑能認證站方的 Vertex 項目。
GENERATE_URL = gemini_client.AISTUDIO_GENERATE_URL


def prepare_own_translate_request(text: str, target_lang: str, context: str = "") -> dict:
    system_prompt, user_content = gemini_client.build_translate_prompt(text, target_lang, context)
    return {
        "url": GENERATE_URL,
        "model": gemini_client.MODEL,
        "body": {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_content}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 2000},
        },
    }


def prepare_own_discuss_request(history: list, context_block: str, ui_lang: str = "en") -> dict:
    """history：[{role:'user'|'assistant', content}, ...]，呼叫端已截斷過
    （同 prepare_discuss_request 的約定）。"""
    system_prompt = llm_chat.build_system_prompt(context_block, ui_lang)
    contents = llm_chat.openai_to_gemini_contents(history)
    return {
        "url": GENERATE_URL,
        "model": gemini_client.MODEL,
        "body": {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1000},
        },
    }


def prepare_own_discuss_request_scope(history: list, context_block: str, ui_lang: str,
                                       has_gold: bool, has_source: bool, has_digest: bool = False) -> dict:
    """260806c CP4-2／CP8-3：範圍版姊妹函式，跟 openai_compat.prepare_discuss_request_scope
    同一份 system prompt 邏輯，只是包成 Gemini 形狀。verse 線程繼續走
    prepare_own_discuss_request，不共用。"""
    system_prompt = llm_chat.build_scope_system_prompt(context_block, ui_lang, has_gold, has_source, has_digest)
    contents = llm_chat.openai_to_gemini_contents(history)
    return {
        "url": GENERATE_URL,
        "model": gemini_client.MODEL,
        "body": {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1000},
        },
    }


def prepare_own_action_request(action: dict, text: str, context: str = "", ui_lang: str = "en") -> dict:
    system_prompt, user_content, params = openai_compat.build_action_prompt(action, text, context, ui_lang)
    return {
        "url": GENERATE_URL,
        "model": gemini_client.MODEL,
        "body": {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_content}]}],
            "generationConfig": {
                "temperature": params.get("temperature", 0.4),
                "maxOutputTokens": params.get("max_tokens", 800),
            },
        },
    }


def prepare_own_tts_request(text: str) -> dict:
    """260807:雲端朗讀改成強制 BYOK——不再有站方共用金鑰的朗讀路徑,使用者必須
    自己接 Gemini 免費層金鑰才能用雲端朗讀,沒接就退回瀏覽器原生朗讀(read.html
    speakText() 那邊處理)。跟 prepare_own_translate_request 同一個安全模型:
    這裡只組裝請求規格(TTS_URL + body),不碰任何金鑰,呼叫端(byok.js
    kosaCallGeminiTTS)在瀏覽器端把用戶自己的金鑰用 ?key= 帶上去。"""
    return {
        "url": gemini_client.TTS_URL,
        "model": gemini_client.TTS_MODEL,
        "body": {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": gemini_client.TTS_VOICE}}},
            },
        },
    }


def prepare_own_roundtable_request(transcript: list, system_prompt: str) -> dict:
    """transcript 是 OpenAI 格式（role: user/assistant），跟 openai_compat.
    prepare_roundtable_request 吃同一份 app/roundtable.py 組好的 transcript——
    這裡轉成 Gemini 的 user/model 格式，不重寫序列化邏輯本身。"""
    contents = llm_chat.openai_to_gemini_contents(transcript)
    return {
        "url": GENERATE_URL,
        "model": gemini_client.MODEL,
        "body": {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 500},
        },
    }
