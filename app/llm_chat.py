# -*- coding: utf-8 -*-
"""AI 逐頌討論——多輪對話引擎抽象層（260804a §2）。

跟 gemini_client.py（單發翻譯）不同：這裡是有狀態的多輪對話，且角色從譯者換成
導師。複用 gemini_client 的金鑰讀取與 HTTP 錯誤處理慣例，但 system prompt、
訊息組裝（歷史多輪）、與呼叫介面都是新的，所以獨立成檔，不是加函式進
gemini_client.py。

首發引擎＝gemini-flash-lite-latest。DeepSeek 僅在介面層列為「可配置的次選」，
本檔案先不接——260804a §2.4／§5.3 明講「是否開自動 fallback 是花錢決定，留給
用戶配置，AI 不默認接通」，這裡維持這條紀律：默認只有一個引擎，不做自動切換。

260808：_generate() 認證跟著 gemini_client.translate() 一起搬去 Vertex AI OAuth
（見 gemini_client.VERTEX_GENERATE_URL 開頭的說明）——這條路徑用的是站方自己的
計費項目，不是免費層，也不是學生自帶的 BYOK 金鑰（那條走 gemini_byok.py，完全
獨立、瀏覽器端直連，不經過這個函式）。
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


def build_system_prompt(context_block: str, ui_lang: str) -> str:
    lang_name = _LANG_NAMES.get(ui_lang, "English")
    return _SYSTEM_TEMPLATE.format(context_block=context_block, lang_name=lang_name)


# 260808：截斷警告文案。附在回覆正文末尾——這是「即使所有旗標都被漏讀也還在」
# 的那一層。訊息重載（dLoadThread）、複製（dcopy）、匯出成筆記（dnote）、釘選
# （ai_pins）走的都是 content 字串本身，只有正文裡的這一行能保證跟著它們走。
# byok.js 有一份同義的 JS 常量（kosaTruncationNotice）——跨語言沒法共用一份，
# 但兩邊都只是「顯示給人看」，沒有任何程式碼去比對這個字串，所以措辭走鐘也
# 不會壞掉功能（刻意不用它當判斷依據，判斷一律看 truncated 旗標）。
# TRUNCATION_SENTINEL 是這行警告裡「兩種語言、兩份實作都必須逐字一致」的那一小段
# ——伺服器端 commit 用它反查瀏覽器送上來的正文（見 views_discuss.api_discuss_commit）。
# ⚠ 改這個字串必須同步改 byok.js 的 KOSA_TRUNC_SENTINEL，否則反查會失效。失效的
# 後果是退回「只信前端旗標」，不是功能壞掉——反查是第二道保險，不是主判據。
TRUNCATION_SENTINEL = "⚠️ 回覆在此被模型的輸出長度上限截斷"
TRUNCATION_NOTICE = (
    "\n\n" + TRUNCATION_SENTINEL + "，以上內容並不完整。"
    "／Reply was cut off at the model's output-length limit — the text above is incomplete."
)


def mark_truncated(text: str) -> str:
    """在回覆正文末尾附上截斷警告；已經附過的不重複附（BYOK 路徑由瀏覽器附，
    伺服器端 commit 不該再疊一次）。"""
    if TRUNCATION_SENTINEL in (text or ""):
        return text
    return (text or "") + TRUNCATION_NOTICE


def _generate(system_prompt: str, contents: list, max_output_tokens: int = 1000, timeout: int = 60):
    """260805b §7.3：chat()／chat_custom() 的 HTTP 呼叫塊逐字重複，圓桌（roundtable.py）
    是第三個消費者，順手抽出來消重——三處行為零變化，只是不再各寫一份走鐘。

    260808 起回傳 **(text, truncated)** 而不是裸 str——這是刻意的破壞性簽名改動，
    不是加一個有預設值的旗標。理由：這個函式的四個包裝（chat / chat_scope /
    chat_custom / generate_roundtable）的回傳值全部會被 discussions.add_message()
    寫進資料庫並永久留在學生的討論記錄裡。如果截斷資訊靠一個可選旗標傳遞，
    忘記讀它的呼叫端會**繼續靜默存半句話**——也就是這次要修的那個 bug 原封不動。
    改成 tuple，任何漏改的呼叫端會在第一次執行就爆炸（把 tuple 當字串存），
    是響亮的失敗而不是安靜的錯誤。CLAUDE.md「失敗必須可見」的同一條道理，
    用在型別上。

    這裡跟 gemini_client.translate() 的處置**不同**：那邊拋例外拒收，這邊標記後
    保留。分野是「這份降級產物會不會被沒看到警告的第三人當權威消費」——譯文進
    全站共享 ai_cache（會），討論回覆只進發問者自己的 thread（不會，而且他當場
    就看到警告）。而且這條路徑走的是站方自己付費的 Vertex 額度，token 已經花掉
    了，把已付費的 80% 內容丟掉不比標記它更誠實。"""
    body = json.dumps({
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_output_tokens},
    }).encode("utf-8")
    req = urllib.request.Request(
        gemini_client.VERTEX_GENERATE_URL, data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {gemini_client._vertex_token()}"},
        method="POST",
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
        text_out = out["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError) as e:
        reason = (out.get("candidates") or [{}])[0].get("finishReason", "unknown")
        raise RuntimeError(f"Gemini 未返回可用回覆（finishReason={reason}）") from e
    # ⚠ 這一行以前不存在，成功分支從來不看 finishReason（只有上面那個空回覆的
    # 錯誤分支讀它）——於是「非空即成功」把半句話當完整答案放行。
    if gemini_client.gemini_is_truncated(out):
        return mark_truncated(text_out), True
    return text_out, False


def openai_to_gemini_contents(openai_messages):
    """OpenAI 相容格式（role: user/assistant）→ Gemini 格式（role: user/model）。
    260805c 補：從 roundtable.py 挪過來——單 AI 討論、圓桌站方路徑、以及新的
    「自帶 Gemini 金鑰」路徑（gemini_byok.py）三處都要同一份轉換，單一真相源。"""
    out = []
    for m in openai_messages:
        role = "model" if m["role"] == "assistant" else "user"
        out.append({"role": role, "parts": [{"text": m["content"]}]})
    return out


def chat(history, context_block: str, ui_lang: str, timeout: int = 60):
    """history：[{role:'user'|'assistant', content:str}, ...]，呼叫端已按
    260804a §2.4 的歷史截斷策略（近 6 輪）修剪過。
    回傳 **(回覆文字, 是否被長度上限截斷)**（260808，見 _generate 的說明）。
    失敗時拋出例外，由呼叫端轉成 502／429。"""
    system_prompt = build_system_prompt(context_block, ui_lang)
    contents = openai_to_gemini_contents(history)
    return _generate(system_prompt, contents, max_output_tokens=1000, timeout=timeout)


def chat_scope(history, context_block: str, ui_lang: str, has_gold: bool, has_source: bool,
               has_digest: bool = False, timeout: int = 60):
    """260806c CP4-2／CP8-3：chat() 的範圍版姊妹函式——章/整書/跨書線程用這個，verse
    線程繼續呼叫 chat()，兩條路徑完全不共用這個函式（紅線①：verse 輸出不因
    本次改動變化半個字節）。回傳 (回覆文字, 是否被截斷)。"""
    system_prompt = build_scope_system_prompt(context_block, ui_lang, has_gold, has_source, has_digest)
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


# ---- 範圍組裝（260806a/c：頌之上的章／整書／跨書／個人文獻）----

# 260806c CP0-2 實測校準（Nala.json 前 30 頌樣本，經站方 Gemini countTokens）：
# 260806a 原估 3.5 chars/tok 對 F1（含金標）偏差 -30.2%、對 F2（原文+譯）偏差
# -14.3%，均超過母文檔自訂的 20% 重估門檻，改用實測值。IAST 變音符／天城體
# 字符常碎裂成多個 token，是本站語料的普遍現象，不是 Nala 特有。
CHARS_PER_TOKEN_F1 = 2.44   # 含金標（[VERSE]/[DEVANAGARI]/[GOLD]/[TRANSLATION]）
CHARS_PER_TOKEN_F2 = 3.00   # 原文＋譯文，無金標；用戶來源文字密度視同此檔

F3_CHAPTER_THRESHOLD_TOKENS = 3_000  # 260806c CP8-1：canon item 超過這個 F2 估值才當「大範圍」
# 走骨架＋摘要；低於它的（單章或用戶手動聚焦進來的小範圍）直接當 F2 直讀塊——
# 用這個門檻取代另建一套「誰是骨架/誰是聚焦」的旗標：聚焦章本來就是使用者透過
# 既有 add_scope_item 加進來的小範圍 item，天然落在門檻以下，不需要碰 scope_items.focus
# 欄位語意（該欄位留給 8-2 之後如果要做更細的 UI 才用，這裡不提前決定它的最終形狀）。
F3_DIGEST_TOKENS_PER_CHAPTER = 90  # 骨架可行性估算用的純常數（非真實生成內容）——
# 一行英文摘要＋章節標籤，經驗量級；跟真正摘要長度略有出入沒關係，這只決定「要不要
# 降到 F3」，不是精確計費。

F1_BUDGET_TOKENS = 16_000
# 260806c CP0-2 補充發現：用校準後的真實比率量測，Nala 全書 F2 實測 69,119 token
# ——超過 260806a 原估的 64K 上限（那個數字是校準前的佔位值，出自未經 countTokens
# 驗證的估算）。Nala 整書正是擁有者本人與母文檔都點名的旗艦範例，不該因為一個
# 未校準佔位常量而觸發拒絕；現行主流模型（Gemini 2.5+／Claude／GPT 經 OpenRouter）
# 普遍支援 128K 以上上下文，80K 範圍塊＋system prompt＋對話歷史（24 條≈5-6K，見
# 260805b）合計遠在安全範圍內。上修為 80K，非放寬誠實紀律（估算/拒絕邏輯不變，
# 只是天花板本身重新拍板）。
F2_BUDGET_TOKENS = 80_000
SITE_SCOPE_CAP_TOKENS = 12_000  # 260806a §4.1：站方免費檔的範圍 payload 硬頂


def _canon_item_chars(book_id: str, s: int, n: int, fidelity: str) -> int:
    """一個 canon scope_item 在給定保真度下的字符數（不含 assemble 時另加的標頭）。"""
    data = _load_book(book_id)
    if not data:
        return 0
    total = 0
    for i in range(max(0, s), min(s + n, len(data))):
        v = data[i]
        if fidelity == "F1":
            total += len(v.get("t", "")) + len(v.get("d", "")) + len(_gold_lines(v)) + len(v.get("tr", ""))
        else:  # F2
            total += len(v.get("t", "")) + len(v.get("tr", ""))
    return total


_chapters_cache = {}


def _load_chapters(book_id: str):
    """跟 _load_book 同款快取；沒有章節結構（單篇/無 chapters.json）的書回 []——
    F3 骨架天然無法對這種書成立（沒有章可列），呼叫端據空列表自然拒絕降級。"""
    if book_id in _chapters_cache:
        return _chapters_cache[book_id]
    path = _READER_DATA / f"{book_id}.chapters.json"
    if not path.exists():
        _chapters_cache[book_id] = []
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    chapters = data if isinstance(data, list) else []
    _chapters_cache[book_id] = chapters
    return chapters


def _is_large_canon_item(it: dict) -> bool:
    """260806c CP8-1：F3 骨架/直讀的分界——item 本身在 F2 口徑下超過
    F3_CHAPTER_THRESHOLD_TOKENS 才當「大範圍」走骨架＋摘要；聚焦章（用戶透過
    既有 add_scope_item 加進來的單章小範圍）天然落在門檻以下，直接當 F2 直讀塊，
    不需要另一套「誰是骨架/誰是聚焦」的旗標。"""
    return _canon_item_chars(it["book_id"], it["s"], it["n"], "F2") / CHARS_PER_TOKEN_F2 > F3_CHAPTER_THRESHOLD_TOKENS


def _f3_skeleton_tokens_for_item(it: dict) -> int:
    """一個大範圍 canon item 若走骨架，骨架本身要多少 token——按它覆蓋到的章節數估，
    純常數乘法，不生成任何真實摘要內容（那是 assemble 階段才做、而且會走快取）。"""
    chapters = _load_chapters(it["book_id"])
    covered = [ch for ch in chapters if ch["s"] < it["s"] + it["n"] and ch["s"] + ch["n"] > it["s"]]
    return len(covered) * F3_DIGEST_TOKENS_PER_CHAPTER


def estimate_scope_tokens(items: list, fidelity: str = "F2") -> int:
    """260806c CP2-1／CP8-1：純函式，字符數÷校準係數，不打 API、不讀 user_sources
    之外的任何東西（F3 分支一樣不生成真實摘要，只用骨架的常數估算，見
    _f3_skeleton_tokens_for_item）。items：scope_items 行轉出的字典列表，每個至少帶
    {kind, book_id?, s, n}；source 項的 n 本身就是字符數（schema 定義），
    直接用，不需要另外讀 extracted.txt 或 user_sources.est_tokens——那個欄位是
    整份文獻的估值，範圍可能只選了其中一段，字符數才是這裡唯一準的口徑。"""
    if fidelity == "F3":
        canon_tok = 0
        for it in items:
            if it["kind"] != "canon":
                continue
            if _is_large_canon_item(it):
                canon_tok += _f3_skeleton_tokens_for_item(it)
            else:
                canon_tok += int(_canon_item_chars(it["book_id"], it["s"], it["n"], "F2") / CHARS_PER_TOKEN_F2)
        source_chars = sum(it["n"] for it in items if it["kind"] == "source")
        return canon_tok + int(source_chars / CHARS_PER_TOKEN_F2)

    canon_chars = sum(
        _canon_item_chars(it["book_id"], it["s"], it["n"], fidelity)
        for it in items if it["kind"] == "canon"
    )
    source_chars = sum(it["n"] for it in items if it["kind"] == "source")
    canon_ratio = CHARS_PER_TOKEN_F1 if fidelity == "F1" else CHARS_PER_TOKEN_F2
    return int(canon_chars / canon_ratio) + int(source_chars / CHARS_PER_TOKEN_F2)


# 260806c CP8-4：Gate A 品質閘——F3（摘要樹）批跑前必須先過 5 章人眼／裁決驗貨
# （260806a §2.5「先生成 5 章人眼驗貨再放行批跑」）。這個旗標就是那道閘的代碼
# 落實：False 時 resolve_scope_fidelity 對超出 F2 預算的範圍一律直接拒絕，不會
# 降級提供 F3——F3 的組裝/生成函式本身在這一輪就寫好，但「線上真的會用到它」
# 這件事被鎖死在這一個布林值上，改它本身就是通過 Gate A 這件事的記錄點。
# 260808 第一輪驗貨（GPT-5.4-pro 代裁，Harivaṃśa 前 5 章）結果 FAIL——摘要會
# 編造連接性細節、混淆不同情節、提前解決還沒解決的懸念，見裁決記錄；旗標維持
# False，摘要生成 prompt 待修嚴後重測。
F3_GATE_A_PASSED = False


def resolve_scope_fidelity(items: list, site_tier: bool = False):
    """260806a §2.2：選檔規則＝塞得下的最高保真度，代碼判斷，不靠模型自覺。
    有 source 項時 F1 不成立（用戶文獻沒有金標，見 §2.4）。
    回傳 (fidelity:str, None) 成功，或 (None, {estimated_tokens, budget}) 拒絕
    ——呼叫端（views 層）據此組三選項訊息，本函式不編訊息文案（站方/BYOK
    的選項用詞不同，不該寫死在這裡）。"""
    has_source = any(it["kind"] == "source" for it in items)
    cap = SITE_SCOPE_CAP_TOKENS if site_tier else None

    if not has_source:
        f1_tok = estimate_scope_tokens(items, "F1")
        f1_budget = min(F1_BUDGET_TOKENS, cap) if cap else F1_BUDGET_TOKENS
        if f1_tok <= f1_budget:
            return "F1", None

    f2_tok = estimate_scope_tokens(items, "F2")
    f2_budget = min(F2_BUDGET_TOKENS, cap) if cap else F2_BUDGET_TOKENS
    if f2_tok <= f2_budget:
        return "F2", None

    # 260806a §4.1：F3（摘要樹）站方檔也開放——它的骨架體積遠小於整書直讀，多半能
    # 塞進站方硬頂；只有整書/跨書「直讀」才是 BYOK 專屬，F3 不在那條限制裡。
    if F3_GATE_A_PASSED and not has_source:
        f3_tok = estimate_scope_tokens(items, "F3")
        f3_budget = min(F2_BUDGET_TOKENS, cap) if cap else F2_BUDGET_TOKENS
        if f3_tok <= f3_budget:
            return "F3", None

    return None, {"estimated_tokens": f2_tok, "budget": f2_budget}


def _source_block(item, ui_lang: str) -> str:
    """260806b §4：用戶文獻項的內容塊，帶 [SOURCE: label] 標頭。檔案已被用戶刪除
    （scope_items 行還在但 extracted.txt 沒了）時回一行佔位，不是空字串憑空消失
    ——「討論基於什麼文本」必須可考（260806b §3.3）。"""
    from . import user_sources
    text = user_sources.read_extracted_slice(
        item["user_id"], item["source_id"], item["s"], item["n"])
    if not text:
        return f"[SOURCE: {item['label']}]\n(來源已由用戶刪除 / source deleted by user)"
    return f"[SOURCE: {item['label']}]\n{text}"


# 260806c CP8-1：章摘要生成——懶生成＋快取（ai_cache.digests，CP1 已建表）。
# 一份英文（260806a §2.5：不按 ui_lang 乘三，回答語言由對話 prompt 另管）。
# 260808 修訂（Gate A 第一輪 FAIL 後）：明確禁止編造連接性細節／混淆不同情節／
# 提前解決懸念——這三條是裁決報告點名的具體失敗模式，逐條寫進規則而不是籠統說
# 「要準確」，理由同站上其他 prompt 紀律的一貫做法：具體規則比抽象要求更管用。
_DIGEST_SYSTEM_PROMPT = (
    "You compress a chapter of a classical Sanskrit/Pāli text into a short digest for "
    "a scope-tree table of contents used by a moderator deciding whether to load this "
    "chapter in full. Write ONE paragraph, under 80 words, in English. State what "
    "happens/what is discussed — names, events, arguments — as neutrally and concretely "
    "as possible.\n\n"
    "Hard rules, each catching a specific failure mode seen in earlier drafts:\n"
    "1. Do not invent connective or causal details not stated in the source (e.g. do "
    "not add a resolution, a reason, or a follow-up event the text doesn't narrate).\n"
    "2. Do not merge or conflate two distinct questions/events/motifs into one — if the "
    "chapter poses two separate things, name both, don't collapse them into a single "
    "paraphrase.\n"
    "3. Do not resolve a scene the chapter leaves open. If a conflict, request, or "
    "question is still pending at the chapter's end, say it is pending — do not narrate "
    "an ending the text hasn't reached yet.\n"
    "4. If the chapter is largely a list (genealogy, epithets, names), say so plainly "
    "rather than inventing narrative connective tissue between list items.\n"
    "Do not add interpretation or hedging filler (\"this chapter explores...\"), do not "
    "repeat the chapter label."
)


def _chapter_f2_text(book_id: str, s: int, n: int) -> str:
    """F2 口徑（原文＋既有譯文，無金標）的章節純文字——摘要生成的輸入，跟
    assemble_scope_context 的 F2 分支同一份口徑，不另外定義一套。"""
    data = _load_book(book_id)
    if not data:
        return ""
    lo, hi = max(0, s), min(s + n, len(data))
    parts = []
    for i in range(lo, hi):
        v = data[i]
        line = v.get("t", "")
        if v.get("tr"):
            line += f" — {v['tr']}"
        parts.append(line)
    return "\n".join(parts)


def generate_chapter_digest(book_id: str, ch_label: str, s: int, n: int, timeout: int = 60) -> str:
    """真的打一次 Gemini 生成這一章的摘要——不查快取、不寫快取，純生成。呼叫端
    （get_or_generate_digest）負責快取讀寫，這裡保持單一職責，方便 CP8-4 的樣本
    可以直接呼叫這個函式逐章生成，不用先假裝建一個 discussion 線程。"""
    text = _chapter_f2_text(book_id, s, n)
    if not text:
        return "(no text available for this chapter)"
    digest, _truncated = _generate(_DIGEST_SYSTEM_PROMPT, [{"role": "user", "parts": [{"text": text}]}],
                                    max_output_tokens=200, timeout=timeout)
    return digest


def get_or_generate_digest(book_id: str, ch_label: str, s: int, n: int) -> str:
    """懶生成＋快取的組合入口——F3 組裝走這個，不直接呼叫 generate_chapter_digest。
    快取鍵含章節原文 hash（ai_cache.get_digest 內部處理），原文改版自動失效重生。"""
    from . import ai_cache
    text = _chapter_f2_text(book_id, s, n)
    cached = ai_cache.get_digest(book_id, ch_label, text)
    if cached is not None:
        return cached
    digest = generate_chapter_digest(book_id, ch_label, s, n)
    ai_cache.put_digest(book_id, ch_label, text, digest)
    return digest


def _f3_skeleton_block(it: dict) -> str:
    """一個大範圍 canon item 的 F3 骨架——章目錄＋每章一段摘要（懶生成＋快取）。
    260806a §2.5 誠實標色：呼叫端（system prompt）另外聲明這是 AI 生成的壓縮，
    這裡只管組裝文字本身。"""
    chapters = _load_chapters(it["book_id"])
    covered = [ch for ch in chapters if ch["s"] < it["s"] + it["n"] and ch["s"] + ch["n"] > it["s"]]
    lines = [f"[{it['label']} — chapter-digest skeleton, {len(covered)} chapters]"]
    for ch in covered:
        digest = get_or_generate_digest(it["book_id"], ch["l"], ch["s"], ch["n"])
        lines.append(f"[DIGEST {ch['l']}]\n{digest}")
    return "\n\n".join(lines)


def assemble_scope_context(items: list, fidelity: str) -> str:
    """260806c CP2-2：跟 assemble_context 並列——組出多 item（canon 與/或 source
    混合）的上下文字串。呼叫端須先用 resolve_scope_fidelity 選好 fidelity 並確認
    預算內，這裡不再做預算判斷，只管組裝，保持單一職責。

    verse 範圍（單一 canon item、s=sent_i、n=1）刻意不由這個函式接管——
    views 層對 scope='verse' 的線程繼續呼叫 assemble_context()，兩者在該
    情形下輸出逐字節相等是本設計的第一條迴歸紅線，靠「乾脆不共用代碼路徑」
    保證，不是靠兩份實現碰巧算出一樣的字串。"""
    blocks = []
    for it in items:
        if it["kind"] == "canon":
            if fidelity == "F3" and _is_large_canon_item(it):
                blocks.append(_f3_skeleton_block(it))
                continue
            data = _load_book(it["book_id"])
            if not data:
                blocks.append(f"[{it['label']}]\n(book data unavailable)")
                continue
            lo, hi = max(0, it["s"]), min(it["s"] + it["n"], len(data))
            verse_parts = [f"[{it['label']}]"]
            for i in range(lo, hi):
                v = data[i]
                if fidelity == "F1":
                    vp = [f"[VERSE {i + 1}] {v.get('t', '')}"]
                    if v.get("d"):
                        vp.append(f"[DEVANAGARI] {v['d']}")
                    gold = _gold_lines(v)
                    if gold:
                        vp.append(f"[GOLD]\n{gold}")
                    if v.get("tr"):
                        vp.append(f"[TRANSLATION] {v['tr']}")
                    verse_parts.append("\n".join(vp))
                else:  # F2
                    vp = [f"[VERSE {i + 1}] {v.get('t', '')}"]
                    if v.get("tr"):
                        vp.append(f"[TRANSLATION] {v['tr']}")
                    verse_parts.append("\n".join(vp))
            blocks.append("\n\n".join(verse_parts))
        else:  # source
            blocks.append(_source_block(it, "en"))
    return "\n\n---\n\n".join(blocks)


# 260806a §2.4／260806b §4.1：三態金標紀律——在場（權威）／不在場（聲明無據並
# 索取）／來源在場但非權威（用戶文獻，機器抽取，可能有錯漏）。跟 _SYSTEM_TEMPLATE
# 的核心段（語言/簡潔/輸出紀律規則 2-4）共用，只有規則 1 換態。
_SCOPE_GOLD_PRESENT_NOTE = (
    "1. Where a [GOLD] word-by-word analysis is present, treat it as authoritative "
    "for morphology/segmentation questions — do not silently re-derive your own "
    "segmentation. If your own judgement differs, say so explicitly and note that "
    "the gold analysis is authoritative."
)
_SCOPE_GOLD_ABSENT_NOTE = (
    "1. This range has NOT been annotated with word-by-word gold-standard analysis. "
    "Do not confidently perform your own segmentation or compound analysis as if it "
    "were authoritative — if morphology matters to the answer, say plainly that gold "
    "analysis is unavailable for this passage, and that the moderator can attach it "
    "for a specific verse via the 'attach gold' action."
)
_SCOPE_SOURCE_NOTE = (
    "\n\nThis range also includes material the user uploaded themselves (marked "
    "[SOURCE: ...]) — machine-extracted text from their own document, not part of "
    "this site's curated, gold-annotated corpus. It may contain extraction errors "
    "(especially diacritics, tables, footnotes) and does not carry the same "
    "authority as the gold-annotated canon. When citing it, note the page/label it "
    "came from."
)
# 260806c CP8-3：誠實標色的 prompt 端——摘要塊（[DIGEST ...]）本身是 AI 生成的壓縮，
# 不是原文；要求討論模型在轉述時明確區分「原文說」跟「摘要顯示」，不能把壓縮過的
# 內容當原文逐字引用。
_SCOPE_DIGEST_NOTE = (
    "\n\nSome material below is marked [DIGEST ...] — an AI-generated one-paragraph "
    "compression of a chapter, not the original text, produced for navigation in a "
    "large book's table of contents. When discussing it, say plainly that you are "
    "relaying a digest, not the primary text (e.g. \"the digest for this chapter "
    "says...\" rather than stating it as what the text itself says). If the learner "
    "needs the actual verses, tell them the moderator can load that chapter directly "
    "via the chapter list."
)

_SCOPE_SYSTEM_TEMPLATE = """You are an expert tutor in classical Sanskrit and Pāli, helping a learner who already has some grounding in the language. You can discuss sandhi, compound analysis (samāsa), syntax, metre (chandas), and the intellectual/historical context of the passage(s) below.

{context_block}

Ground rules:
{gold_note}
2. Answer in {lang_name}. Give Sanskrit/Pāli examples in italicized IAST.
3. Default to concise: your first answer to a new question should be under 200 words. Expand only if the learner asks a follow-up.
4. Output discipline: do not repeat the source text back in full, do not add disclaimers about being an AI, light markdown only (italics/bold).
5. When you refer to a specific line above, cite its exact bracketed tag verbatim, e.g. "[VERSE 12]" — do not paraphrase it into prose (not "verse 12" or "the twelfth verse"). This lets the reader jump straight to it."""


def build_scope_system_prompt(context_block: str, ui_lang: str, has_gold: bool, has_source: bool,
                               has_digest: bool = False) -> str:
    """260806c CP2-3／CP8-3：範圍版 system prompt——has_gold 決定規則 1 的措辭，
    has_source/has_digest 決定要不要附非權威聲明／摘要誠實聲明（兩者可同時成立：
    一個 F3 跨書線程可能同時有大書骨架跟用戶文獻）。"""
    lang_name = _LANG_NAMES.get(ui_lang, "English")
    gold_note = _SCOPE_GOLD_PRESENT_NOTE if has_gold else _SCOPE_GOLD_ABSENT_NOTE
    prompt = _SCOPE_SYSTEM_TEMPLATE.format(
        context_block=context_block, lang_name=lang_name, gold_note=gold_note)
    if has_source:
        prompt += _SCOPE_SOURCE_NOTE
    if has_digest:
        prompt += _SCOPE_DIGEST_NOTE
    return prompt


def chat_custom(user_content: str, system_prompt: str, timeout: int = 60):
    """260804f §4.5：自訂 AI 動作的單發執行——跟 chat() 不同，system prompt 是
    呼叫端（openai_compat.prepare_action_request 同款組裝邏輯）已經組好的完整
    字串，不套用 chat() 內建的「梵語導師」模板。單發，不是多輪（結果進面板
    當第一則訊息後，追問才走 chat() 的多輪路徑）。回傳 (回覆文字, 是否被截斷)。"""
    return _generate(system_prompt, [{"role": "user", "parts": [{"text": user_content}]}],
                      max_output_tokens=1200, timeout=timeout)


def generate_roundtable(system_prompt: str, contents: list, timeout: int = 60):
    """260805b §7.1：圓桌站方席位（site:gemini）點名——contents 已經是
    roundtable.serialize_transcript() 轉好的 Gemini role 格式（user/model）。
    回傳 (回覆文字, 是否被截斷)。圓桌是全站上限最緊的一條路徑（max_output_tokens
    =500），也就是最容易撞到截斷的一條。"""
    return _generate(system_prompt, contents, max_output_tokens=500, timeout=timeout)


def truncate_history(history, keep_rounds=6):
    """260804a §2.4：保留最近 N 輪（一輪=一組 user+assistant），更早輪次丟棄。"""
    max_msgs = keep_rounds * 2
    if len(history) <= max_msgs:
        return history
    return history[-max_msgs:]
