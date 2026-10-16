"""內容版權清冊——**分類與鎖定共用的單一權威來源**。

為什麼有這個文件
------------------------------------------------
2026-08-01 第一輪修復時，「哪些內容要鎖」是直接寫在 `roles.py` 的三個 frozenset 裏的，
只有 slug、沒有依據。這樣有兩個問題：

1. 依據散在 Obsidian 審計報告裏，代碼側看不到，改的人無從判斷某項該不該留；
2. 「鎖不鎖」與「報表怎麼分類」如果各維護一份清單，遲早兜不上——
   典型下場是報表說某本沒問題、實際卻鎖着（或反過來，更糟）。

所以本文件是**唯一一份逐項清冊**：每項帶 `status`（三分類）＋ `basis`（版權依據）
＋可選 `caveat`（未履行義務／待核事項）。

- `roles.RESTRICTED_*` 由本文件 **派生**（`restricted_slugs()`），不再手寫；
- `/reports/content` 報表也讀本文件渲染。

改動內容時只需改這裏一處，鎖定與報表自動同步。

三分類（對應 260709a 版権審計的 🔴 / 🟢 / 🟢-原創）
------------------------------------------------
- ``RESTRICTED``：在版權、無許可 → creator/admin 之外一律 404。
- ``CLEAR``：公有領域，或開放授權且照原樣使用、義務已履行的第三方內容。
  帶 ``caveat`` 的仍算 CLEAR，但報表會單獨標出「有待辦」。
- ``AI``：我們自己做的東西——原創教材、AI 翻譯、AI 合成音頻、OCR 校理文本。
  與 CLEAR 的區別是「自製」而非「照搬第三方」。

依據來源＝Obsidian `000_Claude/40_網站與平台/260709a-kosa版権審計-分級清單與處置.md`。
本文件只負責落地，不重做法律判斷；審計改判時同步改這裏。
"""
import json

from . import config

RESTRICTED = "restricted"
CLEAR = "clear"
AI = "ai"

STATUS_ORDER = [RESTRICTED, CLEAR, AI]

# 「已審核、可放行」的狀態集合——**判斷極性的唯一開關**。
#
# 2026-08-07 極性反轉：舊邏輯是「只有 status == RESTRICTED 才擋」，於是
#   ① 明確標成 UNCLASSIFIED 的、② 根本沒寫進本文件的 slug
# 一律當成「已放行、任何登入用戶可見」——**預設放行**。版權審核是這個站的存續級
# 風險，預設方向錯了：下一次 OCR 產線落一批新書進 CONTENT_ROOT，沒人記得補清冊，
# 它們當天就對全體學生可讀，而且沒有任何一處會報錯。
#
# 現在反過來：**只有列在這裏且狀態命中 RELEASED 的才放行**，其餘（含未登記）一律受限。
# 漏登記的後果從「悄悄泄出去」變成「看不到，去補清冊」——錯的方向從此是安全的那邊。
#
# ⚠ 為什麼是兩個狀態而不是一個：CLEAR＝第三方但版權沒問題（公有領域／開放授權），
#   AI＝我們自製（原創教材、AI 翻譯、OCR 校理層）。兩者都是「審過、可公開」，
#   只是來源不同——把 AI 漏掉會當場鎖掉 MW 泰譯、Héritage 英/泰對齊層、膠囊庫、
#   /learn 全部課頁等 13 項自家內容。RESTRICTED 與 UNCLASSIFIED 都不在集合裏。
RELEASED = frozenset({CLEAR, AI})

# 三分類的展示標籤（zh / en / th），報表模板用。
STATUS_LABELS = {
    RESTRICTED: {"zh": "有版權問題", "en": "Restricted", "th": "มีปัญหาลิขสิทธิ์"},
    CLEAR:      {"zh": "無問題", "en": "Clear", "th": "ไม่มีปัญหา"},
    AI:         {"zh": "我們自己生成", "en": "Our own / AI-generated", "th": "ผลิตเอง / AI"},
}

UNCLASSIFIED = "unclassified"   # 清冊裏查不到的新內容，報表單列一區提醒補分類


def entry(status, basis, caveat=None, projects=()):
    """造一條清冊記錄。報表為動態內容（如膠囊庫逐篇）現造記錄時也用它。

    ``projects``（2026-08-01 第四輪新增）：把本項目開放給哪些 **worker 專案**。
    默認空清單＝不對任何 worker 開放，只有 creator/admin 看得見——與加這欄之前
    的行為完全一致，所以這欄空着時整套 worker 機制是不生效的。

    要讓某項對某專案的工作人員可見，需要**兩邊都改、取交集**：
      ① 這裏填 ``projects=["專案id"]``（內容側的事實，屬代碼庫）；
      ② `/opt/kosa/kosa.env` 的 `KOSA_PROJECTS` 把人加進同一個專案 id
         （人事，屬部署配置，改完 restart 即可，不用改代碼）。
    只做 ① 沒人看得到；只做 ② 那人一項也看不到。詳見 config.py 的說明。
    """
    return {"status": status, "basis": basis, "caveat": caveat,
            "projects": frozenset(projects)}


_e = entry   # 下面幾百行表格用短名，讀起來才不會被樣板字擠掉重點


# ============================================================
#  詞典（dict）——對應 dict_catalog.json 的 dicts 鍵
# ============================================================

DICTS = {
    # ── 🔴 R2/R3 在版權 ──────────────────────────────────────
    "royal_institute_2011": _e(
        RESTRICTED,
        "R3。ORST 持版權，泰國政府出版物不視為公有（著作權法 §7 只排除法律/判決類），"
        "保護至 ~2063；源 GitHub 倉庫無 LICENSE、爬取所得，零轉授權。"),
    "apte_practical_1957": _e(
        RESTRICTED, "R2。Prasad Prakashan 修訂版自帶新版權；DSAL 頁面印有 © 聲明。"),
    "apte_practical_1957_th": _e(
        RESTRICTED, "R2。底本 Apte 1957 在版權 → 泰譯＝其派生作品，需 Prasad Prakashan 許可。"),
    "edgerton_buddhist_hybrid_1953": _e(
        RESTRICTED, "R2。Yale UP 1953，有版權 notice，續期則保護至 2048。"),
    "stchoupak_dictionnaire_1959": _e(
        RESTRICTED, "R2。Renou 歿 1966 → 法國 life+70 保護至 2036。"),
    "mani_puranic_encyclopedia_1975": _e(
        RESTRICTED, "R2。Motilal 1975；印度 life+60 ＋ 出版社版權。"),
    "mehendale_mahabharata_cultural_index_1993": _e(
        RESTRICTED, "R2。Mehendale 歿 2020 → 保護至 ~2080。"),
    "meulenbeld_sanskrit_plants_1974": _e(
        RESTRICTED, "R2。荷蘭 life+70 → ~2087。"),
    "sharma_gupta_inscriptions_names_1978": _e(
        RESTRICTED, "R2。1978，印度 life+60。"),
    "sircar_indian_epigraphical_glossary_1966": _e(
        RESTRICTED, "R2。Motilal 1966；Sircar 歿 1985 → ~2045。"),

    # ── 🟢 公有領域辭書（1929 前出版）────────────────────────
    "monier_williams_1899": _e(CLEAR, "1899 出版，公有領域；數字化層 CDSL（BY-NC-SA 3.0，已署名）。"),
    "monier_williams_1872": _e(CLEAR, "1872 出版，公有領域；數字化層 CDSL。"),
    "monier_williams_english_1851": _e(CLEAR, "1851 出版，公有領域；數字化層 CDSL。"),
    "apte_practical_1890": _e(CLEAR, "1890 出版（未修訂版），公有領域；數字化層 CDSL。"),
    "apte_student_english_sanskrit_1884": _e(CLEAR, "1884 出版，公有領域；數字化層 CDSL。"),
    "cappeller_english_1891": _e(CLEAR, "1891 出版，公有領域；數字化層 CDSL。"),
    "cappeller_woerterbuch_1887": _e(CLEAR, "1887 出版，公有領域；數字化層 CDSL。"),
    "macdonell_practical_1893": _e(CLEAR, "1893 出版，公有領域；數字化層 CDSL。"),
    "benfey_1866": _e(CLEAR, "1866 出版，公有領域；數字化層 CDSL。"),
    "goldstuecker_1856": _e(CLEAR, "1856 出版，公有領域；數字化層 CDSL。"),
    "wilson_1832": _e(CLEAR, "1832 出版，公有領域；數字化層 CDSL。"),
    "vaidya_standard_1889": _e(CLEAR, "1889 出版，公有領域；數字化層 CDSL。"),
    "yates_1846": _e(CLEAR, "1846 出版，公有領域；數字化層 CDSL。"),
    "lanman_sanskrit_reader_1884": _e(CLEAR, "1884 出版，公有領域；數字化層 CDSL。"),
    "borooah_english_sanskrit_1877": _e(CLEAR, "1877 出版，公有領域；數字化層 CDSL。"),
    "boehtlingk_roth_grosses_1855": _e(CLEAR, "1855–1875 出版（PW 大詞典），公有領域；數字化層 CDSL。"),
    "boehtlingk_kuerzere_fassung_1879": _e(CLEAR, "1879–1889 出版（pw 節縮本），公有領域；數字化層 CDSL。"),
    "grassmann_woerterbuch_rigveda_1873": _e(CLEAR, "1873 出版，公有領域；數字化層 CDSL。"),
    "schmidt_nachtraege_1928": _e(CLEAR, "1928 出版（1929 前），公有領域；數字化層 CDSL。"),
    "burnouf_dictionnaire_1866": _e(CLEAR, "1866 出版，公有領域；數字化層 CDSL。"),
    "bopp_glossarium_1847": _e(CLEAR, "1847 出版，公有領域；數字化層 CDSL。"),
    "aufrecht_catalogus_catalogorum_1891": _e(CLEAR, "1891 出版，公有領域；數字化層 CDSL。"),
    "macdonell_keith_vedic_index_1912": _e(CLEAR, "1912 出版，公有領域（審計 🟢 明列）。"),
    "soerensen_mahabharata_names_1904": _e(CLEAR, "1904 出版，公有領域。"),
    "vidyasagara_shabda_sagara_1900": _e(CLEAR, "1900 出版，公有領域。"),
    "shabdakalpadruma_1886": _e(CLEAR, "1886 出版，公有領域（古典 kośa）。"),
    "vacaspatya_1873": _e(CLEAR, "1873 出版，公有領域（古典 kośa）。"),
    "halayudhakosha": _e(CLEAR, "Halāyudha，10 世紀古典 kośa，文本公有領域。"),
    "abhidhanacintamani": _e(CLEAR, "Hemacandra，12 世紀古典 kośa，文本公有領域。"),
    "abhidhanacintamani_parisistha": _e(CLEAR, "同上，Pariśiṣṭa 部分。"),
    "abhidhanacintamani_silonchha": _e(CLEAR, "同上，Śilonchha 部分。"),
    "boehtlingk_kvn_nachtraege_2022": _e(
        CLEAR,
        "底本 Böhtlingk 公有領域；2022 的 KVN 補遺整理＝CDSL 數字化層，"
        "CC BY-NC-SA 3.0，署名 Cologne 且本站非商業、派生同許可 → 義務已履行。"),

    # ── 🟢 Huet Héritage（LGPLLR，弱 copyleft，可嵌入）──────
    "huet_heritage_native": _e(
        CLEAR, "Gérard Huet, Héritage du Sanskrit，LGPLLR；保留其許可與署名即可自由嵌入。"),
    "huet_heritage_aligned": _e(
        CLEAR, "同上，本站只做 IAST 對齊重排，未改內容；LGPLLR 署名已列於 /credits。"),

    # ── 🟡 待核作者歿年（審計自陳未定案，先按可用處理並標註）──
    "fris_sanskrit_czech_russian": _e(
        CLEAR,
        "審計列 AMBER：Oldřich Friš 歿 1955，捷克 life+70 → 2026-01-01 起應已 PD。",
        caveat="審計原文標「待核作者歿年」；歿年若有出入需重判。"),
    "dikshitar_purana_index_1951": _e(
        CLEAR,
        "審計列 AMBER：Dikshitar 歿 1953，印度 life+60 → 已 PD。",
        caveat="審計原文標「在泰/印已 PD 或待核」，未逐項定案。"),
    "ramasubba_sastri_krdantarupamala_1965": _e(
        CLEAR,
        "審計列 AMBER：1965，泰國 life+50 下多半已 PD。",
        caveat="作者歿年未核；歐美讀者視角下風險未清，建議補查後定案。"),

    # ── 🟢 我們自己生成 ──────────────────────────────────────
    "monier_williams_1899_th": _e(
        AI,
        "底本 MW-1899 為公有領域 → 我們的 AI 泰譯本由我們持版權（禮節上署名 Cologne）。"
        "19.16 萬條，Gemini 全量翻譯 ＋ 結構化 QC。"),
    "boehtlingk_roth_grosses_1855_en": _e(
        AI,
        "底本 PW 1855–1875 為公有領域（Böhtlingk 歿 1904、Roth 歿 1895）→ 德→英全文為"
        "我們自製的 AI 譯本，版權在我們。⚠ 與 MW 泰譯不同的是：本本派生自 CDSL "
        "csl-orig v02 數字化層（CC BY-NC-SA 3.0），派生作品的署名／非商業／相同方式"
        "共享三項義務是**實質義務而非禮節**——本站已署名 Cologne、非商業、原創層同採"
        "BY-NC-SA，故已履行。"),
    "boehtlingk_roth_grosses_1855_bi": _e(
        AI,
        "同上（德英對照版）。並排顯示的德語原文屬公有領域底本，英譯為我們自製；"
        "CDSL 數字化層的 BY-NC-SA 3.0 義務同樣已履行。"),
    "huet_heritage_aligned_en": _e(
        AI, "Huet 詞條（LGPLLR）之上我們自製的英文對齊層；保留 Huet 署名與許可。"),
    "huet_heritage_aligned_th": _e(
        AI, "Huet 詞條（LGPLLR）之上我們自製的泰文翻譯層；保留 Huet 署名與許可。"),
}


# ============================================================
#  OCR 整書（book）——對應 catalog.json 的 books 鍵
# ============================================================

BOOKS = {
    # ── 🔴 R1 歐美在版權 ────────────────────────────────────
    "Goldman_Devavanipravesika": _e(
        RESTRICTED, "R1。Goldman 1999, UC Berkeley；作者健在，© 至 2094+。"),
    "Ruppel_Cambridge_Intro": _e(
        RESTRICTED, "R1。Ruppel 2017, CUP；作者健在，出版社活躍。"),
    "Pancatantra_Olivelle": _e(
        RESTRICTED, "R1。Olivelle 譯 2006, OUP；譯本自帶新版權，譯者健在——審計判風險最高。"),
    "Salomon_Indian_Epigraphy": _e(
        RESTRICTED, "R1。Salomon 1998, OUP；作者健在。"),
    "Deshpande_Sanskrit_Primer": _e(
        RESTRICTED, "R1。Deshpande 1999, U Michigan；作者健在。"),
    "Mayrhofer_Sanskrit_Grammar_Alabama_1972": _e(
        RESTRICTED, "R1。Mayrhofer 歿 2011 ＋ Ford 譯本自帶版權。"),
    "Mayrhofer_Sanskrit_Grammatik_German": _e(
        RESTRICTED, "R1。1978；Mayrhofer 歿 2011。"),
    "Mayrhofer_BandI": _e(
        RESTRICTED, "R1。EWAia Band I 1992, Carl Winter；歿 2011，出版社活躍。"),
    "Mayrhofer_BandII": _e(
        RESTRICTED, "R1。EWAia Band II 1996, Carl Winter。"),
    "Goto_2013": _e(
        RESTRICTED, "R1。Gotō, Old Indo-Aryan Morphology 2013；作者健在。"),
    "tys": _e(
        RESTRICTED, "R1。Coulson, Teach Yourself Sanskrit 2003 修訂版（Gombrich & Benson 修訂自帶新版權）。"),
    "assimil": _e(
        RESTRICTED, "R1。Balbir, Le sanskrit (Assimil) 2013；作者健在，Assimil 活躍。"),
    "spoken_sanskrit": _e(
        RESTRICTED, "R1。Chaturvedi, Spoken Sanskrit 1995；現代作品。"),

    # ── 🔴 R1 泰文教材（泰國 life+50，均為現代書）──────────
    "BeginningSanskrit1_Ravi_Thai": _e(
        RESTRICTED, "R1。เริ่มเรียนภาษาสันสกฤต ๑（ระวี จันทร์ส่อง），現代泰文書。"),
    "Sanskrit_Basic_MCRU": _e(
        RESTRICTED, "R1。สันสกฤตพื้นฐาน（มหาจุฬาลงกรณราชวิทยาลัย），現代泰文書。"),
    "Sanskrit_LitHistory_Thai": _e(
        RESTRICTED, "R1。ประวัติวรรณคดีสันสกฤต，現代泰文書。"),
    "SKT_Thai_1-5": _e(RESTRICTED, "R1。แบบเรียนภาษาสันสกฤต（ศ. วิสุทธ์），現代泰文教材。"),
    "SKT_Thai_6-10": _e(RESTRICTED, "R1。同上。"),
    "SKT_Thai_11-15": _e(RESTRICTED, "R1。同上。"),
    "SKT_Thai_16-20": _e(RESTRICTED, "R1。同上。"),
    "SKT_Thai_21-25": _e(RESTRICTED, "R1。同上。"),
    "SKT_Thai_26-30": _e(RESTRICTED, "R1。同上。"),
    "SKT_Thai_31-34": _e(RESTRICTED, "R1。同上。"),

    # ── 🔴 St James 教材的 OCR 全文版（2026-08-01 第二輪補鎖）──
    # ⚠ 第一輪只鎖了 html_books 裏的泰語互動學習版（*_TH），這 7 個 OCR 全文目錄
    #   同屬審計 R1 的「St James 教材 7 本」，卻仍對 student 開放——同一批書、
    #   兩套 slug，鎖了一套漏了一套。
    "StJames_Stories_of_Krishna_1": _e(
        RESTRICTED, "R1。St James School ~1997 倫敦，機構版權，UK life+70。（OCR 全文版）"),
    "StJames_Stories_of_Krishna_2": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),
    "StJames_Story_of_Rama_1": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),
    "StJames_Story_of_Rama_2": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),
    "StJames_Mahabharata_1": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),
    "StJames_Mahabharata_2": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),
    "StJames_Mahabharata_3": _e(RESTRICTED, "R1。同上。（OCR 全文版）"),

    # ── 🔴 2026-08-01 用戶拍板補鎖：歐美仍受保護、審計未判 RED 者 ──
    "Renou_Grammaire_Vedique": _e(
        RESTRICTED,
        "審計附錄：Renou《Grammaire védique》1952，Renou 歿 1966 → 法國/歐盟 life+70 "
        "保護至 2036。泰國 life+50 下已 PD，但對歐美讀者仍受保護 → 用戶拍板從嚴鎖定。"),
    "Hauschild_Register": _e(
        RESTRICTED,
        "審計附錄：Hauschild 1964，歿 1972 → 歐盟 life+70 保護至 2042。"
        "泰國已 PD、歐美未 PD → 從嚴鎖定。"),
    "Wackernagel_BandII2": _e(
        RESTRICTED,
        "審計附錄：AiG II,2（1957），Debrunner 歿 1958 → 歐盟保護至 2028；"
        "美國 1957 有 notice 亦仍在保護期 → 從嚴鎖定。"),

    # ── 🔴 版本存疑，先鎖後查（用戶選「先鎖」而非「先查」）──
    "Stenzler_Elementarbuch_1868": _e(
        RESTRICTED,
        "審計 🟢 條目自帶警告「⚠須確認供的是早期版非近代修訂版」。"
        "Stenzler 1868 底本已 PD，但近代修訂版（Pischel/Geldner 續修至 20 世紀）另有版權；"
        "本站這一份是哪個印次未核 → 用戶決定先按受限處理。",
        caveat="待核：核實所供 PDF 的實際版次／印次；若確為 1868 早期版可改判 CLEAR。"),
    "Kalidasa_Meghaduta_Kale_1947": _e(
        RESTRICTED,
        "審計 🟢 寫的是「Kale《Meghadūta》1926 版底 PD」，但本站目錄名標 1947——"
        "1947 印次的注釋/導論若有增補則自帶版權，且 Kale 歿年未核。"
        "版本對不上 → 用戶決定先按受限處理。",
        caveat="待核：確認本站這一份是 1926 版重印還是 1947 增訂版；前者可改判 CLEAR。"),

    # ── 🟢 公有領域 ──────────────────────────────────────────
    "Lanman_Sanskrit_Reader_1884": _e(CLEAR, "1884 出版，公有領域（審計 🟢 明列）。"),
    "Buhler_Leitfaden_1883": _e(CLEAR, "Bühler 1883，公有領域（審計 🟢 明列）。"),
    "Wackernagel_BandI": _e(CLEAR, "AiG Band I 1896，公有領域（審計 🟢 明列）。"),
    "Wackernagel_BandII1": _e(
        CLEAR, "AiG II,1（1930）；審計附錄：自 2026-01-01 起美國亦入公有領域。"),
    "Wackernagel_BandIII": _e(
        CLEAR, "AiG III（1930）；同上，2026-01-01 起美國亦入公有領域。"),
    "Perry_A_Sanskrit_Primer": _e(CLEAR, "Perry 1936；審計 🟢 明列為公有領域書。"),
    "Higher_Sanskrit_Grammar_MR_Kale": _e(
        CLEAR, "Kale《Higher Sanskrit Grammar》1894 底本已 PD（審計 🟢 明列）。"),
}


# ============================================================
#  HTML 學習版（html_book）——對應 catalog.json 的 html_books 鍵
# ============================================================

_STJAMES_TH_BASIS = (
    "R1。St James School 教材 ~1997 倫敦，機構版權，UK life+70；"
    "整書供學生正是審計點名的核心暴露。本泰語互動學習版為其派生。")

HTML_BOOKS = {
    "Goto_2013": _e(RESTRICTED, "R1。Gotō 2013 核定閱讀版；沿用整書限制，含 HTML、EPUB、PDF 與校訂記錄。"),
    "StJames_Stories_of_Krishna_1_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Stories_of_Krishna_2_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Story_of_Rama_1_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Story_of_Rama_2_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Mahabharata_1_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Mahabharata_2_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
    "StJames_Mahabharata_3_TH": _e(RESTRICTED, _STJAMES_TH_BASIS),
}


# ============================================================
#  /refs 語義檢索語料（section 級，非 item 級）
# ============================================================
#  審計 R4：十本參考書的片段檢索。用戶拍板整個板塊鎖起來，故 views_refs.py 三個
#  路由全掛 roles.restricted_content_only（＝admin **或**後台逐一授權的帳號，
#  見 roles.has_restricted_access）；導航入口同步由 access.RESTRICTED_SECTIONS 隱藏。
#  此處僅供報表逐本說明。
#  （其中 4 本本身已 PD，但功能整體鎖定，故一併列在受限區並註明。）
#
#  ⚠ 260803 當天這裏一度與代碼脫節：白天有一次提交把三個路由改成 login_required
#  （為 MoU 演示放開給所有登入帳號），本註釋卻沒跟着改，於是「文檔說鎖着、實際敞
#  着」——正是 08-01 覆盤點名的那種漂移。當晚已收回並補上本段。改門檻請連這裏一起改。

REFS_SECTION_BASIS = (
    "審計 R4：10 部二手參考書的語義檢索片段（13,954 塊）。多數為 all-rights-reserved "
    "現代語法/詞源書，暴露程度取決於返回片段量（片段長度上限尚未實現在代碼裏）；"
    "整個 /refs 板塊鎖到 admin／經後台逐一授予內容權限的帳號。")

REFS_BOOKS = {
    "Mayrhofer_BandI": _e(RESTRICTED, "EWAia I 1992, Carl Winter；在版權（同 R1）。2,325 塊。"),
    "Mayrhofer_BandII": _e(RESTRICTED, "EWAia II 1996, Carl Winter；在版權（同 R1）。2,353 塊。"),
    "Salomon_Indian_Epigraphy": _e(RESTRICTED, "Salomon 1998, OUP；在版權（同 R1）。1,628 塊。"),
    "Renou_Grammaire_Vedique": _e(RESTRICTED, "Renou 1952；歿 1966，歐盟保護至 2036。775 塊。"),
    "Wackernagel_BandII2": _e(RESTRICTED, "AiG II,2 1957；Debrunner 歿 1958，歐盟保護至 2028。668 塊。"),
    "Kalidasa_Meghaduta_Kale_1947": _e(RESTRICTED, "Kale 1947 印次，版本存疑，先按受限處理。863 塊。"),
    "Lanman_Sanskrit_Reader_1884": _e(
        CLEAR, "1884，本身已公有領域；隨 /refs 板塊一併鎖定，非因其自身版權。4,465 塊。"),
    "Wackernagel_BandI": _e(
        CLEAR, "AiG I 1896，已公有領域；隨板塊鎖定。278 塊。"),
    "Wackernagel_BandII1": _e(
        CLEAR, "AiG II,1 1930，2026 起美國亦 PD；隨板塊鎖定。274 塊。"),
    "Wackernagel_BandIII": _e(
        CLEAR, "AiG III 1930，2026 起美國亦 PD；隨板塊鎖定。325 塊。"),
}


# ============================================================
#  非 slug 的第三方資源與自製資產（報表第三塊，逐項列許可與義務）
# ============================================================
#  這些不是「一本書一個 slug」的東西（語法分析層、音頻、字體、數據集…），
#  無法從目錄掃出來，故在此聲明。改動上游來源時同步改這裏。

RESOURCES = [
    # ── 🔴 尚未處置的在版權數據 ─────────────────────────────
    {"key": "loanwords_th_defs", "name": "泰-梵借詞表的泰文釋義欄（gloss_th / JSON th 欄）",
     **_e(RESTRICTED,
          "R3 株連：這批逐字釋義與皇家學術院詞典 2011 同源（chameleonTK 爬取），"
          "ORST 版權完整。審計曾提「刪除逐字定義、只留哪個泰詞源自哪個梵詞」的重建方案，"
          "用戶 2026-08-01 選了另一條：**不刪不洗，整份鎖進 admin/creator**，"
          "與其餘在版權內容一視同仁。",
          caveat="2026-08-01 第四輪已補齊，四個出口全數處置："
                 "① /learn 的 JSON 按路徑攔在 before_request（6 個公開 URL 全 404）；"
                 "② /loanwords 瀏覽頁與 ③ /loanwords/review 校對頁的 gloss_th 在視圖層"
                 "剝成空串（搜索匹配欄位一併剔除，免留查詢 oracle）；"
                 "④ /loanwords/download 對無權者按欄刪除 gloss_th 後重寫 CSV"
                 "（其餘九欄非 ORST 數據，故不整檔 404）。"
                 "四處共用 roles.can_view_item(\"loanwords_th_defs\", \"resource\")，"
                 "把本項的 projects 標進某個 worker 專案即可同時對該工作人員解鎖。")},

    # ── 🟢 開放授權、義務已履行的第三方 ────────────────────
    {"key": "dcs", "name": "DCS 逐詞語法分析（Reader ~270 部）",
     **_e(CLEAR, "Digital Corpus of Sanskrit (Oliver Hellwig)，CC BY 4.0——僅需署名，無 NC/SA。"
                 "/credits 已列持久署名行 → 義務已履行。")},
    {"key": "cdsl", "name": "CDSL 詞典數字化層（dict.sqlite / MDX 的掃描與 XML）",
     **_e(CLEAR, "CC BY-NC-SA 3.0（© The Sanskrit Library & Thomas Malten）。"
                 "已署名 Cologne、本站非商業、派生同許可分發 → 義務已履行。"
                 "⚠ 徽章範圍已收窄為「僅覆蓋公有領域辭書的數字化層」，不蓋在版權源典上。")},
    {"key": "huet", "name": "Huet, Héritage du Sanskrit ＋衍生變格變位表",
     **_e(CLEAR, "LGPLLR（LGPL 式弱 copyleft）。保留 Huet 許可與署名即可嵌入更大站點 → 已履行。")},
    {"key": "cbeta", "name": "CBETA 漢傳佛典",
     **_e(CLEAR, "CC BY-NC-SA 3.0 TW。署名 CBETA ＋原始版權、非商業、同許可、保留版本記、不改動 → 已履行。")},
    {"key": "suttacentral", "name": "SuttaCentral（Sujato 英譯 ＋ Mahāsaṅgīti 巴利）",
     **_e(CLEAR, "CC0，無條件——審計評為最優。",
          caveat="須確認巴利讀本用的確是 Sujato 譯；若混入 Bhikkhu Bodhi/Wisdom 譯文則為 NC-ND，另判。")},
    {"key": "mmk_batchelor", "name": "MMK 英譯（Batchelor / WisdomLib）",
     **_e(CLEAR, "CC BY-NC-SA 3.0。署名 Batchelor ＋ WisdomLib、非商業、派生同許可 → 已履行。")},
    {"key": "bodhisvara", "name": "BodhiSvara MMK 真人誦讀（~27 mp3）",
     **_e(CLEAR, "CC BY-NC-ND 4.0。可原樣托管串流、非商業、署名 Prof. Kashinath Nyaupane。"
                 "禁改＝只能整章播放，本站已按章播放 → 已履行。")},
    {"key": "gretil", "name": "GRETIL 梵語原文",
     **_e(CLEAR, "條款＝限學術非商業 ＋ 禮節署名；文本本身為古籍公有領域 → 已滿足。")},
    {"key": "itihasa_vidyut_aksharamukha", "name": "Itihasa / Vidyut / Aksharamukha",
     **_e(CLEAR, "Apache-2.0 / MIT / AGPL（僅軟件，轉寫輸出自由）→ 無障礙。")},

    # ── 🟡 開放授權但義務未完成／須隔離 ────────────────────
    {"key": "fonts_ofl", "name": "打包字體 Gentium Plus / Charis SIL / Noto",
     **_e(CLEAR, "SIL OFL 1.1：可自由打包再分發，但須隨字體附 OFL 全文 ＋ SIL 版權聲明。",
          caveat="⚠ 義務未完成：字體目錄仍缺 OFL.txt（審計待辦 #3，本輪未動）。")},
    {"key": "mitra_parallel", "name": "MITRA-parallel 對齊數據集",
     **_e(CLEAR, "CC BY-SA 4.0（非 NC）。署名 Dharmamitra ＋ ShareAlike。",
          caveat="⚠ 與站點 BY-NC-SA 池不兼容，須作為獨立署名資產隔離，不可併入本站「改編作」。")},
    {"key": "stroke_order", "name": "Wikimedia 筆順 GIF 派生中線（stroke-order.js）",
     **_e(CLEAR, "Opiaterein = CC BY 3.0；JackPotte = CC BY-SA 3.0/GFDL。已署名。",
          caveat="⚠ BY-SA 部分派生數據須以 BY-SA 分發並隔離。")},
    {"key": "wiktionary_glosses", "name": "借詞表英文注（含 Wiktionary 殘留）",
     **_e(CLEAR, "Wiktionary CC BY-SA ＋ GFDL。",
          caveat="⚠ 須署名 Wiktionary ＋ ShareAlike，或剝離該欄；目前兩者皆未做。")},

    # ── 🟢 我們自己生成 ────────────────────────────────────
    {"key": "capsule", "name": "膠囊庫教學法教材（三語）",
     **_e(AI, "我們的原創教材，你持版權，CC BY-NC-SA 4.0 自由發布。逐篇見下方膠囊庫清單。")},
    {"key": "decoder", "name": "Decoder 卡 · 結晶課 · vocab/morph 教學注",
     **_e(AI, "審計 🟢「你的原創」子區塊明列；你持版權。")},
    {"key": "learn_lessons", "name": "/learn 學期一全集 40 課頁（中英泰）",
     **_e(AI, "原創課程內容 ＋ AI 三語化；你持版權。")},
    {"key": "matcha_audio", "name": "Matcha-TTS 合成音頻（Gītā 第二章、Nala、課句、字母音）",
     **_e(AI, "底本梵語古籍 PD ＋ Matcha 引擎 MIT ＋ 機器輸出版權極薄 → 作為自有資產自由使用。")},
    {"key": "ocr_text", "name": "OCR 校理文本（公有領域書的雙源互校成品）",
     **_e(AI, "對 PD 底本的數字化與校理成果，屬本站原創編輯層；底本本身無版權障礙。")},
    {"key": "site_code", "name": "站點代碼與 UI 文案",
     **_e(AI, "你持版權；審計建議代碼另立 AGPL-3.0 或 MIT，與內容許可分開。")},
    {"key": "nala_reader", "name": "Nala 初學閱讀版（MBh 3.49–78 全 943 頌）",
     **_e(AI, "文本 PD ＋ 語法分析 DCS(BY 4.0) ＋ 英譯自製 → 無第三方障礙。")},
    {"key": "vector_search", "name": "梵語語義檢索（MITRA-E 嵌入 DCS）",
     **_e(AI, "我們自建的索引；底層 DCS 為 BY 4.0，MITRA 模型輸出依 Gemma Terms 已署名。")},
]


# ============================================================
#  派生視圖（roles.py 與報表共用）
# ============================================================

# RESOURCES 是 list（報表要保序），但存取控制要按 key 查 → 另建索引。
# 這樣「非 slug 的資源」（借詞泰文釋義欄等）也能走與詞典/整書同一套受限判斷，
# 而不是在 access.py 裏寫死一條特例路徑。kind 名 "resource"。
RESOURCES_BY_KEY = {r["key"]: r for r in RESOURCES}

_KIND_TABLES = {
    "dict": DICTS,
    "book": BOOKS,
    "html_book": HTML_BOOKS,
    "resource": RESOURCES_BY_KEY,
}


def table(kind):
    """某內容種類的完整清冊（slug → {status, basis, caveat, projects}）。"""
    return _KIND_TABLES.get(kind, {})


def projects_for(kind, slug):
    """該項目開放給哪些 worker 專案（frozenset）。未列入清冊／未標專案 → 空集。

    `roles.can_view_item()` 用它與「用戶所屬專案」取交集。空集＝除 creator/admin
    外誰都看不到，這正是本輪的默認狀態。
    """
    e = _KIND_TABLES.get(kind, {}).get(slug)
    return e.get("projects", frozenset()) if e else frozenset()


def all_project_ids():
    """清冊裏出現過的全部專案 id——啓動日誌與配置自檢用。

    目的是抓「配置寫了 KOSA_PROJECTS 但清冊裏沒有任何項目標這個 id」
    （＝加了人卻沒開放內容，人登進來一項也看不到）這類靜默失配。
    """
    ids = set()
    for tbl in _KIND_TABLES.values():
        for e in tbl.values():
            ids |= e.get("projects", frozenset())
    return frozenset(ids)


def is_released(kind, slug) -> bool:
    """該項是否**明確**被審核為可放行（status ∈ RELEASED）。

    這是全站判「擋不擋」的權威謂詞，`roles.is_restricted()` 就是它的反面。
    三種情況一律回 False（＝受限）：
      ① 狀態是 RESTRICTED；
      ② 狀態是 UNCLASSIFIED（或任何將來新增、未進 RELEASED 的狀態）；
      ③ **清冊裏根本查不到這個 slug／這個 kind**——未登記即受限。

    ③ 才是 2026-08-07 這次反轉的重點：它讓「忘了補清冊」變成一個看得見的
    「東西不見了」，而不是一個看不見的泄漏。
    """
    e = _KIND_TABLES.get(kind, {}).get(slug)
    return bool(e) and e["status"] in RELEASED


def restricted_slugs(kind):
    """該種類中**已登記且未獲放行**的 slug 集合。

    ⚠ 這**不是**完整的受限集合，2026-08-07 極性反轉後不可能是——未登記的 slug
    同樣受限，而未登記的東西按定義枚舉不出來。本函式只回「清冊裏寫着、但沒放行」
    的那些，供啓動日誌計數與需要一份具體黑名單的調用方（見 roles.blocked_slugs
    的 `universe` 參數：那裏要另外餵一份「實際存在的東西」才算得完整）。

    判「某個 slug 該不該擋」一律走 `is_released()` / `roles.is_restricted()`，
    **不要**用 `slug in restricted_slugs(kind)` ——那樣寫等於把未登記的又放行了。
    """
    return frozenset(s for s, e in _KIND_TABLES.get(kind, {}).items()
                     if e["status"] not in RELEASED)


# ============================================================
#  磁碟 × 清冊對賬（診斷用，**刻意繞開所有既有的過濾函式**）
# ============================================================
#  2026-08-07 極性反轉的副作用：`content.list_books()` 現在會先濾掉未編目的目錄
#  （與 `list_dicts()` 對齊），於是「磁碟上有、但沒登記」的東西兩邊都看不到了——
#  不外泄是對的，但報表原本靠它撐起的「④ 未分類」提醒也隨之失效：漏登記的書從
#  「看得見的一行提醒」變成「什麼都沒有」。
#
#  這裏補回那條提醒，但走另一條路：**直接 iterdir() 掃原始目錄**，不經過
#  content.py 的任何列表函式（那些都帶 catalog + 權限過濾，正是要繞開的東西）。
#  對賬的兩份登記是彼此獨立的：
#    ① `content/catalog.json` / `dict_catalog.json`＝「上不上架」的編目；
#    ② 本文件的 BOOKS / DICTS＝「版權判過沒有」的清冊。
#  兩份都可能單獨漏，所以逐項分別標記，而不是合成一個布林——只登記了一邊的
#  情況（編目了沒判版權／判了版權沒編目）恰恰是最需要被看見的。
#
#  ⚠ 本函式只做診斷、不參與任何存取決策。判「擋不擋」一律走 `is_released()`。

# 「這個目錄看起來像個成品」的判準，與 content.py 上架時用的一致：
# 整書要有 `*_complete.md`，詞典要有同名 `.mdx`。判準相同才對得上賬。
def _looks_like_book(d):
    return any(d.glob("*_complete.md"))


def _looks_like_dict(d):
    return (d / f"{d.name}.mdx").exists()


def _catalog_keys(filename, key):
    """讀編目文件的某個鍵，回 slug 集合。讀不到／格式壞了回空集（診斷頁不該因此 500）。"""
    try:
        with open(config.CONTENT_DIR / filename, encoding="utf-8") as f:
            return set(json.load(f).get(key) or {})
    except (OSError, ValueError):
        return set()


def _reconcile(key, label_key, root, predicate, catalog_slugs, register):
    """掃 `root` 一層子目錄，與編目、清冊三方對賬。"""
    out = {
        # 260807 安全審查發現：這裡曾放 str(root)，把伺服器上的絕對路徑
        # （/Users/asphodelus/Claude/... 或線上的 /opt/kosa/...）原樣印給管理員
        # 看——這頁是拿來截圖/匯出的報表，路徑跟着一起走。只留最後一段目錄名
        # 當標籤，診斷價值（掃的是哪個目錄）不減，不再帶出完整伺服器佈局。
        "key": key, "label_key": label_key, "root": root.name,
        "root_missing": not root.is_dir(),
        "dirs": 0, "on_disk": 0,
        "in_catalog": len(catalog_slugs), "in_register": len(register),
        "gaps": [], "orphans": [],
    }
    if out["root_missing"]:
        return out

    on_disk = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        out["dirs"] += 1
        if predicate(d):
            on_disk.append(d.name)
    out["on_disk"] = len(on_disk)

    seen = set(on_disk)
    out["gaps"] = [
        {"slug": s, "in_catalog": s in catalog_slugs, "in_register": s in register}
        for s in on_disk if s not in catalog_slugs or s not in register
    ]
    # 反方向：登記了、磁碟上卻沒有。多半是改名或搬走後忘了收尾，同樣算對不上賬。
    out["orphans"] = sorted((catalog_slugs | set(register)) - seen)
    return out


def disk_vs_register():
    """磁碟目錄 × 編目 × 版權清冊的三方對賬清單（`/reports/content` 用）。

    回一個 list（展示順序：整書、詞典），每項見 `_reconcile()` 的結構。
    """
    return [
        _reconcile("books", "rep_g_books", config.CONTENT_ROOT, _looks_like_book,
                   _catalog_keys("catalog.json", "books"), BOOKS),
        _reconcile("dicts", "rep_g_dicts", config.DICT_ROOT, _looks_like_dict,
                   _catalog_keys("dict_catalog.json", "dicts"), DICTS),
    ]


def lookup(kind, slug):
    """查單項；清冊裏沒有的返回 UNCLASSIFIED 佔位（報表會單列提醒補分類）。"""
    entry = _KIND_TABLES.get(kind, {}).get(slug)
    if entry:
        return entry
    return {"status": UNCLASSIFIED,
            "basis": "尚未列入版權清冊——新增內容請補進 app/inventory.py 後再判定。",
            "caveat": None, "projects": frozenset()}
