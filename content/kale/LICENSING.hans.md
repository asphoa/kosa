# Kale《A Higher Sanskrit Grammar》版权判定

**结论：公有领域，可自由使用。** 本判定基于原书印本的一手证据，
记录于此以免将来反复重查。

---

## 一、书目

> A HIGHER SANSKRIT GRAMMAR, FOR THE USE OF SCHOOLS AND COLLEGES,
> BY **LATE** MORESHWAR RA'MCHANDRA KA'LE, B.A.,
> Author of the ‘Sāhityasārasaṅgraha,’ &c. &c.
> SEVENTH EDITION, Revised and Enlarged.
> BOMBAY: GOPA'L NA'RA'YEN & Co.; BOOKSELLERS & PUBLISHERS,
> KALBADEVI ROAD, 1931. Price Rupees Four.

（标题页，PDF p.3；渲染自
`/Volumes/Zeit/Claude/ocr/01_inputs/Sombat/Higher/621011 Higher Sanskrit Grammar, M.R. Kale, 7th Edition 7th edn.1931.pdf`）

## 二、关键证据

### 1. 标题页署「LATE」——1931 年出版时作者已故

标题页作者名前冠 "**LATE** MORESHWAR RA'MCHANDRA KA'LE"。这是 1931 年这一版
自己给出的陈述，属一手证据。

### 2. 作者本人最后署名的序言为 1905 年

第三版序言末署：

> Girgaon, Bombay, 25th October, 1905. — **M. R. Kāle**

（OCR 全文 `complete.md` 第 287-300 行；原书序言部分）

故 Kale 卒年在 **1905 与 1931 之间**。

### 3. 第七版无具名修订者，仅署「PUBLISHER」

第七版说明全文仅两行：

> SEVENTH EDITION. — A reprint of the 6th Edition with some additions
> here and there. Bombay, 15-8-19XX. — **PUBLISHER**

未署任何修订者姓名。故本书实质著作权人只有 Kale 一人；1931 这次印刷中
出版商「here and there」加的零星内容既未具名、亦无独立创作性主张。

## 三、各法域判定

| 法域 | 保护期 | Kale 作品状态 |
|---|---|---|
| **泰国**（用户所在、kosa 主要读者所在） | 作者卒后 50 年 | ✅ 公有领域（最迟自 1981 年起） |
| **印度**（原出版国） | 卒后 60 年 | ✅ 公有领域（最迟自 1991 年起） |
| 欧盟／英国等 | 卒后 70 年 | ✅ 公有领域（最迟自 2001 年起） |
| **美国** | 1978 年前出版：出版后 95 年 | ⏳ 1931 版于 **2027-01-01** 进入公有领域（本文档写于 2026-07-25，尚差约 5 个月） |

美国那条是唯一的残留项，且仅涉及 1931 这一次印刷本身；本书更早的各版
（初版、1905 年第三版、第六版）在美国早已是公有领域。

## 四、本项目的使用方式进一步降低了风险

`kale-thai/` 的 96 个语法点**不是** Kale 散文的翻译：

- 规则陈述系以泰语自行撰写，Kale 的分节（§）仅作**引用骨架**
- 例词取自印本，但那些是梵语语法传统上通用的标准例
  （`हरिस् + शेते`、`रामः + चिनोति`、`तत् + टीका` 之类），
  非 Kale 的原创表达
- 事实与规则本身不受版权保护；受保护的是表达，而表达已重写

## 五、对 kosa 版权审计的影响

记忆 `project_kosa_licensing` 曾把「在版権整书 OCR」列为 🔴 RED。
**Kale 应从该名单移出**——它不是在版権作品。

⚠ 但这只解决 Kale 一本。同一 OCR 仓库里的其他书仍须逐本判定，
不可据此类推。判定要点：找标题页的作者卒殁线索（「Late」「已故」）、
作者本人署名的序言年份、以及有无具名修订者。

## 六、待 kale-thai 上线 kosa 时，把下面这条加进 credits colophon

放在 `kosa-site/templates/credits.html` 的语法／参考书组（若尚无该组，
可新建，i18n 键仿 `credits_grp_*` 命名）：

```html
<li><strong>M. R. Kale, <em>A Higher Sanskrit Grammar</em></strong>, 7th ed.,
  Bombay: Gopāl Nārāyen &amp; Co., 1931 — <span class="lic pd">public domain</span>
  <br><span class="muted">Author deceased before this edition (title page reads
  “Late M. R. Kale”; his last signed preface is dated 1905); 7th ed. is a
  publisher’s reprint with no named reviser. Public domain in Thailand
  (life+50), India (life+60) and life+70 jurisdictions; the 1931 printing
  enters US public domain 2027-01-01.
  The Thai grammar points on this site are original expositions written by
  {{ SITE_AUTHOR }} using Kale’s section numbering as a citation scheme —
  © {{ SITE_AUTHOR }}, <span class="lic">CC BY-NC-SA 4.0</span> — not a
  translation of Kale’s prose.</span></li>
```

**现在不要加**——kale-thai 的内容尚未部署到 kosa，先加就等于声明站上
用了它，那是不实陈述。

---

*判定日期 2026-07-25。依据：原书印本标题页与各版序言（PyMuPDF 150 DPI 渲染逐页核读）。
未依赖 OCR 转录本作判定。*
