# -*- coding: utf-8 -*-
"""模組範本庫（260811 Phase 2 T2.2）── 隨代碼版本控制的內建範本清單。

刻意不是資料庫表：這些是站方審過、跟代碼一起走 code review 的固定內容，不是
使用者資料，不需要 CRUD、不需要遷移。也刻意不是散落的 JSON 檔：只有個位數
條目，另開一個載入器（讀檔＋解析＋錯誤處理）比一個 Python list 貴，且沒有
版本控制以外的好處。

GET /api/module-templates（見 app/views_modules.py）把這份清單原樣序列化成
JSON；前端「從範本開始」下拉選單據此把 name/description/instruction/
trigger_kind/attach_cite/suggested_params 填進建立表單，使用者接著可以自由
修改——範本只是起點，不是鎖死的分類。

name/description 三語（zh/en/th），鍵值形狀跟 app/i18n.py 既有的 STRINGS/
STATUS 字典一致，方便日後若要併入該檔案也不用改形狀。instruction 是要送進
模型的 system prompt 核心，維持英文——跟 app/openai_compat.py 的
CITE_DISCIPLINE、app/prompts.py 的既有站方 prompt 文案同一慣例：prompt 本體
用英文寫，只有 UI 顯示層走三語。"""

TEMPLATES = [
    {
        "key": "translate",
        "name": {"zh": "翻譯", "en": "Translate", "th": "แปล"},
        "description": {
            "zh": "把選定段落譯成你的介面語言，保留語域與術語精度。",
            "en": "Translate the passage into your interface language, preserving register and terminology.",
            "th": "แปลข้อความที่เลือกเป็นภาษาที่คุณใช้งาน โดยรักษาระดับภาษาและความแม่นยำของศัพท์",
        },
        "trigger_kind": "verse",
        "attach_cite": 1,
        "instruction": (
            "Translate the passage into the reader's interface language. Preserve register, "
            "poetic devices where present, and terminology precision — prefer a philologically "
            "exact translation over a smooth paraphrase. Where a term is ambiguous or "
            "polysemous, briefly note the alternative reading in parentheses rather than "
            "silently picking one."
        ),
        "suggested_params": {"temperature": 0.3, "max_tokens": 2000},
    },
    {
        "key": "discuss",
        "name": {"zh": "討論", "en": "Discuss", "th": "อภิปราย"},
        "description": {
            "zh": "就這段文本自由提問、展開討論——文法、義理、歷史脈絡皆可。",
            "en": "Open-ended discussion of the passage — grammar, meaning, historical context.",
            "th": "อภิปรายอย่างเปิดกว้างเกี่ยวกับข้อความ — ไวยากรณ์ ความหมาย บริบททางประวัติศาสตร์",
        },
        "trigger_kind": "verse",
        "attach_cite": 1,
        "instruction": (
            "Engage in open-ended discussion of the passage with the reader. Answer questions "
            "about grammar (sandhi, compound analysis, syntax, metre), meaning, and the "
            "intellectual or historical context. Ask a clarifying question back if the reader's "
            "intent is ambiguous, rather than guessing."
        ),
        "suggested_params": {"temperature": 0.4, "max_tokens": 1000},
    },
    {
        "key": "grammar-analysis",
        "name": {"zh": "文法分析", "en": "Grammar analysis", "th": "วิเคราะห์ไวยากรณ์"},
        "description": {
            "zh": "逐詞拆解 sandhi、複合詞構詞與句法功能。",
            "en": "Word-by-word breakdown of sandhi, compound formation, and syntactic role.",
            "th": "แจกแจงคำต่อคำ: สนธิ การประกอบสมาส และบทบาททางวากยสัมพันธ์",
        },
        "trigger_kind": "verse",
        "attach_cite": 0,
        "instruction": (
            "Give a systematic grammatical analysis of the passage: resolve sandhi word by "
            "word, break down each compound (samāsa) with its type and internal relations, "
            "and state the syntactic role (case function, verb agreement, subordination) of "
            "each word in the sentence. Be exhaustive but terse — a structured breakdown, not "
            "an essay."
        ),
        "suggested_params": {"temperature": 0.2, "max_tokens": 1500},
    },
    {
        "key": "historical-context",
        "name": {"zh": "歷史脈絡", "en": "Historical context", "th": "บริบททางประวัติศาสตร์"},
        "description": {
            "zh": "說明段落的成書背景、思想脈絡與相關傳統。",
            "en": "Explain the passage's compositional background, intellectual context, and related traditions.",
            "th": "อธิบายภูมิหลังการประพันธ์ บริบททางความคิด และประเพณีที่เกี่ยวข้อง",
        },
        "trigger_kind": "verse",
        "attach_cite": 1,
        "instruction": (
            "Explain the historical and intellectual context of the passage: likely period and "
            "milieu of composition, the textual tradition it belongs to, and any relevant "
            "parallel or influencing texts. Distinguish clearly between settled scholarly "
            "consensus and your own inference — flag which is which."
        ),
        "suggested_params": {"temperature": 0.4, "max_tokens": 1200},
    },
    {
        "key": "doctrine-commentary",
        "name": {"zh": "義理與注疏", "en": "Doctrine & commentary", "th": "หลักธรรมและอรรถกถา"},
        "description": {
            "zh": "解說段落的義理內涵，並引介重要注疏傳統怎麼理解它。",
            "en": "Explain the doctrinal content of the passage and how major commentarial traditions read it.",
            "th": "อธิบายเนื้อหาหลักธรรมของข้อความ และวิธีที่ประเพณีอรรถกถาสำคัญตีความ",
        },
        "trigger_kind": "verse",
        "attach_cite": 1,
        "instruction": (
            "Explain the doctrinal or philosophical content of the passage, then summarize how "
            "one or two major commentarial traditions (e.g. named commentators or schools, "
            "where known) have read it. Distinguish the passage's own claim from later "
            "commentarial elaboration — do not silently merge the two."
        ),
        "suggested_params": {"temperature": 0.4, "max_tokens": 1500},
    },
    {
        "key": "word-sense-analysis",
        "name": {"zh": "詞義辨析", "en": "Word sense analysis", "th": "วิเคราะห์ความหมายคำ"},
        "description": {
            "zh": "深入辨析一個詞在這段脈絡裡的具體含義與可能的歧義。",
            "en": "Closely analyze a specific word's meaning in this context, including possible ambiguity.",
            "th": "วิเคราะห์ความหมายของคำใดคำหนึ่งในบริบทนี้อย่างละเอียด รวมถึงความกำกวมที่อาจเกิดขึ้น",
        },
        # 260811：trigger_kind 用 'verse' 不用 'word'——'word' 目前 schema/API
        # 雖然支援，但閱讀器還沒有對應的點詞觸發 UI（見 T2 交接說明），選它
        # 當範本預設值會做出一個今天點不到的模組。'verse' 讓使用者直接在
        # 對話框裡打想問的詞，一樣能用，不用等 UI 補上。
        "trigger_kind": "verse",
        "attach_cite": 1,
        "instruction": (
            "The reader will name a specific word from the passage in their message. Give that "
            "word's core sense in this context, note any polysemy or semantic range relevant "
            "here, and if the gold-standard dictionary gloss and your own reading diverge, say "
            "so explicitly rather than picking one silently."
        ),
        "suggested_params": {"temperature": 0.3, "max_tokens": 1000},
    },
    {
        "key": "compare-sources",
        "name": {"zh": "異文比較", "en": "Compare sources", "th": "เปรียบเทียบแหล่งที่มา"},
        "description": {
            "zh": "在一次跨章／跨書的範圍討論裡，比較不同段落間的異同。",
            "en": "In a cross-chapter/cross-book scope discussion, compare passages for similarities and differences.",
            "th": "เปรียบเทียบข้อความในขอบเขตข้ามบท/ข้ามเล่ม เพื่อหาความเหมือนและความต่าง",
        },
        "trigger_kind": "scope",
        "attach_cite": 1,
        "instruction": (
            "Compare the passages included in this scope: note shared motifs, verbal echoes, "
            "and divergences in wording, sequence, or emphasis. Where texts disagree, describe "
            "the disagreement precisely rather than harmonizing it away."
        ),
        "suggested_params": {"temperature": 0.4, "max_tokens": 1500},
    },
]
