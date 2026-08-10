# -*- coding: utf-8 -*-
"""「用戶自帶金鑰」路徑的請求組裝層——OpenRouter（以及未來任何 OpenAI 相容端點）。

跟 gemini_client.py 的關鍵差異：這裡**不打任何 HTTP 請求**。260804 晚間的安全裁決
（見 Obsidian 40_網站與平台/260804c §5）定案：用戶的 OpenRouter 金鑰只存瀏覽器
（OAuth PKCE 換回來的），伺服器永遠不經手金鑰明文，也就不可能由伺服器代打這個
API。伺服器唯一該做、也擅長做的事，是組裝好的請求——檢索 dict.sqlite/DCS 語法
標註、glossary 注入、prompt 模板化——這些跟金鑰無關的智力活兒照舊留在後端；
瀏覽器只負責「帶上自己的金鑰，把這個組好的請求體發出去」。

所以這個模組的產出是給前端 fetch() 直接用的 JSON body，不是譯文本身。
"""
from . import gemini_client, model_catalog, llm_chat

CHAT_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"

# 沒特別選過模型時的預設——沿用 260804b 實測結論裡的「省錢主力」，不是隨便挑的
# （見 260804c §1.2 推薦卡：deepseek-v4 系最便宜、日常問答首選）。用前綴而非
# 寫死完整 id，原因跟推薦卡完全一致：具名版本會下架/改號，前綴 + 目錄裡找
# 「最新一個匹配」比寫死一個字串更耐用。
_DEFAULT_MODEL_PREFIX = "deepseek/deepseek-v4"


def _resolve_model(model_id: str = None) -> str:
    """model_id 是用戶指定的完整 OpenRouter 模型 id；沒給就用預設前綴在目錄裡解析出
    最新一個匹配。目錄查無資料（例如冷啟動還沒同步過）就直接回傳前綴本身讓
    OpenRouter 自己嘗試解析——不因為快取暫時是空的就整個功能不可用。

    260810 修：候選池排除任何帶冒號後綴的變體 id（:batch/:free/:extended/…）。
    OpenRouter 對同一個模型常常同時列出一般版跟這些變體，字母排序下冒號永遠
    排在後面，「取最後一個」原本會把 :batch 這種本站同步呼叫端根本打不通的
    非同步模式誤選成「最新版本」——見 templates/preferences.html 的
    resolvePrefix() 同一個坑，兩處要一起修。"""
    if model_id:
        return model_id
    models = model_catalog.list_models()
    candidates = sorted(
        m["id"] for m in models
        if m["id"].startswith(_DEFAULT_MODEL_PREFIX) and ":" not in m["id"]
    )
    return candidates[-1] if candidates else _DEFAULT_MODEL_PREFIX


def prepare_translate_request(text: str, target_lang: str, context: str = "",
                               model_id: str = None) -> dict:
    """回傳一份可以直接 fetch() 到 OpenRouter chat/completions 的請求規格：
    {url, model, body}。body 裡沒有 Authorization——那是瀏覽器自己用它存的
    金鑰加上去的，伺服器連這一步都不參與。"""
    system_prompt, user_content = gemini_client.build_translate_prompt(text, target_lang, context)
    model = _resolve_model(model_id)
    return {
        "url": CHAT_COMPLETIONS_URL,
        "model": model,
        "body": {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.3,
            "max_tokens": 2000,
        },
    }


def prepare_roundtable_request(transcript: list, system_prompt: str, model_id: str = None) -> dict:
    """260805b §7.3：圓桌 BYOK 席位點名的 prepare 步驟——薄殼，system_prompt 由
    呼叫端（app/roundtable.py 的 build_roundtable_system_prompt，逐席位組裝，
    含該席位在圓桌裡的身份/規則）組好傳入，這裡只負責套 _resolve_model 跟
    請求外層結構，不重寫組裝邏輯（同 prepare_discuss_request 的分工方式）。"""
    model = _resolve_model(model_id)
    return {
        "url": CHAT_COMPLETIONS_URL,
        "model": model,
        "body": {
            "model": model,
            "messages": [{"role": "system", "content": system_prompt}, *transcript],
            "temperature": 0.4,
            "max_tokens": 500,
        },
    }


def prepare_discuss_request(history: list, context_block: str, ui_lang: str = "en",
                             model_id: str = None) -> dict:
    """260805a §4.1：AI 逐頌討論的 BYOK 版——system prompt 直接復用
    llm_chat.build_system_prompt()（導師模板單一真相源，站方/BYOK 兩條路徑
    講同一套規矩：以金標為準、簡潔優先、IAST 斜體），history 是呼叫端已經
    截斷過的 [{role,content}]（role 沿用 'user'/'assistant'，OpenAI 格式
    本來就吃這兩個值，不用像 llm_chat.chat() 那樣轉成 Gemini 的 'model'）。"""
    system_prompt = llm_chat.build_system_prompt(context_block, ui_lang)
    model = _resolve_model(model_id)
    return {
        "url": CHAT_COMPLETIONS_URL,
        "model": model,
        "body": {
            "model": model,
            "messages": [{"role": "system", "content": system_prompt}, *history],
            "temperature": 0.4,
            "max_tokens": 1000,
        },
    }


def prepare_discuss_request_scope(history: list, context_block: str, ui_lang: str,
                                   has_gold: bool, has_source: bool, model_id: str = None,
                                   has_digest: bool = False) -> dict:
    """260806c CP4-2／CP8-3：prepare_discuss_request 的範圍版姊妹函式——章/整書/跨書
    線程的 BYOK 討論走這個，system prompt 換用 llm_chat.build_scope_system_prompt
    （三態金標紀律），其餘（模型解析、溫度、max_tokens）跟 verse 版一致，不另設
    一套經濟學。verse 線程繼續呼叫 prepare_discuss_request，兩者不共用函式。"""
    system_prompt = llm_chat.build_scope_system_prompt(context_block, ui_lang, has_gold, has_source, has_digest)
    model = _resolve_model(model_id)
    return {
        "url": CHAT_COMPLETIONS_URL,
        "model": model,
        "body": {
            "model": model,
            "messages": [{"role": "system", "content": system_prompt}, *history],
            "temperature": 0.4,
            "max_tokens": 1000,
        },
    }


# 260804f §4.3：用戶自訂 AI 動作的引用誠實條款——跟 260804e 五套內建 prompt
# 同一份紅線（今晚七模型實測發現的共同弱點：精確引用類內容有不同程度的編造
# 傾向），使用者自訂動作預設也套用同一條防線，除非使用者自己在動作設定裡
# 關掉（attach_cite=0）。
CITE_DISCIPLINE = (
    "If your answer would be stronger with a specific citation — a precise "
    "sūtra number, a verse/chapter reference, a named commentator's exact "
    "words — only give one if you are genuinely confident it is correct. "
    "If you are not certain, say so plainly (e.g. \"this is roughly sūtra "
    "X from memory, please verify against a primary source\") rather than "
    "stating an unverified reference as settled fact. Do not fabricate a "
    "precise-sounding citation to appear more authoritative than you are."
)

_UI_LANG_NAMES = dict(gemini_client.LANG_NAMES)


def build_action_prompt(action: dict, text: str, context: str = "", ui_lang: str = "en"):
    """260805c：從 prepare_action_request 抽出來——(system_prompt, user_content, params)
    的組裝本身跟「送去哪個 transport」無關，OpenRouter 形狀和 Gemini 形狀
    （gemini_byok.py 的 prepare_own_action_request）該吃同一份，不能各寫一份走鐘。"""
    parts = [action["prompt_text"].strip()]

    if action.get("attach_cite", 1):
        parts.append(CITE_DISCIPLINE)

    lang_name = _UI_LANG_NAMES.get(ui_lang)
    if lang_name and lang_name.lower() not in action["prompt_text"].lower():
        # 使用者的指令如果自己已經指定了輸出語言，不疊加站方這行搶戲；
        # 沒指定才補位（260804f §4.3："站方這行僅在用戶未指定時補位"）。
        parts.append(f"Answer in {lang_name} unless the source text or the "
                     f"user's instruction clearly calls for a different language.")

    system_prompt = "\n\n".join(parts)
    user_content = text if not (action.get("attach_context", 1) and context) \
        else f"[Context: {context}]\n\n{text}"

    params = {}
    if action.get("params_json"):
        import json
        try:
            params = json.loads(action["params_json"]) or {}
        except (ValueError, TypeError):
            params = {}

    return system_prompt, user_content, params


def prepare_action_request(action: dict, text: str, context: str = "",
                            ui_lang: str = "en", model_id: str = None) -> dict:
    """把一個 user_ai_actions 資料列（dict，sqlite3.Row 轉過的）組裝成可直接
    fetch() 的 OpenRouter 請求規格。260804f §4.3 的組裝約定：用戶只寫「指令
    核心」（action['prompt_text']），文本怎麼餵、要不要附引用誠實條款，是這裡
    的事，不需要用戶自己操心 prompt 工程。

    model_id 優先序（呼叫端已經做過 resolve_engine，這裡只是最後一道保險）：
    傳入的 model_id → action 自帶的 engine_spec（去掉 'or:' 前綴）→ 站方預設前綴。"""
    system_prompt, user_content, params = build_action_prompt(action, text, context, ui_lang)

    resolved = model_id
    if not resolved and action.get("engine_spec"):
        spec = action["engine_spec"]
        resolved = spec.split(":", 1)[1] if ":" in spec else spec
    model = _resolve_model(resolved)

    return {
        "url": CHAT_COMPLETIONS_URL,
        "model": model,
        "body": {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": params.get("temperature", 0.4),
            "max_tokens": params.get("max_tokens", 800),
        },
    }
