# Kale《A Higher Sanskrit Grammar》版權判定

**結論：公有領域，可自由使用。** 本判定基於原書印本的一手證據，
記錄於此以免將來反覆重査。

---

## 一、書目

> A HIGHER SANSKRIT GRAMMAR, FOR THE USE OF SCHOOLS AND COLLEGES,
> BY **LATE** MORESHWAR RA'MCHANDRA KA'LE, B.A.,
> Author of the ‘Sāhityasārasaṅgraha,’ &c. &c.
> SEVENTH EDITION, Revised and Enlarged.
> BOMBAY: GOPA'L NA'RA'YEN & Co.; BOOKSELLERS & PUBLISHERS,
> KALBADEVI ROAD, 1931. Price Rupees Four.

（標題頁，PDF p.3；渲染自
`/Volumes/Zeit/Claude/ocr/01_inputs/Sombat/Higher/621011 Higher Sanskrit Grammar, M.R. Kale, 7th Edition 7th edn.1931.pdf`）

## 二、關鍵證據

### 1. 標題頁署「LATE」——1931 年出版時作者已故

標題頁作者名前冠 "**LATE** MORESHWAR RA'MCHANDRA KA'LE"。這是 1931 年這一版
自己給出的陳述，屬一手證據。

### 2. 作者本人最後署名的序言為 1905 年

第三版序言末署：

> Girgaon, Bombay, 25th October, 1905. — **M. R. Kāle**

（OCR 全文 `complete.md` 第 287-300 行；原書序言部分）

故 Kale 卒年在 **1905 與 1931 之間**。

### 3. 第七版無具名修訂者，僅署「PUBLISHER」

第七版說明全文僅兩行：

> SEVENTH EDITION. — A reprint of the 6th Edition with some additions
> here and there. Bombay, 15-8-19XX. — **PUBLISHER**

未署任何修訂者姓名。故本書實質著作權人只有 Kale 一人；1931 這次印刷中
出版商「here and there」加的零星內容既未具名、亦無獨立創作性主張。

## 三、各法域判定

| 法域 | 保護期 | Kale 作品狀態 |
|---|---|---|
| **泰國**（用戶所在、kosa 主要讀者所在） | 作者卒後 50 年 | ✅ 公有領域（最遲自 1981 年起） |
| **印度**（原出版國） | 卒後 60 年 | ✅ 公有領域（最遲自 1991 年起） |
| 歐盟／英國等 | 卒後 70 年 | ✅ 公有領域（最遲自 2001 年起） |
| **美國** | 1978 年前出版：出版後 95 年 | ⏳ 1931 版於 **2027-01-01** 進入公有領域（本文件寫於 2026-07-25，尚差約 5 個月） |

美國那條是唯一的殘留項，且僅涉及 1931 這一次印刷本身；本書更早的各版
（初版、1905 年第三版、第六版）在美國早已是公有領域。

## 四、本項目的使用方式進一步降低了風險

`kale-thai/` 的 96 個語法點**不是** Kale 散文的翻譯：

- 規則陳述係以泰語自行撰寫，Kale 的分節（§）僅作**引用骨架**
- 例詞取自印本，但那些是梵語語法傳統上通用的標準例
  （`हरिस् + शेते`、`रामः + चिनोति`、`तत् + टीका` 之類），
  非 Kale 的原創表達
- 事實與規則本身不受版權保護；受保護的是表達，而表達已重寫

## 五、對 kosa 版權審計的影響

記憶 `project_kosa_licensing` 曾把「在版権整書 OCR」列為 🔴 RED。
**Kale 應從該名單移出**——它不是在版権作品。

⚠ 但這只解決 Kale 一本。同一 OCR 倉庫裏的其他書仍須逐本判定，
不可據此類推。判定要點：找標題頁的作者卒歿線索（「Late」「已故」）、
作者本人署名的序言年份、以及有無具名修訂者。

## 六、待 kale-thai 上線 kosa 時，把下面這條加進 credits colophon

放在 `corpus-site/templates/credits.html` 的語法／參考書組（若尚無該組，
可新建，i18n 鍵仿 `credits_grp_*` 命名）：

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

**現在不要加**——kale-thai 的內容尚未部署到 kosa，先加就等於聲明站上
用了它，那是不實陳述。

---

*判定日期 2026-07-25。依據：原書印本標題頁與各版序言（PyMuPDF 150 DPI 渲染逐頁核讀）。
未依賴 OCR 轉錄本作判定。*
