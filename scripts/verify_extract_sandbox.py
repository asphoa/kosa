# -*- coding: utf-8 -*-
"""【驗證用腳本，不是網站執行期的一部分】受限子行程解壓炸彈防護的生產環境驗收。

## 為什麼需要這個腳本

`app/extract_worker.py` 的第一道底線是 `RLIMIT_AS`（位址空間硬上限），而
**這一條在 macOS 上完全不生效**（Darwin 的 setrlimit 對 RLIMIT_AS 要嘛不支援、
要嘛直接抛 ValueError）。開發機是 macOS，所以本機測試無論多綠，都證明不了記憶體
封頂真的有效——本機能驗的只有「子行程機制、逾時、IPC、各種失敗分支的分流」。

這個腳本就是那塊缺口的補丁：把它放到 Linux 生產機上手動跑一次，用真的炸彈檔
驗真的上限。

## 怎麼用

    cd /opt/kosa/app
    sudo -u kosa /opt/kosa/venv/bin/python scripts/verify_extract_sandbox.py

可選：附上一份真實的大 PDF 路徑，順帶確認新架構沒有誤殺正常檔案——

    … scripts/verify_extract_sandbox.py /path/to/一本厚書.pdf

安全性：只在暫存目錄裏造測試檔、只讀不寫網站資料，不碰資料庫、不碰
appdata、不需要停服務。手動跑時它不在 kosa-site.service 的 cgroup 裏，所以
不受 MemoryMax=2G 約束，跑炸彈也不會影響線上服務。

⚠ 唯一要注意的：跑第 4 項時會有一個子行程短暫吃到約 0.5GB。機器閒置記憶體
少於 1GB 的話先別跑。
"""
import os
import resource
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import user_sources as us          # noqa: E402
from app import extract_worker as ew        # noqa: E402

# Linux 的 ru_maxrss 單位是 KB，macOS 是 byte。
_RSS_DIV = 1024 if sys.platform.startswith("linux") else 1024 * 1024

results = []


def report(name, ok, detail=""):
    results.append((name, ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if detail:
        for line in str(detail).splitlines():
            print(f"         {line}")


def measure(kind: str, path: Path) -> dict:
    """在一個「乾淨的量測行程」裏跑一次抽取，回傳該次的子行程峰值。

    為什麼要多一層行程：`getrusage(RUSAGE_CHILDREN).ru_maxrss` 是「本行程所有
    子行程的歷史最大值」，是單調遞增的。若直接在本行程裏連續量好幾份檔案，
    第一份炸彈的 706MB 會一路污染後面每一項的讀數（看起來像「正常檔案也吃了
    706MB」）。每次量測開一個新行程，讀數才是這一份檔案自己的。"""
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                        "--measure", kind, str(path)],
                       capture_output=True, text=True)
    for line in (p.stdout or "").splitlines():
        if line.startswith("MEASURE "):
            import json
            return json.loads(line[len("MEASURE "):])
    return {"error_text": f"量測行程失敗 rc={p.returncode}: {(p.stderr or '')[-300:]}",
            "ok": False, "peak_mb": -1}


def _measure_mode(kind: str, path: str) -> int:
    import json
    import time
    t0 = time.time()
    r = us.extract_pdf(Path(path)) if kind == "pdf" else us.extract_docx(Path(path))
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / _RSS_DIV
    print("MEASURE " + json.dumps({
        "ok": bool(r["ok"]), "error_text": r.get("error") or "",
        "chars": len(r.get("full_text") or ""), "peak_mb": round(peak, 1),
        "seconds": round(time.time() - t0, 1), "rlimits": r.get("rlimits"),
    }, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- 測試檔

def make_bomb_pdf(out: Path, n_pages=10, size=60 * 1024 * 1024):
    """N 頁，每頁一個解壓後 size 位元組的 FlateDecode 流。單流刻意低於 pypdf 自身的
    75MB 上限，所以 pypdf 的內建防線一個都不會觸發——上一輪就是被這個形態繞過的。"""
    payload = zlib.compress(b" " * size, 9)
    page_ids = [3 + 2 * i for i in range(n_pages)]
    stream_ids = [4 + 2 * i for i in range(n_pages)]
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Count %d /Kids [%s] >>"
               % (n_pages, b" ".join(b"%d 0 R" % p for p in page_ids))}
    for p, s in zip(page_ids, stream_ids):
        objs[p] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                   b"/Contents %d 0 R /Resources << >> >>" % s)
    body = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num in sorted(set(list(objs) + stream_ids)):
        offsets[num] = len(body)
        if num in objs:
            body += b"%d 0 obj\n" % num + objs[num] + b"\nendobj\n"
        else:
            body += (b"%d 0 obj\n<< /Length %d /Filter /FlateDecode >>\nstream\n"
                     % (num, len(payload)) + payload + b"\nendstream\nendobj\n")
    xref_off, maxn = len(body), max(offsets) + 1
    body += b"xref\n0 %d\n0000000000 65535 f \n" % maxn
    for num in range(1, maxn):
        body += b"%010d 00000 n \n" % offsets.get(num, 0)
    body += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
             % (maxn, xref_off))
    out.write_bytes(bytes(body))
    return out


def make_bomb_docx(out: Path, size=200 * 1024 * 1024):
    import zipfile
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<x/>")
        zf.writestr("word/document.xml",
                    b"<w:document>" + b" " * size + b"</w:document>")
    return out


# ---------------------------------------------------------------- 各項檢查

def check_platform():
    print("\n=== 0. 平台與設定 ===")
    print(f"  platform            : {sys.platform}")
    print(f"  python              : {sys.executable}")
    print(f"  worker              : {us._WORKER_PATH}")
    print(f"  RLIMIT_AS 上限      : {us.EXTRACT_ADDRESS_SPACE_BYTES // 1024 // 1024} MB")
    print(f"  掛鐘逾時            : {us.EXTRACT_TIMEOUT_SECONDS} s")
    print(f"  同時抽取數          : {us.EXTRACT_CONCURRENCY}")
    report("跑在 Linux 上（RLIMIT_AS 只有在這裏才生效）",
           sys.platform.startswith("linux"),
           "" if sys.platform.startswith("linux")
           else "→ 這個腳本在非 Linux 上跑不出結論，請到生產機上執行。")


def check_rlimit_enforced():
    """最直接的一項：與 PDF 無關，只問這個核心到底認不認 RLIMIT_AS。"""
    print("\n=== 1. 這台機器上 RLIMIT_AS 真的會擋住配置嗎 ===")
    code = (
        "import resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_AS, (100*1024*1024, 100*1024*1024))\n"
        "try:\n"
        "    b = bytearray(300*1024*1024)\n"
        "    print('ALLOCATED')\n"
        "except MemoryError:\n"
        "    print('MEMORYERROR')\n"
    )
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    out = (p.stdout or "").strip()
    report("上限 100MB 的行程配置 300MB 會失敗",
           out == "MEMORYERROR" or p.returncode < 0,
           f"stdout={out!r} rc={p.returncode} stderr={(p.stderr or '')[-200:]!r}")


def check_worker_reports_rlimit(tmp: Path):
    """worker 每次都會把「哪幾條上限真的設上了」寫進結果，這裏把它印出來。"""
    print("\n=== 2. worker 自報的上限狀態 ===")
    ok_pdf = Path(__file__).resolve().parent.parent / "static/files/goldendict-introduction.pdf"
    if not ok_pdf.exists():
        report("找得到一份正常 PDF 來探測", False, f"缺 {ok_pdf}")
        return
    m = measure("pdf", ok_pdf)
    rl = m.get("rlimits") or {}
    print(f"  rlimits = {rl}")
    report("正常 PDF 仍能抽取成功", m["ok"], f"chars={m.get('chars')}")
    report("RLIMIT_AS 已實際套用（不是 SKIPPED / FAILED）",
           isinstance(rl.get("address_space"), int),
           f"address_space={rl.get('address_space')!r}")


def check_bomb_pdf(tmp: Path):
    print("\n=== 3. PDF 多流解壓炸彈（上一輪繞過所有 Python 層閾值的那一個）===")
    bomb = make_bomb_pdf(tmp / "bomb.pdf")
    print(f"  來源檔大小          : {bomb.stat().st_size / 1024:.0f} KB")
    print(f"  展開後應為          : 10 × 60MB = 600MB")
    m = measure("pdf", bomb)
    report("炸彈被拒收（沒有被當成正常文獻收下）", not m["ok"], f"error={m['error_text']!r}")
    limit_mb = us.EXTRACT_ADDRESS_SPACE_BYTES / (1024 * 1024)
    report(f"子行程峰值沒有超過上限（{limit_mb:.0f}MB）",
           0 <= m["peak_mb"] <= limit_mb * 1.05,
           f"本次子行程峰值 RSS = {m['peak_mb']:.0f} MB\n"
           "對照：macOS 上這一項會量到約 706MB —— RLIMIT_AS 在那裏不生效，\n"
           "      正是這個腳本存在的理由。Linux 上應該明顯低於上限。")


def check_bomb_docx(tmp: Path):
    print("\n=== 4. DOCX 解壓炸彈（zip 部件解壓後 200MB）===")
    bomb = make_bomb_docx(tmp / "bomb.docx")
    print(f"  來源檔大小          : {bomb.stat().st_size / 1024:.0f} KB")
    m = measure("docx", bomb)
    report("炸彈被拒收", not m["ok"], f"error={m['error_text']!r}")
    report("子行程峰值極低（串流預檢在解壓前就攔下了）", 0 <= m["peak_mb"] < 120,
           f"本次子行程峰值 RSS = {m['peak_mb']:.0f} MB")


def check_timeout(tmp: Path, real_pdf: Path | None):
    print("\n=== 5. 掛鐘逾時會真的終止子行程 ===")
    target = real_pdf if real_pdf and real_pdf.exists() else None
    if target is None:
        print("  （略過：需要一份夠大、解析要花幾秒的真實 PDF，請以參數傳入）")
        return
    import time
    saved = us.EXTRACT_TIMEOUT_SECONDS
    us.EXTRACT_TIMEOUT_SECONDS = 2
    t0 = time.time()
    r = us.extract_pdf(target)
    el = time.time() - t0
    us.EXTRACT_TIMEOUT_SECONDS = saved
    report("2 秒逾時後有回應、沒有掛住", el < 8, f"實際 {el:.1f}s，ok={r['ok']}")


def check_real_file(real_pdf: Path | None):
    print("\n=== 6. 正常大檔沒有被誤殺（可選）===")
    if not real_pdf or not real_pdf.exists():
        print("  （略過：未提供真實 PDF 路徑）")
        print("  建議：拿一本 800 頁以上、20MB 左右的 born-digital 書測一次，")
        print("        同時記下耗時——那個秒數決定 EXTRACT_TIMEOUT_SECONDS 抓得對不對。")
        return
    m = measure("pdf", real_pdf)
    el = m.get("seconds", 0)
    report("真實大檔抽取成功", m["ok"],
           f"chars={m.get('chars')} 耗時={el:.1f}s 子行程峰值={m['peak_mb']:.0f}MB")
    limit_mb = us.EXTRACT_ADDRESS_SPACE_BYTES / (1024 * 1024)
    if m["peak_mb"] > limit_mb * 0.6:
        print(f"  ⚠ 這一份就用掉了記憶體上限（{limit_mb:.0f}MB）的六成以上。")
        print("    再大一點的書可能會被誤殺 → 考慮調高 KOSA_EXTRACT_MEM_MB，")
        print("    但要同步重算 user_sources.py 裏那條「650 ＋ 併發×上限」的算式。")
    if el > us.EXTRACT_TIMEOUT_SECONDS * 0.5:
        print(f"  ⚠ 這一份就用掉了逾時上限（{us.EXTRACT_TIMEOUT_SECONDS}s）的一半以上。")
        print("    生產機比開發機慢的話，頁數更多的書會撞逾時 → 要嘛調高")
        print("    KOSA_EXTRACT_TIMEOUT，要嘛把 extract_worker.MAX_PDF_PAGES 調低。")


def main():
    # 內部模式：被 measure() 以子行程身分呼叫，量一次乾淨的峰值後就退出。
    if len(sys.argv) > 3 and sys.argv[1] == "--measure":
        return _measure_mode(sys.argv[2], sys.argv[3])

    real_pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory(prefix="kosa-verify-") as d:
        tmp = Path(d)
        check_platform()
        check_rlimit_enforced()
        check_worker_reports_rlimit(tmp)
        check_bomb_pdf(tmp)
        check_bomb_docx(tmp)
        check_timeout(tmp, real_pdf)
        check_real_file(real_pdf)
    bad = [n for n, ok in results if not ok]
    print("\n" + "=" * 60)
    print("失敗項目：" + (", ".join(bad) if bad else "無（全部通過）"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
