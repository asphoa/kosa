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
from pathlib import Path

# 260810：CHAT_ENGINE 常量已刪除——它只標記站方 site:gemini 討論路徑的 engine
# 欄位值（views_discuss.api_discuss/views_roundtable.api_call），兩者已整條
# 410（見 app/retired.py），沒有活的消費者。
#
# 260811：_generate()／generate_chapter_digest()／get_or_generate_digest()／
# F3_GATE_A_PASSED 一併刪除（F3 摘要樹骨架，Gate A 第一輪 FAIL 後從未上線過，
# 授權範圍擴大到含這塊）——gemini_client.py 因此徹底刪除，見該檔案原本的說明。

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


# 260810：openai_to_gemini_contents()／chat()／chat_scope() 已刪除——三者
# 全部只服務站方 site:gemini 討論路徑（views_discuss.api_discuss，已整條
# 410），沒有活的消費者。
#
# 260811：_generate()（原本 chat 系四包裝＋generate_chapter_digest 共用的
# Vertex HTTP 呼叫塊）一併刪除——見上方檔案開頭說明。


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


def estimate_scope_tokens(items: list, fidelity: str = "F2") -> int:
    """260806c CP2-1：純函式，字符數÷校準係數，不打 API、不讀 user_sources 之外的
    任何東西。items：scope_items 行轉出的字典列表，每個至少帶 {kind, book_id?, s, n}；
    source 項的 n 本身就是字符數（schema 定義），直接用，不需要另外讀 extracted.txt
    或 user_sources.est_tokens——那個欄位是整份文獻的估值，範圍可能只選了其中一段，
    字符數才是這裡唯一準的口徑。"""
    canon_chars = sum(
        _canon_item_chars(it["book_id"], it["s"], it["n"], fidelity)
        for it in items if it["kind"] == "canon"
    )
    source_chars = sum(it["n"] for it in items if it["kind"] == "source")
    canon_ratio = CHARS_PER_TOKEN_F1 if fidelity == "F1" else CHARS_PER_TOKEN_F2
    return int(canon_chars / canon_ratio) + int(source_chars / CHARS_PER_TOKEN_F2)


# 260806c CP8-4：F3（摘要樹）原本規劃要過 Gate A（5 章人眼驗貨）才上線；
# 260808 第一輪驗貨（GPT-5.4-pro 代裁，Harivaṃśa 前 5 章）FAIL——摘要會編造
# 連接性細節、混淆不同情節、提前解決還沒解決的懸念。260811：F3 骨架
# （generate_chapter_digest／get_or_generate_digest／_f3_skeleton_block／
# F3_GATE_A_PASSED 旗標）隨 Gemini 整條路徑一併刪除，不再嘗試修嚴重測——
# resolve_scope_fidelity 現在對超出 F2 預算的範圍一律直接拒絕，只有 F1/F2。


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


# 260811：章摘要生成（_DIGEST_SYSTEM_PROMPT／_chapter_f2_text／
# generate_chapter_digest／get_or_generate_digest／_f3_skeleton_block）
# 隨 F3 骨架一併刪除——見上方 resolve_scope_fidelity 前的說明。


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


# 260810：chat_custom()／generate_roundtable() 已刪除——前者只服務自訂動作的
# 站方引擎執行路徑（views_actions.run_action，已整條 410），後者只服務圓桌
# 站方席位點名（views_roundtable.api_call，已整條 410），沒有活的消費者。

def truncate_history(history, keep_rounds=6):
    """260804a §2.4：保留最近 N 輪（一輪=一組 user+assistant），更早輪次丟棄。"""
    max_msgs = keep_rounds * 2
    if len(history) <= max_msgs:
        return history
    return history[-max_msgs:]
