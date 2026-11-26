# -*- coding: utf-8 -*-
"""受限子行程：所有「解析不可信檔案內容」的工作，都只發生在這個檔案裏（260807）。

## 為什麼要獨立成一個行程

260807 之前的防線全部寫在 Python 層，形狀都是「先估算函式庫會吃多少記憶體，再
設一個閾值」。這個形狀有一個結構性缺陷：閾值的正確性依賴於「我們猜對了函式庫
內部的膨脹係數」。實測已經打臉過一次——上一輪把 pypdf 的單流上限（75MB）當成
防線，結果構造一份 10 頁、每頁一個 60MB 展開流的 PDF（每個單流都低於 75MB，
一個都不觸發），614KB 的來源檔就能把記憶體峰值推到 +677MB。閾值沒有錯，是
「用閾值猜總量」這個做法本身擋不住這種形態。

改法是換一個層次：把解析放進一個獨立行程，用作業系統的 `RLIMIT_AS`（位址空間
硬上限）封頂。不管 pypdf / pdfminer / lxml 內部怎麼實作、怎麼改版、有沒有新的
攻擊形態，超過上限時要嘛 Python 拋 `MemoryError`、要嘛核心直接殺掉這個行程——
兩種結果父行程都能分辨，而且都不會波及正在服務其他請求的那 3 個 waitress
執行緒。

## 這個檔案有兩種身分（改動前先讀懂）

1. **被父行程 import**（`from . import extract_worker`）——只為了讀常數、取本檔
   的絕對路徑。import 本身不解析任何東西，也不會 import pypdf。
2. **被 `python <本檔絕對路徑> <spec.json>` 以 `__main__` 身分執行**——這才是真正
   解析的那一次。它跑在自己的行程裏，頭幾行就把資源上限釘死，然後才 import
   pypdf/pdfminer/python-docx。

⚠ 因為身分 2 是「按檔案路徑執行」而不是 `python -m app.extract_worker`，本檔
**不得**出現任何 `from . import …` / `from app import …`：那會讓子行程把整個
app 套件（flask、全部 blueprint、三個 SQLite 模組）拖進來，既拖慢每次上傳，也
白白墊高子行程的記憶體基線（而基線是要從 RLIMIT_AS 額度裏扣的）。目前的相依
只有標準庫 ＋ 三個惰性 import 的解析庫。

⚠ 用「按路徑執行」而不是 multiprocessing 的另外兩個理由：
  · `fork`：waitress 是多執行緒的，從多執行緒行程 fork 出來的子行程只複製呼叫
    執行緒，其他執行緒當時持有的鎖（import lock、logging lock、sqlite）在子行程
    裏永遠不會被釋放——子行程一旦碰到同一把鎖就死鎖。這種死鎖是機率性的、
    壓力大時才出現，正是最難查的那一類。
  · `spawn`：乾淨，但它會在子行程裏重跑主模組（生產的主模組是 waitress-serve
    的 console script），而且 pickle target 函式時要 import 它所在的模組——也就是
    整個 app 套件。用 subprocess 按路徑執行沒有這兩個包袱，而且 `close_fds`
    預設為真，子行程不會繼承 SQLite 連線與監聽 socket。

## 協定

輸入：argv[1] = 一個 JSON 檔的路徑（spec），欄位見 `main()`。
輸出：寫一個 JSON 到 spec["out"]；退出碼見下面的 `EXIT_*`。
父行程據「退出碼 ＋ 有沒有寫出結果檔」分辨四種結局：正常結果、可預期的拒收、
撞上資源上限、被系統殺掉。
"""
import base64
import json
import os
import resource
import sys
import unicodedata

# ---- 退出碼（父行程 user_sources._run_worker 依這些值分流）----
EXIT_OK = 0          # 結果檔已寫出（內容可能是 ok，也可能是可預期的拒收）
EXIT_RESOURCE = 3    # 撞上資源上限（MemoryError）——檔案有敵意的正面證據
EXIT_ERROR = 4       # 非預期例外（子行程自己也沒想到的狀況）
EXIT_BAD_SPEC = 5    # spec 讀不了／格式不對——只可能是我們自己的 bug
# 另有「負退出碼」＝被信號殺死（-9 SIGKILL：核心 OOM killer 或父行程逾時後
# kill；-24 SIGXCPU：撞上 RLIMIT_CPU；-25 SIGXFSZ：撞上 RLIMIT_FSIZE）。

# ---- 拒收原因碼（父行程負責翻成給使用者看的人話，這裏不放文案）----
REASON_UNSAFE_ARCHIVE = "unsafe_archive"
REASON_BAD_DOCX = "bad_docx"
REASON_TOO_MANY_PAGES = "too_many_pages"
REASON_NO_TEXT_LAYER = "no_text_layer"
REASON_ENCRYPTED = "encrypted_pdf"
REASON_RENDER_FAILED = "render_failed"

# ---- 抽取參數 ----
CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD = 100  # 低於此值判為掃描版/文字層損壞
MAX_EXTRACTED_CHARS = 5_000_000              # 260806b §9.2：截斷「已抽出的文字」

# ---- 解壓/解析階段的資源上限 ----
#
# 260807 本機實測（數字都是量出來的，不是估的）：
#   · deflate 最壞膨脹比 ~1029:1 —— 204KB 的輸入可解出 200MB。
#   · python-docx 走 zipfile.ZipFile.read() 一次性整個解壓；200MB 的部件量到
#     峰值 +400MB（解出的位元組 ＋ 截斷時的複製，約 2 倍）。
#   · 反過來把 zip 標頭裏的 file_size 偽造成「更小」，read() 仍然會先整個解壓
#     （峰值一樣 +400MB）才在事後截斷並拋 CRC 錯 —— 所以「宣告值」只能當快篩，
#     不能當唯一防線，真正可信的是串流實測（同一個炸彈量到峰值 +0.4MB）。
#
# ⚠ 這幾個常數的地位在 260807 之後變了：它們不再是**唯一**防線，而是「便宜、
# 訊息精準的第一道閘門」——擋掉明顯的炸彈、給使用者一句看得懂的錯誤。真正
# 不依賴任何係數猜測的底線是本行程的 RLIMIT_AS。兩層失效方式不同，不是疊床
# 架屋：閘門會因為係數估錯而漏，RLIMIT_AS 不會；RLIMIT_AS 只能給「處理失敗」
# 這種粗糙的結果，閘門能給精準訊息。
MAX_DOCX_TOTAL_UNCOMPRESSED = 50 * 1024 * 1024
# 單一 XML 部件另設更嚴的上限：只有 XML 會被 lxml 建成樹。260807 實測 lxml 樹的
# 記憶體約是原始位元組的 12 倍（10MB→+126MB、29MB→+354MB）。另一條獨立的理由
# 指向同一個量級：全文超過 MAX_EXTRACTED_CHARS（500 萬字）就會被截斷，而 10MB
# 的 document.xml 已經抽出 344 萬字——比約 15MB 更大的 document.xml，多解出來的
# 部分本來就會被丟掉。
MAX_DOCX_XML_PART = 12 * 1024 * 1024
# 正常 .docx 約 10–50 個部件，圖片很多的也就數百個。2000 擋的是「大量微小部件」
# 那種形態（成本在每部件的固定開銷，不在單一部件大小）。
MAX_DOCX_ENTRIES = 2000
_ZIP_READ_CHUNK = 64 * 1024  # 串流實測的分塊大小；實測峰值 0.4MB

# pypdf 自身有 FLATE_MAX_BUFFER_SIZE=75MB 的單流解壓上限（實測撞上時峰值
# +143MB）；pdfminer.six 則完全沒有上限（同一個炸彈實測峰值 +420MB）。頁數上限
# 主要防的是「頁很多、每頁都要抽文字」的累積成本。2000 頁遠超單卷學術書的常見
# 規模（梵語詞典類的大部頭單卷約 1200–1400 頁）。
# ⚠ 頁數上限與逾時上限是耦合的：本機實測 1057 頁 / 18.7MB 的 PDF 抽全文需
# 18.7 秒（M5）。若生產機 CPU 慢 3 倍，2000 頁約需 110 秒，會逼近父行程的
# 逾時值。生產環境跑過 scripts/verify_extract_sandbox.py 之後，若實測偏慢，
# 要嘛調高逾時、要嘛把這個數字降到 1200–1500。
MAX_PDF_PAGES = 2000

# ---- 抽樣渲染參數（260829 KOSA判斷②：掃描版 PDF 的版面/文種判斷）----
#
# 這裡渲染出來的圖片是給多模態模型「看版面長怎樣」用的，不是給人看的縮圖，
# 也不是給 OCR 用的高解析度來源——解析度刻意壓得很低，圖片 token 成本跟著
# 長邊像素數走，判斷版面/文種完全不需要 OCR 級別的清晰度。
RENDER_MAX_LONG_EDGE = 1400   # 輸出圖片長邊像素上限
RENDER_JPEG_QUALITY = 70
SAMPLE_PAGE_COUNT = 3         # 目標抽樣頁數
# 抽樣位置優先序（以頁面總數的比例表示）：中段優先，避開最前面幾頁——
# 260829 四路AI互校（ChatGPT/Gemini/DeepSeek/Perplexity）一致指出固定抽
# 前1-3頁是常見誤判來源（版權頁/出版社標誌/空白頁/英文前言，會讓模型誤判
# 整本書的文種版面）。多個候選是為了讓下面的空白頁檢測有得選。
SAMPLE_FRACTIONS = (0.5, 0.15, 0.85, 0.3, 0.7, 0.05, 0.95)
# 低於這個比例視為近乎空白，換下一個候選頁。
# ⚠ 260829 實測校正：合成測試頁量出「真正空白頁」ink_ratio 恆為 0.0，
# 「有正常密度文字內容」的頁面約 0.003~0.02 之間（文字筆畫細，即使滿版文字
# 稀疏取樣量到的暗像素比例也遠低於直覺）——原本設的 0.02 門檻太高，會把
# 正常內容頁也判成空白（60頁合成測試裡把 6/7 個候選頁全部誤判掉，只剩最後
# 一個候選被硬選中）。這個 0.001 是用合成頁校準的，還沒有拿真實掃描件驗證
# 過（真實掃描件可能有掃描雜訊/陰影，讓「真正空白頁」的比例不是乾淨的 0）——
# 上線前應該用 KOSA 實際會遇到的掃描樣本重新校準這個數字，不要直接信合成
# 測試的結果。
MIN_INK_RATIO = 0.001


def apply_rlimits(address_space_bytes: int, cpu_seconds: int,
                  file_size_bytes: int) -> dict:
    """在子行程裏把資源上限釘死。回傳「哪幾條真的生效了」，寫進結果 JSON——
    這樣生產環境跑一次正常上傳就能確認 RLIMIT_AS 不是啞火（本機 macOS 上必然
    是啞火的，見下）。

    ⚠ 平台差異，非常重要，不要看到本機測試通過就以為防護生效了：
      · Linux（生產）：三條都真的生效。RLIMIT_AS 一旦超過，malloc 失敗，
        CPython 抛 MemoryError；某些路徑下核心會直接 SIGKILL。
      · macOS（本機開發）：RLIMIT_AS 在 Darwin 上要嘛不存在、要嘛
        setrlimit 直接抛 ValueError（current limit exceeds maximum limit），
        **完全不生效**。所以本機能驗的只有「子行程機制、逾時、IPC」這三樣，
        驗不了記憶體封頂本身。RLIMIT_CPU / RLIMIT_FSIZE 在 macOS 上是生效的，
        所以逾時那一層本機測得出來。
    """
    applied = {}
    # 位址空間（＝記憶體封頂）。只在 Linux 上嘗試：macOS 上這個呼叫必定失敗，
    # 包在 try 裏也只是白跑一次並留下誤導性的 False，不如按平台明說。
    if sys.platform.startswith("linux"):
        try:
            resource.setrlimit(resource.RLIMIT_AS,
                               (address_space_bytes, address_space_bytes))
            applied["address_space"] = address_space_bytes
        except (ValueError, OSError, AttributeError) as e:
            applied["address_space"] = f"FAILED: {e}"
    else:
        applied["address_space"] = f"SKIPPED (platform={sys.platform})"

    # CPU 時間：獨立於記憶體的第二層，擋的是「不吃記憶體但跑不完」的迴圈缺陷
    # （上一輪的預掃描原型正是踩到這個）。軟上限觸發 SIGXCPU、硬上限 SIGKILL。
    # 這一條在 macOS 上也生效，所以逾時防護本機驗得了。
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 5))
        applied["cpu_seconds"] = cpu_seconds
    except (ValueError, OSError, AttributeError) as e:
        applied["cpu_seconds"] = f"FAILED: {e}"

    # 寫檔上限：子行程只該寫一個結果 JSON。這一條擋的是「記憶體沒爆、但把抽出的
    # 文字無限往磁碟灌」——伺服器的 appdata 分區被寫滿一樣是全站故障。
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE,
                           (file_size_bytes, file_size_bytes))
        applied["file_size"] = file_size_bytes
    except (ValueError, OSError, AttributeError) as e:
        applied["file_size"] = f"FAILED: {e}"
    return applied


# ---------------------------------------------------------------- docx

def check_docx_archive(path: str):
    """在把檔案交給 python-docx 之前，先確認它的解壓規模在可控範圍內。
    通過回傳 None，否則回傳原因碼。

    兩層檢查，順序有意義：
      1. 宣告值快篩 —— 讀中央目錄裏的 file_size 加總，零解壓成本。誠實宣告的
         炸彈在這裏就被擋掉，連一個位元組都不會解。
      2. 串流實測 —— 用 ZipFile.open() 配固定分塊讀，邊讀邊丟、只累加長度，
         超標即中止。偽造成「更小」的 file_size 能騙過第 1 層，但騙不過這裏
         （實測峰值 0.4MB）。
    注意第 2 層必須用 fh.read(n) 帶正的 n —— zipfile 只有在 n 為正時才會把單次
    解壓量限制在 n 以內；fh.read() 不帶參數走的是另一條分支，會整個解出來。
    """
    import zipfile
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                return REASON_UNSAFE_ARCHIVE
            # 順帶擋掉「合法 zip 改副檔名」——魔數只驗了 PK\x03\x04，任何 zip 都能過。
            if not any(i.filename == "word/document.xml" for i in infos):
                return REASON_BAD_DOCX
            if sum(i.file_size for i in infos) > MAX_DOCX_TOTAL_UNCOMPRESSED:
                return REASON_UNSAFE_ARCHIVE

            total = 0
            for info in infos:
                if info.is_dir():
                    continue
                is_xml = info.filename.lower().endswith((".xml", ".rels"))
                part_cap = MAX_DOCX_XML_PART if is_xml else MAX_DOCX_TOTAL_UNCOMPRESSED
                part = 0
                with zf.open(info) as fh:
                    while True:
                        chunk = fh.read(_ZIP_READ_CHUNK)
                        if not chunk:
                            break
                        part += len(chunk)
                        total += len(chunk)
                        if part > part_cap or total > MAX_DOCX_TOTAL_UNCOMPRESSED:
                            return REASON_UNSAFE_ARCHIVE
    except MemoryError:
        raise  # 交給 main() 分類成 EXIT_RESOURCE，別被下面的寬 except 吃掉
    except Exception:
        # 刻意 fail-closed 且刻意 catch 得寬：這是一道閘門，閘門本身出任何狀況都
        # 該當成「不放行」。實際會走到這裏的包括 BadZipFile（含 CRC 校驗失敗——
        # 偽造 file_size 的檔案會在串流讀到結尾時觸發）、加密 zip 的 RuntimeError、
        # 不支援壓縮法的 NotImplementedError。
        return REASON_BAD_DOCX
    return None


def run_docx(path: str) -> dict:
    reason = check_docx_archive(path)
    if reason:
        return {"status": "refuse", "reason": reason}
    import docx
    d = docx.Document(path)
    full_text = unicodedata.normalize("NFC", "\n".join(p.text for p in d.paragraphs))
    if len(full_text) > MAX_EXTRACTED_CHARS:
        full_text = full_text[:MAX_EXTRACTED_CHARS]
    return {"status": "ok", "full_text": full_text, "page_lens": None}


# ---------------------------------------------------------------- pdf

def _is_resource_limit_error(exc: BaseException) -> bool:
    """這個例外是不是「函式庫撞到自身資源上限」——亦即檔案有敵意的正面證據。"""
    if isinstance(exc, MemoryError):
        return True
    try:
        from pypdf.errors import LimitReachedError
    except ImportError:
        return False
    return isinstance(exc, LimitReachedError)


def _pdf_pypdf(path: str):
    """回傳 (per_page_texts, ok, refuse_reason)。任何解析異常都收斂成 ok=False，
    交呼叫端試備援，不讓單一格式詭異的 PDF 直接把整個上傳請求拖垮。

    refuse_reason 非 None 時額外代表一個指令：**不要退回 pdfminer**。"""
    try:
        import pypdf
        reader = pypdf.PdfReader(path)
        if len(reader.pages) > MAX_PDF_PAGES:
            return [], False, REASON_TOO_MANY_PAGES
        return [(page.extract_text() or "") for page in reader.pages], True, None
    except MemoryError:
        raise  # RLIMIT_AS 打到了：這是行程級的結論，不該被降級成「換個庫再試」
    except Exception as e:
        # pypdf 撞到自身的解壓上限 = 這個檔案有敵意的正面證據，不是格式詭異。
        return [], False, (REASON_UNSAFE_ARCHIVE if _is_resource_limit_error(e) else None)


def _pdf_pdfminer(path: str):
    """pdfminer.six 備援——260806b §2.1：pypdf 對某些排版的抽取順序出錯時，
    這個常能救。用 extract_pages 依頁物件邊界切，非它的原生逐頁 API（沒有）。

    ⚠ pdfminer 本身沒有任何解壓上限（260807 實測：204KB 的惡意 PDF 能讓它吃掉
    420MB）。260807 之後這條路徑之所以還能留着，正是因為它現在跑在本行程的
    RLIMIT_AS 底下——在那之前它是整套流程唯一無上限的一段。"""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer
    pages = []
    for page_layout in extract_pages(path, maxpages=MAX_PDF_PAGES):
        texts = [el.get_text() for el in page_layout if isinstance(el, LTTextContainer)]
        pages.append("".join(texts))
    return pages


def run_pdf(path: str) -> dict:
    pages, ok, refuse = _pdf_pypdf(path)
    # pypdf 若是撞到資源上限（或頁數超標）才失敗，絕不能退回 pdfminer。260807
    # 之前的邏輯正好相反——pypdf 一失敗就退，而解壓炸彈保證會讓 pypdf 失敗，
    # 於是炸彈被精準地路由進當時唯一沒有上限的那條路徑。這裏讓 pypdf 兼任
    # pdfminer 的篩選層：它撞上限 = 有敵意，直接拒收。
    if refuse:
        return {"status": "refuse", "reason": refuse}

    chars = sum(len(p) for p in pages) if ok else 0
    avg = chars / max(len(pages) or 1, 1)

    if not ok or avg < CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD:
        try:
            pages_mine = _pdf_pdfminer(path)
            chars_mine = sum(len(p) for p in pages_mine)
            if chars_mine > chars:
                pages, chars = pages_mine, chars_mine
        except MemoryError:
            raise
        except Exception:
            pass

    avg = chars / max(len(pages) or 1, 1)
    if avg < CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD:
        # 誠實拒收，不靜默收下空文字讓 AI 對着它胡答（260806b §2.1 MVP 裁決）。
        return {"status": "refuse", "reason": REASON_NO_TEXT_LAYER}

    pages = [unicodedata.normalize("NFC", p) for p in pages]
    full_text = "\n\n".join(pages)
    # 只回「每頁長度」不回每頁全文：build_chunks 只用得到長度，而回全文等於把
    # 同一份文字在 IPC 上傳兩遍（5M 字的天城體約 15MB → 30MB）。
    page_lens = [len(p) for p in pages]
    if len(full_text) > MAX_EXTRACTED_CHARS:
        full_text = full_text[:MAX_EXTRACTED_CHARS]
        page_lens = None  # 截斷後頁邊界不可靠，chunking 退化成簡單切段
    return {"status": "ok", "full_text": full_text, "page_lens": page_lens}


# ---------------------------------------------------------- pdf render sample

def _ink_ratio(pix) -> float:
    """粗略估計一頁渲染圖的「非空白比例」（0~1）。用稀疏取樣掃過 pixmap 的
    原始位元組，不引入 numpy/Pillow 依賴——只需要粗略判斷「這頁近乎空白嗎」，
    不需要精確直方圖，抽約 2 萬個位元組足夠這個粗篩用途。"""
    samples = pix.samples
    n = len(samples)
    if n == 0:
        return 0.0
    step = max(1, n // 20000)
    dark = total = 0
    for i in range(0, n, step):
        total += 1
        if samples[i] < 245:   # 接近白色（255）判定為背景
            dark += 1
    return dark / total if total else 0.0


def _render_page_jpeg(page):
    """回傳 (jpeg_bytes, pix)。長邊縮放到 RENDER_MAX_LONG_EDGE，不做高解析度
    渲染——這一步只需要模型判斷版面/文種，不是給 OCR 用的來源圖。"""
    rect = page.rect
    long_edge_pt = max(rect.width, rect.height) or 1.0
    zoom = min(RENDER_MAX_LONG_EDGE / long_edge_pt, 3.0)
    zoom = max(zoom, 0.1)
    import fitz
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=RENDER_JPEG_QUALITY), pix


def _pick_sample_pages(n_pages: int) -> list:
    """回傳待嘗試的候選頁碼（1-indexed，中段優先、避開封面），依
    SAMPLE_FRACTIONS 的順序去重後排列——見該常數上方的說明。"""
    if n_pages <= 0:
        return []
    seen, out = set(), []
    for f in SAMPLE_FRACTIONS:
        p = max(1, min(n_pages, round(n_pages * f)))
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def run_pdf_render_sample(path: str) -> dict:
    """抽樣渲染 PDF 的代表性頁面為 JPEG，供上層送給多模態模型做版面/文種
    判斷（KOSA 判斷②）。跟 run_pdf() 共用同一個受限子行程／RLIMIT_AS，
    不是另開一條不受資源上限管的路徑。

    失敗一律回 {"status":"refuse","reason":...}，不回傳猜測性的預設頁面——
    呼叫端（gemini_layout_client）據此決定要不要進人工複核，不能假裝有
    分類結果。"""
    import fitz   # PyMuPDF，惰性 import，同本檔案其餘解析庫的既定慣例
    try:
        doc = fitz.open(path)
    except Exception:
        return {"status": "refuse", "reason": REASON_UNSAFE_ARCHIVE}
    try:
        if doc.is_encrypted:
            return {"status": "refuse", "reason": REASON_ENCRYPTED}
        n_pages = doc.page_count
        if n_pages <= 0 or n_pages > MAX_PDF_PAGES:
            return {"status": "refuse", "reason": REASON_TOO_MANY_PAGES}

        candidates = _pick_sample_pages(n_pages)
        chosen = []
        for idx, p in enumerate(candidates):
            if len(chosen) >= SAMPLE_PAGE_COUNT:
                break
            try:
                page = doc.load_page(p - 1)
                jpeg_bytes, pix = _render_page_jpeg(page)
            except MemoryError:
                raise
            except Exception:
                continue
            ink = _ink_ratio(pix)
            has_more_candidates = idx < len(candidates) - 1
            if ink < MIN_INK_RATIO and has_more_candidates:
                continue   # 近乎空白且還有其他候選——換下一個，不將就湊數
            chosen.append({
                "page_number": p,
                "jpeg_b64": base64.b64encode(jpeg_bytes).decode("ascii"),
                "ink_ratio": round(ink, 4),
            })
        if not chosen:
            return {"status": "refuse", "reason": REASON_RENDER_FAILED}
        return {"status": "ok", "pages": chosen, "total_pages": n_pages}
    except MemoryError:
        raise
    except Exception:
        return {"status": "refuse", "reason": REASON_RENDER_FAILED}
    finally:
        doc.close()


# ---------------------------------------------------------------- entry

def main(argv) -> int:
    try:
        with open(argv[1], "r", encoding="utf-8") as fh:
            spec = json.load(fh)
        kind = spec["kind"]
        in_path = spec["in"]
        out_path = spec["out"]
    except Exception as e:
        print(f"bad spec: {e}", file=sys.stderr)
        return EXIT_BAD_SPEC

    # ⚠ 上限必須在 import 任何解析庫**之前**設好。pypdf/pdfminer/lxml 的
    # import 本身就會配置記憶體，而且惡意檔案的第一次分配可能發生在
    # PdfReader() 的第一行——晚一步設就等於沒設。
    rlimits = apply_rlimits(
        int(spec.get("address_space_bytes", 512 * 1024 * 1024)),
        int(spec.get("cpu_seconds", 120)),
        int(spec.get("file_size_bytes", 64 * 1024 * 1024)),
    )

    try:
        if kind == "pdf":
            result = run_pdf(in_path)
        elif kind == "docx":
            result = run_docx(in_path)
        elif kind == "pdf_render_sample":
            result = run_pdf_render_sample(in_path)
        else:
            print(f"unknown kind: {kind!r}", file=sys.stderr)
            return EXIT_BAD_SPEC
    except MemoryError:
        # RLIMIT_AS 生效的「乾淨」路徑：malloc 失敗，CPython 抛得出例外。
        # 另一條路徑是核心直接 SIGKILL（父行程看到負退出碼），兩條都要能處理。
        print("MemoryError: address space limit reached", file=sys.stderr)
        return EXIT_RESOURCE
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_ERROR

    result["rlimits"] = rlimits
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False)
    except MemoryError:
        print("MemoryError while serialising result", file=sys.stderr)
        return EXIT_RESOURCE
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
