#!/usr/bin/env python3
"""在 kosa .venv 執行生成前預檢，或以 test_client 對真書執行 §B.6 A1–A7。"""
import argparse
from collections import deque
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata


SITE = Path(__file__).resolve().parents[1]
FILE_PAGE_RE = re.compile(r"<\\?!-- file page (\d+) -->")


class ScanLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if re.fullmatch(r"scan-\d{4}", attrs.get("id", "")):
            self.anchors.append((tag, attrs["id"], attrs.get("href")))


def latin_words(text):
    words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text), re.UNICODE)
    return {word.casefold() for word in words if len(word) >= 4
            and all("LATIN" in unicodedata.name(char, "") for char in word)}


def precheck(args):
    """不初始化應用或帳號，也不讀取 page_map。"""
    report = {"mode": "precheck", "slug": args.slug, "complete_md_sha256": None,
              "markers": 0, "anchors": 0, "residual_count": 0,
              "residual_sample": [], "pass": False}
    try:
        from app import config, content

        complete = config.CONTENT_ROOT / args.slug / f"{args.slug}_complete.md"
        payload = complete.read_bytes()
        report["complete_md_sha256"] = hashlib.sha256(payload).hexdigest()
        text = payload.decode("utf-8")
        report["markers"] = len(FILE_PAGE_RE.findall(text))
        html, residuals = content.render_with_facsimile_links(text, args.slug)
        parser = ScanLinks()
        parser.feed(html)
        ids = [anchor for _, anchor, _ in parser.anchors]
        anchors = sum(tag == "a" for tag, _, _ in parser.anchors)
        report.update(anchors=anchors, residual_count=len(residuals),
                      residual_sample=residuals[:5])
        report["pass"] = (not residuals and anchors == report["markers"]
                          and report["markers"] > 0 and len(ids) == len(set(ids)))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["pass"] else 1


def alignment_check(page_map, source, destination):
    page_count = len(page_map["pages"])
    sample_count = min(10, page_count)
    rng = random.Random(20261012)
    initial = rng.sample(range(1, page_count + 1), sample_count)
    detail = {"seed": 20261012, "initial_sample": sorted(initial), "samples": [],
              "not_applicable": [], "threshold": {"better_than_adjacent": 9, "hit_ge_0.5": 8}}
    if page_count < 2:
        detail["error"] = "不足兩頁，無法與鄰頁比較"
        return False, detail
    tesseract = shutil.which("tesseract")
    if tesseract is None and Path("/opt/homebrew/bin/tesseract").is_file():
        tesseract = "/opt/homebrew/bin/tesseract"
    tessdata = Path("~/Claude/ocr/tessdata_best").expanduser()
    if tesseract is None:
        detail["error"] = "tesseract 不存在"
        return False, detail
    if not (tessdata / "deu.traineddata").is_file():
        detail["error"] = f"deu.traineddata 不存在：{tessdata}"
        return False, detail
    pages = {page["scan_index"]: page for page in page_map["pages"]}
    pending = deque(initial)
    remaining = [n for n in range(1, page_count + 1) if n not in initial]
    while pending:
        n = pending.popleft()
        jpeg = (destination / pages[n]["image_file"]).resolve()
        if not jpeg.is_relative_to(destination.resolve()):
            raise ValueError(f"page {n}: image_file 越出書夾")
        command = [tesseract, str(jpeg), "stdout", "-l", "deu", "--psm", "6",
                   "--tessdata-dir", str(tessdata)]
        # 不傳 env：繼承現有環境，保留 macOS 沙箱所需的 TMPDIR。
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        if result.returncode:
            detail["error"] = {"scan_index": n, "command": command,
                               "exit_code": result.returncode, "stderr": result.stderr}
            return False, detail
        words = latin_words(result.stdout)
        if not words and n in (1, 3):
            # 繼續同一 RNG 狀態，每次從未用頁號取下一個，不重置種子。
            if not remaining:
                detail["not_applicable"].append({"scan_index": n, "reason": "W 為空",
                                                  "replacement": None, "command": command})
                detail["error"] = "沒有未用頁面可替換空白頁樣本"
                return False, detail
            replacement = rng.sample(remaining, 1)[0]
            remaining.remove(replacement)
            pending.append(replacement)
            detail["not_applicable"].append({"scan_index": n, "reason": "W 為空",
                                              "replacement": replacement, "command": command})
            continue
        adjacent = n + 1 if n < page_count else n - 1
        page_words = latin_words((source / "pages" / f"page_{n:04d}.md").read_text(encoding="utf-8"))
        adjacent_words = latin_words((source / "pages" / f"page_{adjacent:04d}.md").read_text(encoding="utf-8"))
        hit = len(words & page_words) / len(words) if words else 0.0
        hit_adj = len(words & adjacent_words) / len(words) if words else 0.0
        detail["samples"].append({"scan_index": n, "adjacent": adjacent,
                                  "word_count": len(words), "hit_n": hit, "hit_adj": hit_adj,
                                  "command": command, "stderr": result.stderr})
    samples = detail["samples"]
    better = sum(s["hit_n"] > s["hit_adj"] for s in samples)
    half = sum(s["hit_n"] >= 0.5 for s in samples)
    detail.update(better_than_adjacent=better, hit_ge_0_5=half)
    return len(samples) == sample_count and better >= 9 and half >= 8, detail


def check_all(args):
    from app import create_app, auth, config, content, db, inventory

    app = create_app()
    app.config["TESTING"] = True
    conn = db.get_db()
    with conn:
        for name in ("asphodelus", "student1"):
            db.create_user(conn, name, auth.hash_password("facsimile-test-password"),
                           email=f"{name}@example.com")
    conn.close()
    student = app.test_client()
    login_page = student.get("/login")
    token = re.search(rb'name="_csrf" value="([^"]+)"', login_page.data).group(1).decode()
    response = student.post("/login", data={"username": "student1",
                            "password": "facsimile-test-password", "_csrf": token})
    if response.status_code != 302:
        raise RuntimeError(f"student1 登入失敗：{response.status_code}")
    with student.session_transaction() as session:
        if not session.get("uid"):
            raise RuntimeError("student1 登入後沒有 uid")
    anon = app.test_client()
    source = config.CONTENT_ROOT / args.slug
    destination = config.FACSIMILE_ROOT / args.slug
    reader_url = f"/library/{args.slug}"
    page_map = content.get_page_map(args.slug)
    expected_pages = len(page_map["pages"]) if page_map is not None else 0
    results = []

    def run(check_id, check):
        try:
            passed, detail = check()
        except Exception as exc:
            passed, detail = False, {"error": f"{type(exc).__name__}: {exc}"}
        item = {"id": check_id, "pass": bool(passed), "detail": detail}
        results.append(item)
        print(json.dumps(item, ensure_ascii=False))

    def a1():
        page_map = content.get_page_map(args.slug)
        complete = source / f"{args.slug}_complete.md"
        counts = {
            "pages_md": len(list((source / "pages").glob("*.md"))),
            "images_png": len(list((source / "images").glob("*.png"))),
            "file_page_markers": len(FILE_PAGE_RE.findall(complete.read_text(encoding="utf-8"))),
            "map_pages": len(page_map["pages"]) if page_map is not None else 0,
            "jpeg_files": len(list(destination.glob("*.jpg"))),
        }
        passed = expected_pages > 0 and all(n == expected_pages for n in counts.values())
        if args.expect_pages is not None:
            counts["expect_pages"] = args.expect_pages
            passed = passed and expected_pages == args.expect_pages
        return passed, counts

    def a2():
        failures = []
        for n in range(1, expected_pages + 1):
            for suffix in ("", "/image"):
                url = f"{reader_url}/page/{n}{suffix}"
                with student.get(url) as response:
                    ok = response.status_code == 200
                    if suffix:
                        ok = (ok and response.content_type.startswith("image/jpeg")
                              and (response.content_length or 0) > 0
                              and response.headers.get("Cache-Control") == "private, max-age=3600")
                    if not ok:
                        failures.append({"url": url, "status": response.status_code,
                                         "content_type": response.content_type,
                                         "content_length": response.content_length})
        bounds = []
        for n in (0, expected_pages + 1):
            for suffix in ("", "/image"):
                with student.get(f"{reader_url}/page/{n}{suffix}") as response:
                    bounds.append(response.status_code)
        return not failures and bounds == [404] * 4, {
            "requests": expected_pages * 2, "failures": failures, "bounds": bounds}

    def a3():
        responses = []
        for suffix in ("", "/image"):
            with anon.get(f"{reader_url}/page/1{suffix}") as response:
                responses.append({"status": response.status_code,
                                  "location": response.headers.get("Location", "")})
        return all(r["status"] == 302 and "/login" in r["location"] for r in responses), responses

    def a4():
        restricted = args.restricted_slug
        if inventory.lookup("book", restricted)["status"] != inventory.RESTRICTED:
            return False, {"error": f"{restricted} 並非清冊中的 RESTRICTED 書"}
        codes = []
        for suffix in ("", "/page/1", "/page/1/image"):
            with student.get(f"/library/{restricted}{suffix}") as response:
                codes.append(response.status_code)
        return codes[0] != 200 and codes == [codes[0]] * 3, {
            "slug": restricted, "reader": codes[0], "page": codes[1], "image": codes[2],
            "probe_strength": ("strong" if content.get_page_map(restricted) is not None else
                               "weak: restricted slug has no page_map; 404 is not evidence that the guard ran")}

    def a5():
        with student.get(reader_url) as response:
            html = response.get_data(as_text=True)
            status = response.status_code
        parser = ScanLinks()
        parser.feed(html)
        expected = [("a", f"scan-{n:04d}", f"{reader_url}/page/{n}")
                    for n in range(1, expected_pages + 1)]
        failures = []
        for _, anchor, href in parser.anchors:
            if href is None or not href.startswith(reader_url + "/page/"):
                failures.append({"anchor": anchor, "href": href, "error": "頁圖鏈接不合法"})
                continue
            with student.get(href) as response:
                if response.status_code != 200:
                    failures.append({"href": href, "status": response.status_code})
        placeholders = html.count("KOSAFACSIMILE-")
        return status == 200 and parser.anchors == expected and not placeholders and not failures, {
            "reader_status": status, "anchors": len(parser.anchors),
            "exact_sequence": parser.anchors == expected,
            "placeholders": placeholders, "link_failures": failures}

    def a7():
        if not destination.is_dir():
            return False, {"error": "衍生夾不存在"}
        result = subprocess.run(["du", "-sk", str(destination)], capture_output=True,
                                text=True, timeout=30, check=True)
        allocated_kib = int(result.stdout.split()[0])
        total_bytes = sum(path.stat().st_size for path in destination.rglob("*") if path.is_file())
        count = len(list(destination.glob("*.jpg")))
        over = allocated_kib > 60 * 1024
        return True, {"du_output": result.stdout.strip(), "allocated_KiB": allocated_kib,
                      "total_bytes": total_bytes, "average_page_KB": total_bytes / 1024 / count if count else 0,
                      "soft_limit_MB": 60, "over_soft_limit": over,
                      "flag": "🔴 超過軟上限（不判失敗）" if over else "within_soft_limit"}

    for check_id, check in (("A1", a1), ("A2", a2), ("A3", a3), ("A4", a4), ("A5", a5),
                            ("A6", lambda: alignment_check(content.get_page_map(args.slug), source, destination)),
                            ("A7", a7)):
        run(check_id, check)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--precheck", action="store_true")
    parser.add_argument("--expect-pages", type=int)
    parser.add_argument("--restricted-slug", default="Goldman_Devavanipravesika")
    args = parser.parse_args()
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", slug)
           for slug in (args.slug, args.restricted_slug)):
        parser.error("slug 含非法字符")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SITE))
    if args.precheck:
        return precheck(args)
    with tempfile.TemporaryDirectory(prefix="kosa_facsimile_check_") as tmp:
        os.environ.update(KOSA_DB=str(Path(tmp) / "kosa.db"),
                          KOSA_BRIDGE_DB=str(Path(tmp) / "bridge.db"),
                          KOSA_SECRET_KEY="facsimile-check-only", KOSA_ALLOW_DB_INIT="1",
                          KOSA_CREATOR="asphodelus", KOSA_ADMINS="", KOSA_PROJECTS="",
                          KOSA_CONTENT_GATING="")
        try:
            results = check_all(args)
        except Exception as exc:
            results = [{"id": f"A{n}", "pass": False,
                        "detail": {"error": f"初始化失敗：{type(exc).__name__}: {exc}"}}
                       for n in range(1, 8)]
            for result in results:
                print(json.dumps(result, ensure_ascii=False))
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if all(item["pass"] for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
