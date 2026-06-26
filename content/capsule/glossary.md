# 膠囊庫泰／英翻譯 — 術語表＋凍結規則（v1，2026-06-19）

> 所有初翻 agent 必讀。目標：38 個譯文（19 文件 × 泰、英）術語一致、凍結資產零損傷。

## 0. 這是什麼

一套**為泰國學生設計的梵語教學法教材**。中文＝開發／講解的元語言（真正要翻的主體）；
梵語（IAST＋天城體）＝例句與範式表；泰語＝教材命脈「同源鈎」（如 คติ←gati）。

- **泰語版**：中文講解→泰語。讀者＝泰國師生。泰語同源詞本就是內容，原樣保留。
- **英語版**：中文講解→英語。讀者＝國際梵語教育者。**泰語同源鈎原樣保留並補英文釋義**
  （定位＝「介紹／移植這套泰國教材」的譯本，同源機制完整呈現）。

## 1. 凍結資產（逐字符原樣保留，絕不翻譯／改寫／規範化）

1. **IAST 拉丁轉寫**：gacchati、kathayāmi、devaḥ、mārgeṇa、bhāṣā…
   含變音符 ā ī ū ṛ ṝ ḷ ṃ ḥ ṭ ḍ ṇ ś ṣ ñ ṅ — 逐字符照抄，不得改成別的字符。
2. **天城體**：गच्छति देव धर्म… 原樣。
3. **泰文詞／泰語同源詞**：คติ ชีวิต ธรรม เทพ มหานคร อหังการ นาม… 原樣。
   - 泰語版：本就是泰語，照留。
   - 英語版：泰文照留，後接英文釋義（見 §3）。
4. **泰文數字**：๑ ๒ ๓ ๔ ๕…（故事編號等）— 兩版都原樣保留（教材有機部分）。
5. **範式表／對照表的梵語形式與表結構**：表格行列數、梵語形式原樣；只翻表頭與說明欄的中文。
6. **Decoder 規則編號**：A1 B1 B2 C5 A6 E1 E4 D1 D2… 原樣。
7. **§／課號**：§92–96、Perry Lesson I、SKT บทที่ 1、P01、P19、W3、L00… 原樣。
8. **wikilinks**：`[[260611-…]]`、`[[積木層研究-高頻即用塊]]` — **整個鏈接原樣保留**
   （指向中文母筆記的引用，翻了會斷鏈）。
9. **勾選框**：`- [ ]` / `- [x]` 原樣。
10. **數字紅線**：凡「過半數」這類**質性表述**及其出處標註，原樣保留語義；
    **絕不**改寫成精確百分比（95%、37% 等）。教材紅線，違反＝事故。
11. **Markdown 結構**：標題層級（#/##/###）、引用塊 `>`、列表、粗體 `**`、分隔線 `---` 一一對應。

## 2. frontmatter 處理

```yaml
title: <翻譯這個值>
date: 2026-06-12          # 原樣（源文日期）
tags: [...]               # 原樣（英文標籤不翻）
status: <翻括注，保留狀態詞>   # 如 draft（待四關校驗）→ TH: draft (รอตรวจสี่ด่าน) / EN: draft (pending four-gate check)
domains: research         # 原樣
language: th  或  en       # ← 改這裏（源文是 zh）
translated_from: 膠囊庫/<原文件名>   # ← 新增這一行，標明譯本來源
```

## 3. 英語版泰語同源鈎格式

原文：`คติ（道理、去處）——它就是『去』的名詞：詞根 gam，動詞 gacchati（他去）`
英譯：`คติ (Thai: "principle, destination") — this is the noun of "to go": root gam, verb gacchati (he goes)`

- 泰文詞保留 → 括號補 `(Thai: "…")` 英文釋義 → 中文講解轉英文 → 梵語原樣。
- 表格內「泰親戚 คติ/ปาฐ-」這類：泰文保留，旁註可加簡短英釋。

## 4. 泰語版處理要點

- 泰國讀者本就懂泰語詞，但教材的**揭示式教學法**（點破「這個泰語詞來自梵語」）是核心，
  須保留結構：`คติ (ที่แปลว่า "หลักการ จุดหมาย") — ...` 或順勢點破，不要把泰語詞釋義整段刪掉。
- 譯文要**地道**（母語級泰語），非中文直譯腔。異源校驗（agy/DeepSeek 母語級泰語）重點把關此項。
- 泰語術語見 §6/§7；不確定的標出，留異源校驗核。

## 5. 不譯但需判斷的

- 中文書名號『』「」《》：泰版用 "…"／「…」皆可，英版用 "…"。
- 人名 Somchai、Perry、Thongprasert、Assimil、Michel Thomas：原樣。
- 比喻性講解（如「帽子」喻格、「規則是給你已有的耳朵發的身份證」）：意譯傳神，別死譯。

## 6. 教學法術語對照（中→英→泰）

| 中文 | English | ไทย |
|---|---|---|
| 膠囊 / 膠囊庫 | capsule / Capsule Library | แคปซูล / คลังแคปซูล |
| 揭密課 | Unveiling Lesson | บทเปิดเผยความลับ |
| 結晶課 | Crystallization Lesson | บทตกผลึก |
| 滴灌（行內滴灌） | drip-feed (in-line drip) | การหยอดความรู้ |
| 錨 | anchor | จุดยึด (anchor) |
| 故事 | story | เรื่องเล่า |
| 構句 | sentence-building | การสร้างประโยค |
| 聽 / 用 | listening / use | การฟัง / การใช้ |
| kośa（個人詞庫） | kośa (personal word-store) | โกศะ kośa (คลังคำส่วนตัว) |
| 積木（先用後析） | building block (use-first, analyze-later) | ตัวต่อ (ใช้ก่อน วิเคราะห์ทีหลัง) |
| 戶口（語法戶口） | formal home (where it's formally taught) | ทะเบียนบ้านทางไวยากรณ์ |
| 攤銷（表） | amortization (schedule) | ตารางกระจายภาระ |
| 認領（詞） | claim (a word) | การทวงคืน(คำ) |
| 同源憲法 | Cognate Constitution | ธรรมนูญคำร่วมเชื้อสาย |
| 同源詞 | cognate | คำร่วมเชื้อสาย |
| 同源鈎 | cognate hook | ตะขอคำร่วมเชื้อสาย |
| Decoder Card | Decoder Card | การ์ดถอดรหัส |
| 解碼 | decode | ถอดรหัส |
| MT（Michel Thomas 法） | MT (Michel Thomas method) | วิธีมิเชล โทมัส (MT) |
| TPRS | TPRS | TPRS |
| CI（可理解輸入） | comprehensible input (CI) | ข้อมูลป้อนที่เข้าใจได้ (CI) |
| FSRS | FSRS | FSRS |
| recast（重述糾錯） | recast | การทวนเพื่อแก้ (recast) |
| 第二波（Assimil 制） | second wave (Assimil active phase) | คลื่นลูกที่สอง (แบบ Assimil) |
| 紅線 / 紅線自查 | red line / red-line self-check | เส้นต้องห้าม / การตรวจเส้นต้องห้าม |
| 四關校驗（機械→雙源→對抗→人工） | four-gate verification (mechanical→dual-source→adversarial→human) | การตรวจสี่ด่าน (กลไก→สองแหล่ง→ปฏิปักษ์→มนุษย์) |
| L3 驗證 | L3 verification | การตรวจระดับ L3 |
| 範式表 | paradigm table | ตารางแจกรูป |
| 平台層元數據 | platform-layer metadata | ข้อมูลเมทาระดับแพลตฟอร์ม |
| 學生頁 / 教師案 | student page / teacher's script | หน้านักเรียน / คู่มือครู |
| 利用率 | utilization rate | อัตราการใช้ประโยชน์ |

## 7. 梵語語法術語對照（中→英→泰）

> 泰語梵語學界術語以巴利/梵傳統為主；不確定者標出待異源核。

| 中文 | English | ไทย |
|---|---|---|
| 連聲 | sandhi | สนธิ |
| 詞根 | root (dhātu) | ธาตุ (dhātu) |
| 詞幹 | stem | รูปเดิม / สเต็ม |
| a 詞幹 / ā 詞幹 / i 詞幹 | a-stem / ā-stem / i-stem | สเต็ม a / ā / i |
| 現在式 | present tense | ปัจจุบันกาล |
| 未完成過去 | imperfect | อตีตกาลไม่สมบูรณ์ (imperfect) |
| 主動態 / 中動態 / 被動態 | active / middle / passive voice | กรรตุวาจก / อาตมเนบท / กรรมวาจก |
| 人稱（第一/二/三） | person (1st/2nd/3rd) | บุรุษ (ประถม/มัธยม/อุตตม) |
| 單數 / 雙數 / 複數 | singular / dual / plural | เอกพจน์ / ทวิพจน์ / พหูพจน์ |
| 格 | case | การก / วิภักดิ์ |
| 陽性 / 陰性 / 中性 | masculine / feminine / neuter | ปุงลิงค์ / สตรีลิงค์ / นปุงสกลิงค์ |
| 前綴 | prefix (upasarga) | อุปสรรค |
| 元音 / 輔音 | vowel / consonant | สระ / พยัญชนะ |
| 濁音 / 清音 | voiced / voiceless | เสียงก้อง / เสียงไม่ก้อง |
| 送氣 / 不送氣 | aspirated / unaspirated | ธนิต / สิถิล |
| 捲舌音 | retroflex | เสียงม้วนลิ้น (retroflex) |
| anusvāra (ṃ) | anusvāra | นิคหิต / อนุสวาร |
| visarga (ḥ) | visarga | วิสรรค |
| repha (r-) | repha | เรผะ (repha) |
| ṇatva（n→ṇ） | ṇatva | ณัตวะ (n→ṇ) |
| 派生詞（denom./caus.） | derivative (denominative/causative) | คำอนุพันธ์ |

## 8. 譯後自檢清單（每文件每語言）

- [ ] frontmatter：title 已翻、language 改對、加了 translated_from、status 括注已翻
- [ ] 所有 IAST／天城體／泰文詞 逐一保留，無一被翻譯或改字符
- [ ] 所有表格行列數＝原文；表內梵語形式原樣
- [ ] 所有 `[[wikilink]]`、`[ ]`／`[x]`、規則編號（A1/C5…）、§號 原樣
- [ ] 無精確百分比（數字紅線）；「過半數」類質性表述語義保留
- [ ] 英語版：泰語鈎都補了 (Thai: "…") 釋義
- [ ] 段落數、標題層級與原文一一對應，無漏段
- [ ] 譯文地道（泰語母語級／英語自然），非直譯腔
