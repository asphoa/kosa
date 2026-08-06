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
MAX_EXTRACTED_CHARS = 5_000_000              # 260806b §9.2：抽取器唯一解析不可信位元組的關口，硬頂防解壓炸彈型輸入
CHUNK_TARGET_CHARS = 10_000                  # 目標每塊 8–12K 字符（260806b §3.1）


def _extract_pdf_pypdf(path: Path):
    """回傳 (per_page_texts, ok)。任何解析異常都收斂成 ok=False，交呼叫端試備援，
    不讓單一格式詭異的 PDF 直接把整個上傳請求拖垮。"""
    try:
        import pypdf
        reader = pypdf.PdfReader(str(path))
        return [(page.extract_text() or "") for page in reader.pages], True
    except Exception:
        return [], False


def _extract_pdf_pdfminer(path: Path):
    """pdfminer.six 備援——260806b §2.1：pypdf 對某些排版的抽取順序出錯時，
    這個常能救。用 extract_pages 依頁物件邊界切，非它的原生逐頁 API（沒有）。"""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer
    pages = []
    for page_layout in extract_pages(str(path)):
        texts = [el.get_text() for el in page_layout if isinstance(el, LTTextContainer)]
        pages.append("".join(texts))
    return pages


def extract_pdf(path: Path) -> dict:
    """回傳 {ok, pages, full_text, error}。born-digital 判定失敗（掃描版/文字層
    損壞）時 ok=False 帶人話 error——誠實拒收，不靜默收下空文字讓 AI 對着它
    胡答（260806b §2.1 MVP 裁決）。"""
    pages, ok1 = _extract_pdf_pypdf(path)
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
    """python-docx（MIT）抽段落文字——260806b §2.2：無「掃描版」問題，無版面歧義。"""
    try:
        import docx
        d = docx.Document(str(path))
        full_text = unicodedata.normalize("NFC", "\n".join(p.text for p in d.paragraphs))
        if len(full_text) > MAX_EXTRACTED_CHARS:
            full_text = full_text[:MAX_EXTRACTED_CHARS]
        return {"ok": True, "pages": None, "full_text": full_text, "error": None}
    except Exception as e:
        return {"ok": False, "pages": None, "full_text": "", "error": f"Word 檔解析失敗：{e}"}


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
