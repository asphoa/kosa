# 胶囊库泰／英翻译 — 术语表＋冻结规则（v1，2026-06-19）

> 所有初翻 agent 必读。目标：38 个译文（19 文档 × 泰、英）术语一致、冻结资产零损伤。

## 0. 这是什么

一套**为泰国学生设计的梵语教学法教材**。中文＝开发／讲解的元语言（真正要翻的主体）；
梵语（IAST＋天城体）＝例句与范式表；泰语＝教材命脉「同源钩」（如 คติ←gati）。

- **泰语版**：中文讲解→泰语。读者＝泰国师生。泰语同源词本就是内容，原样保留。
- **英语版**：中文讲解→英语。读者＝国际梵语教育者。**泰语同源钩原样保留并补英文释义**
  （定位＝「介绍／移植这套泰国教材」的译本，同源机制完整呈现）。

## 1. 冻结资产（逐字符原样保留，绝不翻译／改写／规范化）

1. **IAST 拉丁转写**：gacchati、kathayāmi、devaḥ、mārgeṇa、bhāṣā…
   含变音符 ā ī ū ṛ ṝ ḷ ṃ ḥ ṭ ḍ ṇ ś ṣ ñ ṅ — 逐字符照抄，不得改成别的字符。
2. **天城体**：गच्छति देव धर्म… 原样。
3. **泰文词／泰语同源词**：คติ ชีวิต ธรรม เทพ มหานคร อหังการ นาม… 原样。
   - 泰语版：本就是泰语，照留。
   - 英语版：泰文照留，后接英文释义（见 §3）。
4. **泰文数字**：๑ ๒ ๓ ๔ ๕…（故事编号等）— 两版都原样保留（教材有机部分）。
5. **范式表／对照表的梵语形式与表结构**：表格行列数、梵语形式原样；只翻表头与说明栏的中文。
6. **Decoder 规则编号**：A1 B1 B2 C5 A6 E1 E4 D1 D2… 原样。
7. **§／课号**：§92–96、Perry Lesson I、SKT บทที่ 1、P01、P19、W3、L00… 原样。
8. **wikilinks**：`[[260611-…]]`、`[[积木层研究-高频即用块]]` — **整个链接原样保留**
   （指向中文母笔记的引用，翻了会断链）。
9. **勾选框**：`- [ ]` / `- [x]` 原样。
10. **数字红线**：凡「过半数」这类**质性表述**及其出处标注，原样保留语义；
    **绝不**改写成精确百分比（95%、37% 等）。教材红线，违反＝事故。
11. **Markdown 结构**：标题层级（#/##/###）、引用块 `>`、列表、粗体 `**`、分隔线 `---` 一一对应。

## 2. frontmatter 处理

```yaml
title: <翻译这个值>
date: 2026-06-12          # 原样（源文日期）
tags: [...]               # 原样（英文标签不翻）
status: <翻括注，保留状态词>   # 如 draft（待四关校验）→ TH: draft (รอตรวจสี่ด่าน) / EN: draft (pending four-gate check)
domains: research         # 原样
language: th  或  en       # ← 改这里（源文是 zh）
translated_from: 胶囊库/<原文档名>   # ← 添加这一行，标明译本来源
```

## 3. 英语版泰语同源钩格式

原文：`คติ（道理、去处）——它就是『去』的名词：词根 gam，动词 gacchati（他去）`
英译：`คติ (Thai: "principle, destination") — this is the noun of "to go": root gam, verb gacchati (he goes)`

- 泰文词保留 → 括号补 `(Thai: "…")` 英文释义 → 中文讲解转英文 → 梵语原样。
- 表格内「泰亲戚 คติ/ปาฐ-」这类：泰文保留，旁注可加简短英释。

## 4. 泰语版处理要点

- 泰国读者本就懂泰语词，但教材的**揭示式教学法**（点破「这个泰语词来自梵语」）是核心，
  须保留结构：`คติ (ที่แปลว่า "หลักการ จุดหมาย") — ...` 或顺势点破，不要把泰语词释义整段删掉。
- 译文要**地道**（母语级泰语），非中文直译腔。异源校验（agy/DeepSeek 母语级泰语）重点把关此项。
- 泰语术语见 §6/§7；不确定的标出，留异源校验核。

## 5. 不译但需判断的

- 中文书名号『』「」《》：泰版用 "…"／「…」皆可，英版用 "…"。
- 人名 Somchai、Perry、Thongprasert、Assimil、Michel Thomas：原样。
- 比喻性讲解（如「帽子」喻格、「规则是给你已有的耳朵发的身份证」）：意译传神，别死译。

## 6. 教学法术语对照（中→英→泰）

| 中文 | English | ไทย |
|---|---|---|
| 胶囊 / 胶囊库 | capsule / Capsule Library | แคปซูล / คลังแคปซูล |
| 揭密课 | Unveiling Lesson | บทเปิดเผยความลับ |
| 结晶课 | Crystallization Lesson | บทตกผลึก |
| 滴灌（行内滴灌） | drip-feed (in-line drip) | การหยอดความรู้ |
| 锚 | anchor | จุดยึด (anchor) |
| 故事 | story | เรื่องเล่า |
| 构句 | sentence-building | การสร้างประโยค |
| 听 / 用 | listening / use | การฟัง / การใช้ |
| kośa（个人词库） | kośa (personal word-store) | โกศะ kośa (คลังคำส่วนตัว) |
| 积木（先用后析） | building block (use-first, analyze-later) | ตัวต่อ (ใช้ก่อน วิเคราะห์ทีหลัง) |
| 户口（语法户口） | formal home (where it's formally taught) | ทะเบียนบ้านทางไวยากรณ์ |
| 摊销（表） | amortization (schedule) | ตารางกระจายภาระ |
| 认领（词） | claim (a word) | การทวงคืน(คำ) |
| 同源宪法 | Cognate Constitution | ธรรมนูญคำร่วมเชื้อสาย |
| 同源词 | cognate | คำร่วมเชื้อสาย |
| 同源钩 | cognate hook | ตะขอคำร่วมเชื้อสาย |
| Decoder Card | Decoder Card | การ์ดถอดรหัส |
| 解码 | decode | ถอดรหัส |
| MT（Michel Thomas 法） | MT (Michel Thomas method) | วิธีมิเชล โทมัส (MT) |
| TPRS | TPRS | TPRS |
| CI（可理解输入） | comprehensible input (CI) | ข้อมูลป้อนที่เข้าใจได้ (CI) |
| FSRS | FSRS | FSRS |
| recast（重述纠错） | recast | การทวนเพื่อแก้ (recast) |
| 第二波（Assimil 制） | second wave (Assimil active phase) | คลื่นลูกที่สอง (แบบ Assimil) |
| 红线 / 红线自查 | red line / red-line self-check | เส้นต้องห้าม / การตรวจเส้นต้องห้าม |
| 四关校验（机械→双源→对抗→人工） | four-gate verification (mechanical→dual-source→adversarial→human) | การตรวจสี่ด่าน (กลไก→สองแหล่ง→ปฏิปักษ์→มนุษย์) |
| L3 验证 | L3 verification | การตรวจระดับ L3 |
| 范式表 | paradigm table | ตารางแจกรูป |
| 平台层元数据 | platform-layer metadata | ข้อมูลเมทาระดับแพลตฟอร์ม |
| 学生页 / 教师案 | student page / teacher's script | หน้านักเรียน / คู่มือครู |
| 利用率 | utilization rate | อัตราการใช้ประโยชน์ |

## 7. 梵语语法术语对照（中→英→泰）

> 泰语梵语学界术语以巴利/梵传统为主；不确定者标出待异源核。

| 中文 | English | ไทย |
|---|---|---|
| 连声 | sandhi | สนธิ |
| 词根 | root (dhātu) | ธาตุ (dhātu) |
| 词干 | stem | รูปเดิม / สเต็ม |
| a 词干 / ā 词干 / i 词干 | a-stem / ā-stem / i-stem | สเต็ม a / ā / i |
| 现在式 | present tense | ปัจจุบันกาล |
| 未完成过去 | imperfect | อตีตกาลไม่สมบูรณ์ (imperfect) |
| 主动态 / 中动态 / 被动态 | active / middle / passive voice | กรรตุวาจก / อาตมเนบท / กรรมวาจก |
| 人称（第一/二/三） | person (1st/2nd/3rd) | บุรุษ (ประถม/มัธยม/อุตตม) |
| 单数 / 双数 / 复数 | singular / dual / plural | เอกพจน์ / ทวิพจน์ / พหูพจน์ |
| 格 | case | การก / วิภักดิ์ |
| 阳性 / 阴性 / 中性 | masculine / feminine / neuter | ปุงลิงค์ / สตรีลิงค์ / นปุงสกลิงค์ |
| 前缀 | prefix (upasarga) | อุปสรรค |
| 元音 / 辅音 | vowel / consonant | สระ / พยัญชนะ |
| 浊音 / 清音 | voiced / voiceless | เสียงก้อง / เสียงไม่ก้อง |
| 送气 / 不送气 | aspirated / unaspirated | ธนิต / สิถิล |
| 卷舌音 | retroflex | เสียงม้วนลิ้น (retroflex) |
| anusvāra (ṃ) | anusvāra | นิคหิต / อนุสวาร |
| visarga (ḥ) | visarga | วิสรรค |
| repha (r-) | repha | เรผะ (repha) |
| ṇatva（n→ṇ） | ṇatva | ณัตวะ (n→ṇ) |
| 派生词（denom./caus.） | derivative (denominative/causative) | คำอนุพันธ์ |

## 8. 译后自检清单（每文档每语言）

- [ ] frontmatter：title 已翻、language 改对、加了 translated_from、status 括注已翻
- [ ] 所有 IAST／天城体／泰文词 逐一保留，无一被翻译或改字符
- [ ] 所有表格行列数＝原文；表内梵语形式原样
- [ ] 所有 `[[wikilink]]`、`[ ]`／`[x]`、规则编号（A1/C5…）、§号 原样
- [ ] 无精确百分比（数字红线）；「过半数」类质性表述语义保留
- [ ] 英语版：泰语钩都补了 (Thai: "…") 释义
- [ ] 段落数、标题层级与原文一一对应，无漏段
- [ ] 译文地道（泰语母语级／英语自然），非直译腔
