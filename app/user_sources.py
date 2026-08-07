# -*- coding: utf-8 -*-
"""用戶個人文庫的落盤佈局（260806b §3.1）——路徑約定集中在這裡，CP2（範圍組裝，
讀）跟 CP3（上傳/抽取，寫）共用同一份，不各自硬編一次路徑公式。

/opt/kosa/appdata/user_sources/<user_id>/<source_id>/
    original.<ext>   # 原件：永久保留
    extracted.txt    # 抽取純文字（NFC）
    chunks.json       # 分塊索引：[{l:"pp.1-12 · 首行摘句", s:<char offset>, n:<len>}, ...]
"""
from pathlib import Path

from . import config

DATA_DIR = config.DB_PATH.parent
SOURCES_DIR = DATA_DIR / "user_sources"


def source_dir(user_id: int, source_id: int) -> Path:
    return SOURCES_DIR / str(user_id) / str(source_id)


def extracted_path(user_id: int, source_id: int) -> Path:
    return source_dir(user_id, source_id) / "extracted.txt"


def chunks_path(user_id: int, source_id: int) -> Path:
    return source_dir(user_id, source_id) / "chunks.json"


def original_path(user_id: int, source_id: int, ext: str) -> Path:
    return source_dir(user_id, source_id) / f"original.{ext.lstrip('.')}"


def read_extracted_slice(user_id: int, source_id: int, s: int, n: int) -> str:
    """讀 extracted.txt 的字符區間 [s, s+n)。檔案不存在（已被使用者刪除但
    scope_items 行還留着引用）時回空字串——呼叫端（assemble_scope_context）
    據此決定要不要替換成「來源已由用戶刪除」（260806b §3.3）。"""
    p = extracted_path(user_id, source_id)
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8")
    return text[s:s + n]


# ---- 抽取（260806b §2：PDF/Word → 純文字＋分塊索引）----

import json
import shutil
import unicodedata

CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD = 100  # 低於此值判為掃描版/文字層損壞
MAX_EXTRACTED_CHARS = 5_000_000              # 260806b §9.2：截斷「已抽出的文字」，屬事後上限
CHUNK_TARGET_CHARS = 10_000                  # 目標每塊 8–12K 字符（260806b §3.1）

# ---- 解壓/解析階段的資源上限（260807）----
#
# 為甚麼 MAX_EXTRACTED_CHARS 不夠：它在「解壓/解析已經完成」之後才截斷輸出，
# 完全不限制解壓過程本身的記憶體峰值。下面這幾個常數補的是那個缺口。
#
# 260807 本機實測（數字都是量出來的，不是估的）：
#   · deflate 最壞膨脹比 ~1029:1 —— 204KB 的輸入可解出 200MB。
#   · python-docx 走 zipfile.ZipFile.read() 一次性整個解壓；200MB 的部件量到
#     峰值 +400MB（解出的位元組 ＋ 截斷時的複製，約 2 倍）。
#   · 反過來把 zip 標頭裡的 file_size 偽造成「更小」，read() 仍然會先整個解壓
#     （峰值一樣 +400MB）才在事後截斷並拋 CRC 錯 —— 所以「宣告值」只能當快篩，
#     不能當唯一防線，真正可信的是下面的串流實測（同一個炸彈量到峰值 +0.4MB）。
#
# 上限取值理由：伺服器 MemoryMax=2G、常駐約 650MB，只剩約 1.35GB 餘裕，且
# waitress 只有 4 個工作執行緒共用同一個進程 —— 一次爆掉是全站 OOM，不是只影響
# 上傳者自己。所以預算要按「4 個併發惡意上傳」算，不是按單次算。
# 50MB 總量 × python-docx 的 2 倍係數 ≈ 單次 100MB，4 併發約 400MB。
# 而 25MB 上傳上限下的正常學術文件：圖多的檔案因為圖片本身已壓縮、解壓後總量
# 約等於原檔大小（≈25MB）—— 50MB 對真實檔案仍留了約 2 倍餘裕。
MAX_DOCX_TOTAL_UNCOMPRESSED = 50 * 1024 * 1024
# 單一 XML 部件另設更嚴的上限：只有 XML 會被 lxml 建成樹。260807 實測 lxml 樹的
# 記憶體約是原始位元組的 12 倍（10MB→+126MB、29MB→+354MB），比一般說的 5–10 倍
# 更高，所以這個數字必須量過再定：12MB × 12 ≈ 145MB，4 併發約 580MB，才進得了
# 上面那個餘裕。
# 另一條獨立的理由指向同一個量級：全文超過 MAX_EXTRACTED_CHARS（500 萬字）就會
# 被截斷，而 10MB 的 document.xml 已經抽出 344 萬字 —— 比約 15MB 更大的
# document.xml，多解出來的部分本來就會被丟掉，解它純屬浪費。
MAX_DOCX_XML_PART = 12 * 1024 * 1024
# 正常 .docx 約 10–50 個部件，圖片很多的也就數百個。2000 擋的是「大量微小部件」
# 那種形態（成本在每部件的固定開銷，不在單一部件大小）。
MAX_DOCX_ENTRIES = 2000
_ZIP_READ_CHUNK = 64 * 1024  # 串流實測的分塊大小；實測峰值 0.4MB

# pypdf 自身有 FLATE_MAX_BUFFER_SIZE=75MB 的解壓上限（實測撞上時峰值 +143MB，
# 可接受）；pdfminer.six 則完全沒有上限（同一個炸彈實測峰值 +420MB）。頁數上限
# 主要防的是「頁很多、每頁都要抽文字」的累積成本。2000 頁遠超單卷學術書的常見
# 規模（梵語詞典類的大部頭單卷約 1200–1400 頁），留了足夠餘裕。
MAX_PDF_PAGES = 2000

# 給使用者看的訊息一律講人話，不吐內部實作細節（不說「解壓比超過閾值」之類）。
# PDF 跟 docx 共用這一句，所以不能提「Word」——措辭要對兩種格式都成立。
_UNSAFE_ARCHIVE_MSG = ("檔案內部結構異常，無法安全處理。"
                       "請確認檔案未損壞，或用原始軟體另存新檔後重傳。")
_BAD_DOCX_MSG = ("這不是有效的 Word .docx 檔（內部結構不完整）。"
                 "請確認檔案未損壞，或在 Word 裡另存新檔後重傳。")
_TOO_MANY_PAGES_MSG = (f"這份 PDF 的頁數超過單檔上限（{MAX_PDF_PAGES} 頁）。"
                       "請拆分成多份後分次上傳。")


def _check_docx_archive(path: Path):
    """在把檔案交給 python-docx 之前，先確認它的解壓規模在可控範圍內。

    通過回傳 None；否則回傳一句給使用者看的人話錯誤訊息（呼叫端據此回 422）。

    兩層檢查，順序有意義：
      1. 宣告值快篩 —— 讀中央目錄裡的 file_size 加總，零解壓成本。誠實宣告的
         炸彈在這裡就被擋掉，連一個位元組都不會解。
      2. 串流實測 —— 用 ZipFile.open() 配固定分塊讀，邊讀邊丟、只累加長度，
         超標即中止。這一層才是真正可信的：偽造成「更小」的 file_size 能騙過
         第 1 層，但騙不過這裡（實測峰值 0.4MB）。
    注意第 2 層必須用 fh.read(n) 帶正的 n —— zipfile 只有在 n 為正時才會把單次
    解壓量限制在 n 以內；fh.read() 不帶參數走的是另一條分支，會整個解出來。
    """
    import zipfile
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                return _UNSAFE_ARCHIVE_MSG
            # 順帶擋掉「合法 zip 改副檔名」——魔數只驗了 PK\x03\x04，任何 zip 都能過。
            if not any(i.filename == "word/document.xml" for i in infos):
                return _BAD_DOCX_MSG
            if sum(i.file_size for i in infos) > MAX_DOCX_TOTAL_UNCOMPRESSED:
                return _UNSAFE_ARCHIVE_MSG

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
                            return _UNSAFE_ARCHIVE_MSG
    except Exception:
        # 刻意 fail-closed 且刻意 catch 得寬：這是一道閘門，閘門本身出任何狀況都
        # 該當成「不放行」。實際會走到這裡的包括 BadZipFile（含 CRC 校驗失敗——
        # 偽造 file_size 的檔案會在串流讀到結尾時觸發）、加密 zip 的 RuntimeError、
        # 不支援壓縮法的 NotImplementedError。
        return _BAD_DOCX_MSG
    return None


def _is_resource_limit_error(exc: BaseException) -> bool:
    """這個例外是不是「函式庫撞到自身資源上限」——亦即檔案有敵意的正面證據。"""
    if isinstance(exc, MemoryError):
        return True
    try:
        from pypdf.errors import LimitReachedError
    except ImportError:
        return False
    return isinstance(exc, LimitReachedError)


def _extract_pdf_pypdf(path: Path):
    """回傳 (per_page_texts, ok, refuse)。任何解析異常都收斂成 ok=False，交呼叫端
    試備援，不讓單一格式詭異的 PDF 直接把整個上傳請求拖垮。

    refuse 非 None 時是給使用者看的人話訊息，且額外代表一個指令：**不要退回
    pdfminer**。見 extract_pdf 裡的說明。"""
    try:
        import pypdf
        reader = pypdf.PdfReader(str(path))
        if len(reader.pages) > MAX_PDF_PAGES:
            return [], False, _TOO_MANY_PAGES_MSG
        return [(page.extract_text() or "") for page in reader.pages], True, None
    except Exception as e:
        # pypdf 撞到自身的解壓上限 = 這個檔案有敵意的正面證據，不是格式詭異。
        return [], False, (_UNSAFE_ARCHIVE_MSG if _is_resource_limit_error(e) else None)


def _extract_pdf_pdfminer(path: Path):
    """pdfminer.six 備援——260806b §2.1：pypdf 對某些排版的抽取順序出錯時，
    這個常能救。用 extract_pages 依頁物件邊界切，非它的原生逐頁 API（沒有）。

    ⚠ pdfminer 沒有任何解壓上限（260807 實測：204KB 的惡意 PDF 能讓它吃掉
    420MB），所以呼叫端必須先確認 pypdf 沒有以「撞到資源上限」為由失敗。
    maxpages 只擋得住頁數維度，擋不住單一巨大內容流。"""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer
    pages = []
    for page_layout in extract_pages(str(path), maxpages=MAX_PDF_PAGES):
        texts = [el.get_text() for el in page_layout if isinstance(el, LTTextContainer)]
        pages.append("".join(texts))
    return pages


def extract_pdf(path: Path) -> dict:
    """回傳 {ok, pages, full_text, error}。born-digital 判定失敗（掃描版/文字層
    損壞）時 ok=False 帶人話 error——誠實拒收，不靜默收下空文字讓 AI 對着它
    胡答（260806b §2.1 MVP 裁決）。"""
    pages, ok1, refuse = _extract_pdf_pypdf(path)
    # 260807：pypdf 若是撞到資源上限（或頁數超標）才失敗，絕不能退回 pdfminer。
    # 原本的邏輯正好相反——pypdf 一失敗就退，而解壓炸彈保證會讓 pypdf 失敗，
    # 於是炸彈被精準地路由進唯一沒有上限的那條路徑。這裡讓 pypdf 兼任
    # pdfminer 的篩選層：它撞上限 = 有敵意，直接拒收。
    if refuse:
        return {"ok": False, "pages": [], "full_text": "", "error": refuse}

    chars = sum(len(p) for p in pages) if ok1 else 0
    avg = chars / max(len(pages) or 1, 1)

    if not ok1 or avg < CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD:
        try:
            pages_mine = _extract_pdf_pdfminer(path)
            chars_mine = sum(len(p) for p in pages_mine)
            if chars_mine > chars:
                pages, chars = pages_mine, chars_mine
        except Exception:
            pass

    avg = chars / max(len(pages) or 1, 1)
    if avg < CHARS_PER_PAGE_BORN_DIGITAL_THRESHOLD:
        return {"ok": False, "pages": [], "full_text": "",
                "error": "此 PDF 無可用文字層（掃描版）。目前無法接入討論；OCR 支援在計劃中。"}

    pages = [unicodedata.normalize("NFC", p) for p in pages]
    full_text = "\n\n".join(pages)
    if len(full_text) > MAX_EXTRACTED_CHARS:
        full_text = full_text[:MAX_EXTRACTED_CHARS]
        pages = None  # 截斷後頁邊界不可靠，chunking 退化成簡單切段
    return {"ok": True, "pages": pages, "full_text": full_text, "error": None}


def extract_docx(path: Path) -> dict:
    """python-docx（MIT）抽段落文字——260806b §2.2：無「掃描版」問題，無版面歧義。

    260807：先過 _check_docx_archive 再交給 python-docx。python-docx 內部走
    ZipFile.read()，是一次性整個解壓進記憶體的（見 _ZipPkgReader.blob_for），
    自身沒有任何上限，所以上限必須在它拿到檔案之前就先卡好。"""
    guard_error = _check_docx_archive(path)
    if guard_error:
        return {"ok": False, "pages": None, "full_text": "", "error": guard_error}
    try:
        import docx
        d = docx.Document(str(path))
        full_text = unicodedata.normalize("NFC", "\n".join(p.text for p in d.paragraphs))
        if len(full_text) > MAX_EXTRACTED_CHARS:
            full_text = full_text[:MAX_EXTRACTED_CHARS]
        return {"ok": True, "pages": None, "full_text": full_text, "error": None}
    except Exception:
        # 原本這裡把例外訊息原樣回給使用者（f"…：{e}"），會漏內部實作細節。
        return {"ok": False, "pages": None, "full_text": "", "error": _BAD_DOCX_MSG}


def build_chunks(full_text: str, pages) -> list:
    """分塊索引：PDF 有頁邊界時按頁聚合至 ~CHUNK_TARGET_CHARS 字符一塊，頁碼進
    label；無頁邊界（Word／截斷過的 PDF）退化成按字符數簡單切段。回傳
    [{"l":"pp.1-12","s":<字符偏移>,"n":<長度>}, ...]，與 chapters.json 的
    {l,s,n} 同構（260806b §3.1）。"""
    chunks = []
    if pages:
        offset = 0
        buf_start_page = 1
        buf_start_offset = 0
        buf_len = 0
        n_pages = len(pages)
        for i, page_text in enumerate(pages, start=1):
            # +2 為 "\n\n".join(pages) 的頁間分隔符——但只在「後面還有頁」時才真的
            # 存在（join 不會在最後一個元素後面加分隔符），最後一頁必須不加，
            # 否則塊長度總和會比 full_text 實際長度多 2（260806c CP3-2 實測抓到）。
            plen = len(page_text) + (2 if i < n_pages else 0)
            buf_len += plen
            if buf_len >= CHUNK_TARGET_CHARS or i == n_pages:
                chunks.append({"l": f"pp.{buf_start_page}-{i}",
                                "s": buf_start_offset, "n": offset + plen - buf_start_offset})
                buf_start_page, buf_start_offset, buf_len = i + 1, offset + plen, 0
            offset += plen
    else:
        n, s, idx = len(full_text), 0, 1
        while s < n:
            seg = min(CHUNK_TARGET_CHARS, n - s)
            chunks.append({"l": f"part {idx}", "s": s, "n": seg})
            s += seg
            idx += 1
    return chunks


def save_source_files(user_id: int, source_id: int, ext: str, original_bytes: bytes,
                       full_text: str, chunks: list) -> None:
    d = source_dir(user_id, source_id)
    d.mkdir(parents=True, exist_ok=True)
    original_path(user_id, source_id, ext).write_bytes(original_bytes)
    extracted_path(user_id, source_id).write_text(full_text, encoding="utf-8")
    chunks_path(user_id, source_id).write_text(
        json.dumps(chunks, ensure_ascii=False), encoding="utf-8")


def delete_source_files(user_id: int, source_id: int) -> None:
    """260806b §8.3：物理刪檔即時執行（配額即時釋放），非只軟刪 DB 行。"""
    d = source_dir(user_id, source_id)
    if d.exists():
        shutil.rmtree(d)


def delete_user_dir(user_id: int) -> None:
    """刪號收尾：整個 user_sources/<uid>/ 目錄一併移除（db.delete_user 呼叫）。

    為什麼在逐個 delete_source_files 之後還要這一步：逐個刪只覆蓋得到 DB 裏
    還查得到的 source 行，而磁碟上可能留着 DB 已無對應行的目錄（歷史硬刪、
    上傳中途失敗）；帳號都不存在了，這個目錄整個沒有留存理由。"""
    d = SOURCES_DIR / str(user_id)
    if d.exists():
        shutil.rmtree(d)
