# -*- coding: utf-8 -*-
"""AI 逐頌討論——多輪對話引擎抽象層（260804a §2）。

跟 gemini_client.py（單發翻譯）不同：這裡是有狀態的多輪對話，且角色從譯者換成
導師。複用 gemini_client 的金鑰讀取與 HTTP 錯誤處理慣例，但 system prompt、
訊息組裝（歷史多輪）、與呼叫介面都是新的，所以獨立成檔，不是加函式進
gemini_client.py。

首發引擎＝gemini-flash-lite-latest（複用現有 key）。DeepSeek 僅在介面層列為
「可配置的次選」，本檔案先不接——260804a §2.4／§5.3 明講「是否開自動 fallback
是花錢決定，留給用戶配置，AI 不默認接通」，這裡維持這條紀律：默認只有
一個引擎，不做自動切換。
"""
import json
import urllib.error
import urllib.request
from pathlib import Path

from . import gemini_client

CHAT_ENGINE = "gemini_flash_lite"

# 260804a §2.3：角色從譯者換成導師；§2.3.2 的「以金標為錨」是這個功能相對
# 「隨便找個 chatbot 問」的核心價值——把 LLM 最常見的「自信重新亂切複合詞」
# 失敗模式堵在源頭。
_SYSTEM_TEMPLATE = """You are an expert tutor in classical Sanskrit and Pāli, helping a learner who already has some grounding in the language. You can discuss sandhi, compound analysis (samāsa), syntax, metre (chandas), and the intellectual/historical context of the passage.

Below is the verse the learner is asking about, with its gold-standard word-by-word analysis:

{context_block}

Ground rules:
1. The [GOLD] word-by-word analysis above is human-annotated gold-standard data. When answering questions about morphology or segmentation, treat it as authoritative — do not silently re-derive your own segmentation. If your own judgement differs from the gold analysis, say so explicitly and note that the gold analysis is authoritative.
2. Answer in {lang_name}. Give Sanskrit/Pāli examples in italicized IAST.
3. Default to concise: your first answer to a new question should be under 200 words. Expand only if the learner asks a follow-up.
4. Output discipline: do not repeat the verse text back in full, do not add disclaimers about being an AI, light markdown only (italics/bold)."""

_LANG_NAMES = {"zh": "Chinese", "en": "English", "th": "Thai"}


def _key() -> str:
    return gemini_client._key()  # noqa: SLF001 (deliberate reuse, same key file)


def build_system_prompt(context_block: str, ui_lang: str) -> str:
    lang_name = _LANG_NAMES.get(ui_lang, "English")
    return _SYSTEM_TEMPLATE.format(context_block=context_block, lang_name=lang_name)


def _generate(system_prompt: str, contents: list, max_output_tokens: int = 1000, timeout: int = 60) -> str:
    """260805b §7.3：chat()／chat_custom() 的 HTTP 呼叫塊逐字重複，圓桌（roundtable.py）
    是第三個消費者，順手抽出來消重——三處行為零變化，只是不再各寫一份走鐘。"""
    body = json.dumps({
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_output_tokens},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{gemini_client.BASE_URL}?key={_key()}", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code == 429:
            raise RuntimeError("QUOTA_EXCEEDED") from e
        raise RuntimeError(f"HTTP {e.code}: {detail}") from e
    try:
        return out["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError) as e:
        reason = (out.get("candidates") or [{}])[0].get("finishReason", "unknown")
        raise RuntimeError(f"Gemini 未返回可用回覆（finishReason={reason}）") from e


def openai_to_gemini_contents(openai_messages):
    """OpenAI 相容格式（role: user/assistant）→ Gemini 格式（role: user/model）。
    260805c 補：從 roundtable.py 挪過來——單 AI 討論、圓桌站方路徑、以及新的
    「自帶 Gemini 金鑰」路徑（gemini_byok.py）三處都要同一份轉換，單一真相源。"""
    out = []
    for m in openai_messages:
        role = "model" if m["role"] == "assistant" else "user"
        out.append({"role": role, "parts": [{"text": m["content"]}]})
    return out


def chat(history, context_block: str, ui_lang: str, timeout: int = 60) -> str:
    """history：[{role:'user'|'assistant', content:str}, ...]，呼叫端已按
    260804a §2.4 的歷史截斷策略（近 6 輪）修剪過。回傳 AI 這一輪的回覆文字。
    失敗時拋出例外，由呼叫端轉成 502／429。"""
    system_prompt = build_system_prompt(context_block, ui_lang)
    contents = openai_to_gemini_contents(history)
    return _generate(system_prompt, contents, max_output_tokens=1000, timeout=timeout)


# ---- 上下文組裝（260804a §2.2：後端拼裝，前端只傳座標）----

_READER_DATA = Path(__file__).resolve().parent.parent / "static" / "reader" / "data"
_book_cache = {}


def _load_book(book_id: str):
    if book_id in _book_cache:
        return _book_cache[book_id]
    path = _READER_DATA / f"{book_id}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    _book_cache[book_id] = data
    return data


def _gold_lines(verse: dict) -> str:
    lines = []
    for w in verse.get("w", []):
        f, l, m = w.get("f", ""), w.get("l", ""), w.get("m", "")
        if l and l != "_":
            lines.append(f"{f} → {l} ({m})" if m else f"{f} → {l}")
    return "\n".join(lines)


def verse_text(book_id: str, sent_i: int) -> str:
    """單獨取原文（IAST）——自訂動作（views_actions.py）需要原文本身，
    不只是組好的 [VERSE]/[GOLD]/… 區塊字串。"""
    data = _load_book(book_id)
    if not data or not (0 <= sent_i < len(data)):
        return ""
    return data[sent_i].get("t", "")


def assemble_context(book_id: str, sent_i: int) -> str:
    """組出 [TEXT]/[VERSE]/[GOLD]/[TRANSLATION]/[CONTEXT] 區塊字串。
    書不存在或句號越界時回一個最小可用的區塊（不拋例外——讓對話仍能開始，
    只是沒有金標可錨定，這種情況只會發生在資料有缺口時，不該讓整個功能掛掉）。"""
    data = _load_book(book_id)
    if not data or not (0 <= sent_i < len(data)):
        return f"[TEXT] {book_id}, sentence {sent_i}\n(verse data unavailable)"
    verse = data[sent_i]
    parts = [f"[TEXT] {book_id}, sentence {sent_i + 1}/{len(data)}",
             f"[VERSE] {verse.get('t', '')}"]
    if verse.get("d"):
        parts.append(f"[DEVANAGARI] {verse['d']}")
    gold = _gold_lines(verse)
    if gold:
        parts.append(f"[GOLD]\n{gold}")
    if verse.get("tr"):
        parts.append(f"[TRANSLATION] {verse['tr']}")
    ctx_lines = []
    if sent_i > 0 and data[sent_i - 1].get("t"):
        ctx_lines.append(f"(prev) {data[sent_i - 1]['t']}")
    if sent_i + 1 < len(data) and data[sent_i + 1].get("t"):
        ctx_lines.append(f"(next) {data[sent_i + 1]['t']}")
    if ctx_lines:
        parts.append("[CONTEXT]\n" + "\n".join(ctx_lines))
    return "\n\n".join(parts)


def chat_custom(user_content: str, system_prompt: str, timeout: int = 60) -> str:
    """260804f §4.5：自訂 AI 動作的單發執行——跟 chat() 不同，system prompt 是
    呼叫端（openai_compat.prepare_action_request 同款組裝邏輯）已經組好的完整
    字串，不套用 chat() 內建的「梵語導師」模板。單發，不是多輪（結果進面板
    當第一則訊息後，追問才走 chat() 的多輪路徑）。"""
    return _generate(system_prompt, [{"role": "user", "parts": [{"text": user_content}]}],
                      max_output_tokens=1200, timeout=timeout)


def generate_roundtable(system_prompt: str, contents: list, timeout: int = 60) -> str:
    """260805b §7.1：圓桌站方席位（site:gemini）點名——contents 已經是
    roundtable.serialize_transcript() 轉好的 Gemini role 格式（user/model）。"""
    return _generate(system_prompt, contents, max_output_tokens=500, timeout=timeout)


def truncate_history(history, keep_rounds=6):
    """260804a §2.4：保留最近 N 輪（一輪=一組 user+assistant），更早輪次丟棄。"""
    max_msgs = keep_rounds * 2
    if len(history) <= max_msgs:
        return history
    return history[-max_msgs:]
