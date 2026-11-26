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
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading

from . import extract_worker as _ew

log = logging.getLogger(__name__)

CHUNK_TARGET_CHARS = 10_000  # 目標每塊 8–12K 字符（260806b §3.1）

# 真正的抽取邏輯與其閾值都在 extract_worker.py（跑在受限子行程裏）。這裏只
# 轉出「訊息文案要用到」的那幾個常數，避免同一個數字寫兩遍。
MAX_PDF_PAGES = _ew.MAX_PDF_PAGES
MAX_EXTRACTED_CHARS = _ew.MAX_EXTRACTED_CHARS

# ---- 受限子行程（260807）：不可信檔案的解析一律外包出去 ----
#
# 上一輪只在 Python 層設閾值猜函式庫的記憶體用量，被構造出來的檔案繞過了
# （10 頁 × 每頁一個 60MB 展開流，每個單流都低於 pypdf 的 75MB 上限，一個都
# 不觸發，614KB 的來源檔卻能推到 +677MB）。現在改由作業系統封頂：解析跑在
# extract_worker.py 的獨立行程裏，那個行程自己把 RLIMIT_AS 釘死。詳細理由與
# 「為什麼不用 multiprocessing」見 extract_worker.py 頂部。
#
# ⚠ 本模組（父行程）此後不再直接解析任何不可信內容。views_sources.py 只對
# 上傳的位元組做「魔數比對 ＋ sha256」——兩者都不需要理解檔案結構、成本與
# 內容無關。要維持這條不變式：新增任何「先偷看一眼檔案內容」的邏輯，都應該
# 加進 worker，而不是加在這裏。

# 位址空間上限＝單次解析的記憶體天花板。
#
# 抓這個數字的依據（260807 本機實測，量的是 worker 子行程完整跑完一次的峰值
# RSS，已含結果 JSON 的序列化）：
#     18.7MB / 1057 頁（漢字密排）  → 254MB   ← 真實檔案裏量到的最壞值
#     25.5MB /  泰文哲學史          → 130MB
#     20.6MB /  巴利《清淨道論》    → 142MB
#     21.9MB /  Sarvadarśana English → 88MB
#     59.8MB /  844 頁（掃描版）    → 154MB
#      6.4MB / 1064 頁（493 萬字）  → 123MB
#   ── 對照組 ──
#      614KB / 10 頁 × 60MB 展開流  → 706MB   ← 上一輪繞過所有 Python 層閾值的炸彈
# 512MB 正好落在兩群之間：比真實檔案的最壞值高一倍，比已知的攻擊形態低。
# 但要說清楚——這條線的作用**不是**分辨善意與惡意。一個刻意調到 500MB 的
# 炸彈當然過得了，那沒關係：它被封在一個 512MB 的行程裏，爆不到別人。這條線
# 要保證的只有兩件事：真實檔案不會被誤殺，以及任何檔案都吃不掉整台伺服器。
# 位址空間（RLIMIT_AS 管的）會比實際佔用再高一截（Linux 單執行緒 CPython 約
# +60~100MB），所以上面的 RSS 數字對這個上限來說已經是偏樂觀的下界。
#
# 為什麼不能再往上加：伺服器 MemoryMax=2G（cgroup 層級，子行程仍在同一個
# cgroup 裏，所以 RLIMIT_AS 與 MemoryMax 是「兩層同時生效、取較嚴者」的關係
# ——RLIMIT_AS 保證單一子行程不會超過 512MB，MemoryMax 保證整個服務的總和不
# 超過 2G）。常駐約 650MB，父行程每個上傳請求另外持有原件位元組（≤25MB）與
# 抽出的全文（≤500 萬字，天城體約 20MB）＋JSON 中間物，抓 100MB。於是
#     650 ＋ 併發數 × 512 ＋ 併發數 × 100 ≤ 2048
# 併發 1 → 1.26GB（餘 0.78GB，舒服）；併發 2 → 1.87GB（只餘 0.18GB，太緊）。
# 所以預設把「同時進行的抽取」限制成 1 個（見 _EXTRACT_SEM）。要調高併發，
# 必須同步調低這個上限，兩個數字是綁在一起的。
EXTRACT_ADDRESS_SPACE_BYTES = int(
    os.environ.get("KOSA_EXTRACT_MEM_MB", 512)) * 1024 * 1024

# 掛鐘逾時：與記憶體無關的獨立一層，擋的是「不吃記憶體但跑不完」——上一輪的
# 預掃描原型正是踩到這種迴圈缺陷。子行程內另有 RLIMIT_CPU 作為同層的備份
# （見 extract_worker.apply_rlimits），兩者都設是因為它們漏的東西不一樣：
# RLIMIT_CPU 只算 CPU 時間，卡在 I/O 上不動的行程它管不着；掛鐘逾時管得着。
#
# 120 秒的依據：本機 1057 頁抽全文 18.7 秒（M5）；生產機 CPU 若慢 3 倍，
# 頁數上限 2000 頁約需 110 秒。這是「合法檔案的最壞情況」，不是常見值——
# 正常的三十頁論文在 1 秒內完成。
# ⚠ 這個值必須小於反向代理的上游逾時（Caddy 預設不設上限，目前無衝突）。
EXTRACT_TIMEOUT_SECONDS = int(os.environ.get("KOSA_EXTRACT_TIMEOUT", 120))

# 同時進行的抽取數。預設 1 的理由見上面的記憶體算式：它把「4 個併發惡意上傳
# 一起爆」從「但願不會發生」變成算術上不可能。本站規模（單人維護、學生個位
# 數）下序列化抽取的代價可以忽略。
# ⚠ 這是 threading 層級的號誌，只在「單行程多執行緒」的部署下成立（waitress
# --threads=4 正是如此）。哪天換成多行程 WSGI（gunicorn -w N），這個號誌會
# 退化成「每個 worker 行程各 1 個」，上面的算式要重算。
# max(1, …)：設成 0 會讓號誌永遠拿不到，等於整個上傳功能靜默失效——這種
# 「一個環境變量打錯就悄悄壞掉」的形狀不留。
EXTRACT_CONCURRENCY = max(1, int(os.environ.get("KOSA_EXTRACT_CONCURRENCY", 1)))
# 排隊等不到就放棄，回 503 讓使用者稍後重試。上限存在的理由：不讓等待中的
# 請求把 4 個 waitress 執行緒全佔住——那等於一次慢上傳就讓全站無法回應。
EXTRACT_QUEUE_WAIT_SECONDS = 30
# 結果檔的讀取上限（IPC 封頂）。worker 自己已先把全文截到 500 萬字，正常情況
# 下最大約 20MB；這一層防的是 worker 因為某種我們沒想到的原因寫出巨檔，父
# 行程傻傻整個讀進來又把記憶體吃掉一次。worker 那邊另有 RLIMIT_FSIZE=48MB
# 讓「寫」這個動作本身也有硬上限。
# ⚠ 這個 RLIMIT_FSIZE 比看起來重要：生產的 systemd unit 開了 PrivateTmp=true，
# 而 PrivateTmp 給的 /tmp 是 tmpfs（記憶體支撐的檔案系統）。也就是說子行程寫
# 進暫存目錄的位元組是**算進 cgroup 的 MemoryMax 額度的**，寫檔在這台機器上
# 等同於吃記憶體，不能只靠 RLIMIT_AS 管。
MAX_RESULT_BYTES = 32 * 1024 * 1024

_EXTRACT_SEM = threading.BoundedSemaphore(EXTRACT_CONCURRENCY)
_WORKER_PATH = os.path.abspath(_ew.__file__)

# ---- 判斷②：掃描版PDF的版面/文種分類（260829）----
#
# 渲染頁面圖那一步沿用上面 _EXTRACT_SEM（同樣是解析不可信PDF，資源風險同
# 一等級，見 render_sample_pages() docstring）。但接下來呼叫 Gemini 的網路
# 請求是另一種風險形狀——不吃本機記憶體/CPU，吃的是「同時有幾個 waitress
# 執行緒卡在等網路回應」。全站只有4個執行緒，這裡另開一個獨立、較寬鬆的
# 號誌：允許2個同時進行的分類呼叫（網路I/O等待，不是CPU/記憶體密集，給
# 比 EXTRACT_CONCURRENCY 更高的並行度合理），但仍然遠低於4，留給其他站上
# 流量餘裕，不會被「同時來了幾個掃描件上傳」一次佔滿。
CLASSIFY_CONCURRENCY = max(1, int(os.environ.get("KOSA_CLASSIFY_CONCURRENCY", 2)))
CLASSIFY_QUEUE_WAIT_SECONDS = 20
_CLASSIFY_SEM = threading.BoundedSemaphore(CLASSIFY_CONCURRENCY)

# 給使用者看的訊息一律講人話，不吐內部實作細節（不說「解壓比超過閾值」「被
# RLIMIT_AS 殺掉」之類）。PDF 跟 docx 共用其中幾句，所以措辭要對兩種格式都成立。
_UNSAFE_ARCHIVE_MSG = ("檔案內部結構異常，無法安全處理。"
                       "請確認檔案未損壞，或用原始軟體另存新檔後重傳。")
_BAD_DOCX_MSG = ("這不是有效的 Word .docx 檔（內部結構不完整）。"
                 "請確認檔案未損壞，或在 Word 裡另存新檔後重傳。")
_TOO_MANY_PAGES_MSG = (f"這份 PDF 的頁數超過單檔上限（{MAX_PDF_PAGES} 頁）。"
                       "請拆分成多份後分次上傳。")
_NO_TEXT_LAYER_MSG = "此 PDF 無可用文字層（掃描版）。目前無法接入討論；OCR 支援在計劃中。"
# 資源類失敗（記憶體封頂／逾時／被系統終止）合用一句：對使用者而言這三者的
# 補救動作是同一個，而區分它們只會洩漏內部實作。
_TOO_HEAVY_MSG = ("這個檔案處理起來過於龐大或複雜，已超過單檔的處理上限。"
                  "請改用頁數較少的版本，或拆分後分次上傳。")
_BUSY_MSG = "伺服器正在處理另一份上傳，請稍候幾秒後重試。"
_ENCRYPTED_MSG = "此 PDF 受密碼保護。請先在原始軟體中解除密碼保護後重新上傳。"
_RENDER_FAILED_MSG = "無法讀取此 PDF 的頁面內容以進行版面判斷，請確認檔案未損壞。"

_REASON_MSG = {
    _ew.REASON_UNSAFE_ARCHIVE: _UNSAFE_ARCHIVE_MSG,
    _ew.REASON_BAD_DOCX: _BAD_DOCX_MSG,
    _ew.REASON_TOO_MANY_PAGES: _TOO_MANY_PAGES_MSG,
    _ew.REASON_NO_TEXT_LAYER: _NO_TEXT_LAYER_MSG,
    _ew.REASON_ENCRYPTED: _ENCRYPTED_MSG,
    _ew.REASON_RENDER_FAILED: _RENDER_FAILED_MSG,
}


def _fail(msg: str, busy: bool = False, reason: str = None) -> dict:
    return {"ok": False, "page_lens": None, "full_text": "", "error": msg,
            "busy": busy, "reason": reason}


# 曝露給 views_sources.py 用——判斷②（掃描版版面分類）只在「無文字層」這個
# specific 原因時才觸發，其餘拒收原因（頁數超標、檔案本身壞掉…）不該白白
# 燒一次渲染+AI呼叫，呼叫端拿這個常數做比對，不用另外 import extract_worker。
NO_TEXT_LAYER_REASON = _ew.REASON_NO_TEXT_LAYER


def _run_worker(path: Path, kind: str) -> dict:
    """在受限子行程裏解析 path，回傳與舊 extract_pdf/extract_docx 同形狀的 dict
    （多一個 busy 欄位，呼叫端據此決定回 503 還是 422）。

    父行程要能分辨四種結局，缺一不可：
      ① 退出碼 0 且結果檔在      → 正常返回（內容可能仍是「可預期的拒收」）
      ② 退出碼 EXIT_RESOURCE     → 子行程自己抓到 MemoryError（RLIMIT_AS 生效
                                    的「乾淨」路徑）
      ③ 退出碼為負               → 被信號殺死：-9 多半是 cgroup 的 OOM killer，
                                    -24/-25 是撞上 RLIMIT_CPU/RLIMIT_FSIZE
      ④ TimeoutExpired           → 掛鐘逾時，run() 已代為 SIGKILL 並回收
    ②③④ 對使用者是同一句話，但日誌要分得開，否則出事時無從判斷是哪一層攔下的。
    """
    if not _EXTRACT_SEM.acquire(timeout=EXTRACT_QUEUE_WAIT_SECONDS):
        log.warning("extract: queue full, rejecting upload (kind=%s)", kind)
        return _fail(_BUSY_MSG, busy=True)
    try:
        return _run_worker_locked(path, kind)
    finally:
        _EXTRACT_SEM.release()


def _run_worker_locked(path: Path, kind: str) -> dict:
    workdir = tempfile.mkdtemp(prefix="kosa-extract-")
    spec_path = os.path.join(workdir, "spec.json")
    out_path = os.path.join(workdir, "out.json")
    err_path = os.path.join(workdir, "err.txt")
    try:
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump({
                "kind": kind,
                "in": str(path),
                "out": out_path,
                "address_space_bytes": EXTRACT_ADDRESS_SPACE_BYTES,
                "cpu_seconds": EXTRACT_TIMEOUT_SECONDS,
                "file_size_bytes": 48 * 1024 * 1024,
            }, fh)

        try:
            with open(err_path, "wb") as errfh:
                # stderr 導到檔案而非 PIPE：PIPE 會把子行程吐出來的東西無上限地
                # 收進父行程記憶體，那正是我們要避免的形狀（pdfminer 對畸形檔案
                # 可以刷出非常多警告）。檔案這邊有子行程的 RLIMIT_FSIZE 兜底，
                # 而且我們只讀尾巴幾 KB。
                proc = subprocess.run(
                    [sys.executable, _WORKER_PATH, spec_path],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=errfh, timeout=EXTRACT_TIMEOUT_SECONDS,
                )
        except subprocess.TimeoutExpired:
            # run() 逾時後已代為 kill() 並 wait()，不會留下殭屍行程。
            log.warning("extract: worker timed out after %ss (kind=%s)",
                        EXTRACT_TIMEOUT_SECONDS, kind)
            return _fail(_TOO_HEAVY_MSG)
        except OSError as e:
            # 連行程都起不來（venv 路徑錯、fd 耗盡…）——這是伺服器端故障，
            # 不是檔案的問題，但對使用者只能給同一句「處理不了」。
            log.error("extract: failed to spawn worker: %s", e)
            return _fail(_TOO_HEAVY_MSG)

        rc = proc.returncode
        if rc != 0:
            log.warning("extract: worker rc=%s (kind=%s) stderr=%r",
                        rc, kind, _tail(err_path))
            # rc < 0 ＝ 被信號殺死（-9 cgroup OOM killer／-24 RLIMIT_CPU／
            # -25 RLIMIT_FSIZE）。這幾種與 EXIT_RESOURCE 對使用者是同一件事。
            if rc == _ew.EXIT_RESOURCE or rc < 0:
                return _fail(_TOO_HEAVY_MSG)
            # EXIT_ERROR / EXIT_BAD_SPEC：解析真的壞了或我們自己的 bug。
            return _fail(_BAD_DOCX_MSG if kind == "docx" else _NO_TEXT_LAYER_MSG)

        try:
            size = os.path.getsize(out_path)
        except OSError:
            log.error("extract: worker rc=0 but no result file (kind=%s)", kind)
            return _fail(_TOO_HEAVY_MSG)
        if size > MAX_RESULT_BYTES:
            log.error("extract: result file too large (%s bytes)", size)
            return _fail(_TOO_HEAVY_MSG)

        try:
            with open(out_path, "r", encoding="utf-8") as fh:
                result = json.load(fh)
        except Exception as e:
            log.error("extract: unreadable result file: %s", e)
            return _fail(_TOO_HEAVY_MSG)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    if result.get("status") != "ok":
        reason = result.get("reason")
        return _fail(_REASON_MSG.get(reason, _UNSAFE_ARCHIVE_MSG), reason=reason)
    # pages/total_pages 只有 render_sample_pages() 這條路徑會用到，文字抽取
    # 呼叫端（extract_pdf/extract_docx）不讀這兩個鍵，維持向下相容——同一個
    # worker 分派函式服務兩種不同形狀的結果，不新開一條平行的父行程邏輯。
    return {"ok": True, "page_lens": result.get("page_lens"),
            "full_text": result.get("full_text", ""), "error": None,
            "busy": False, "rlimits": result.get("rlimits"),
            "pages": result.get("pages"), "total_pages": result.get("total_pages")}


def _tail(path: str, n: int = 2000) -> str:
    """讀錯誤輸出的尾巴。刻意有上限——這是日誌，不該讓它變成第二個記憶體洞。"""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - n))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def extract_pdf(path: Path) -> dict:
    """回傳 {ok, page_lens, full_text, error, busy}。

    260807 起真正的解析在 extract_worker.py 的受限子行程裏；本函式只負責派工與
    把原因碼翻成人話。回傳的是 page_lens（每頁字元數）而不是每頁全文——
    build_chunks 只用得到長度，傳全文等於在 IPC 上把同一份文字送兩遍。"""
    return _run_worker(path, "pdf")


def extract_docx(path: Path) -> dict:
    """python-docx（MIT）抽段落文字——260806b §2.2：無「掃描版」問題，無版面歧義。

    260807：docx 也一併走子行程隔離。上一輪的串流預檢（現在在
    extract_worker.check_docx_archive）本身是有效的、實測峰值只有 0.4MB，予以
    保留；但它擋的是「解壓總量」，而解壓之後 lxml 建樹的膨脹係數（實測約 12 倍）
    仍然是一個估出來的數字。判斷是：預檢留着當便宜的第一道閘門（錯誤訊息精準），
    RLIMIT_AS 當不依賴任何係數估算的底線。兩層漏的東西不一樣，不算疊床架屋。"""
    return _run_worker(path, "docx")


def render_sample_pages(path: Path) -> dict:
    """回傳 {ok, pages, total_pages, error, busy}。pages 是
    [{"page_number", "jpeg_b64", "ink_ratio"}, ...]。

    KOSA 判斷②（版面/文種判斷）的第一步：抽樣渲染代表性頁面成圖，供
    gemini_layout_client.classify_layout() 送去雲端模型判斷。跟
    extract_pdf() 共用同一個受限子行程機制與 _EXTRACT_SEM 併發號誌——
    渲染同樣是在解析不可信的 PDF，資源風險與文字抽取同一等級，沒有理由
    另開一條不受這道號誌管控的路徑。"""
    return _run_worker(path, "pdf_render_sample")


def classify_scanned_pdf(path: Path) -> dict:
    """判斷②的完整流程：抽樣渲染→送 Gemini 分類。回傳
    {"ok", "classification", "error"}。

    "ok": False 涵蓋兩種不同層次的失敗（渲染失敗、AI呼叫基礎設施失敗），
    呼叫端（views_sources.py）統一當「這次無法分類，退回原本的拒收訊息」
    處理——不區分是哪一層失敗，因為對使用者而言補救動作一樣（稍後再試），
    區分反而洩漏內部實作。"classification" 只有 "ok": True 時才非 None，
    且其內容本身可能是 status="uncertain"/"unreadable"/"unsupported"——
    那是模型的正常判斷結果，不是這個函式的錯誤，呼叫端要自己看
    classification["status"] 決定要不要顯示更進一步的提示。"""
    render = render_sample_pages(path)
    if not render["ok"]:
        return {"ok": False, "classification": None, "error": render["error"]}
    pages = render.get("pages") or []

    if not _CLASSIFY_SEM.acquire(timeout=CLASSIFY_QUEUE_WAIT_SECONDS):
        log.warning("layout classify: queue full, skipping AI classification")
        return {"ok": False, "classification": None, "error": _BUSY_MSG}
    try:
        from . import gemini_layout_client as _glc
        try:
            result = _glc.classify_layout(pages)
        except _glc.LayoutClassificationFailed as e:
            log.warning("layout classify failed: %s", e)
            return {"ok": False, "classification": None,
                    "error": "版面判斷暫時無法使用，請稍後再試或聯絡站方。"}
    finally:
        _CLASSIFY_SEM.release()
    return {"ok": True, "classification": result, "error": None}


def build_chunks(full_text: str, page_lens) -> list:
    """分塊索引：PDF 有頁邊界時按頁聚合至 ~CHUNK_TARGET_CHARS 字符一塊，頁碼進
    label；無頁邊界（Word／截斷過的 PDF）退化成按字符數簡單切段。回傳
    [{"l":"pp.1-12","s":<字符偏移>,"n":<長度>}, ...]，與 chapters.json 的
    {l,s,n} 同構（260806b §3.1）。

    260807：第二個參數由「每頁全文的 list」改成「每頁字元數的 list」。本函式
    從來只用得到長度，而讓子行程把每頁全文也傳回來，等於在 IPC 上把同一份文字
    送兩遍（500 萬字的天城體＝多 15MB）。"""
    chunks = []
    if page_lens:
        offset = 0
        buf_start_page = 1
        buf_start_offset = 0
        buf_len = 0
        n_pages = len(page_lens)
        for i, page_len in enumerate(page_lens, start=1):
            # +2 為 "\n\n".join(pages) 的頁間分隔符——但只在「後面還有頁」時才真的
            # 存在（join 不會在最後一個元素後面加分隔符），最後一頁必須不加，
            # 否則塊長度總和會比 full_text 實際長度多 2（260806c CP3-2 實測抓到）。
            plen = page_len + (2 if i < n_pages else 0)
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
