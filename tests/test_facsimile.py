# -*- coding: utf-8 -*-
"""獨立腳本：臨時數據庫與三頁合成書，不依賴真書、Pillow 或外置硬盤。"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile


SITE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SITE))
sys.dont_write_bytecode = True
PASS, FAIL = [], []

# 1×1 灰階 baseline JPEG：DQT、SOF0、DC/AC Huffman 表、SOS、單個零 DC/EOB。
# 完整合法 JPEG 位元組直接內嵌，路由只 send_file，不解碼。
JPEG = bytes.fromhex(
    "ffd8 ffdb004300 "
    "0101010101010101010101010101010101 0101010101010101010101010101010101 "
    "0101010101010101010101010101010101 0101010101010101010101010101010101 "
    "ffc0000b080001000101011100 "
    "ffc40026 000100000000000000000000000000000000 "
    "100100000000000000000000000000000000 "
    "ffda0008010100003f00 3f ffd9"
)
SLUG = "Buhler_Leitfaden_1883"
NO_MAP_SLUG = "Lanman_Sanskrit_Reader_1884"
RESTRICTED_SLUG = "Goldman_Devavanipravesika"
TEXT = ("<\\!-- file page 0001 -->\n# 合成書\n\n第一頁 ātmā。\n"
        "<!-- file page 0002 -->\n第二頁 देवनागरी。\n"
        "<\\!-- file page 0003 -->\n第三頁 Schluss。\n")


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(f"  {'PASS' if condition else '!! FAIL'}  {name}"
          + (f"   [{detail}]" if detail else ""))


def main():
    with tempfile.TemporaryDirectory(prefix="kosa_facsimile_test_") as temp:
        tmp = pathlib.Path(temp)
        source = tmp / "content"
        facsimiles = tmp / "facsimile"
        os.environ.update(
            KOSA_DB=str(tmp / "kosa.db"), KOSA_BRIDGE_DB=str(tmp / "bridge.db"),
            KOSA_CONTENT_ROOT=str(source), KOSA_FACSIMILE_ROOT=str(facsimiles),
            KOSA_SECRET_KEY="facsimile-test-only", KOSA_ALLOW_DB_INIT="1",
            KOSA_CREATOR="asphodelus", KOSA_ADMINS="", KOSA_PROJECTS="",
            KOSA_CONTENT_GATING="",
        )
        from app import create_app, db, auth, config, content, markdown_render

        content._CATALOG_CACHE = {"books": {
            slug: {"title": "三頁合成書", "author": "Test", "category": "D"}
            for slug in (SLUG, NO_MAP_SLUG, RESTRICTED_SLUG)
        }}
        for slug in (SLUG, NO_MAP_SLUG, RESTRICTED_SLUG):
            book = source / slug
            book.mkdir(parents=True)
            (book / f"{slug}_complete.md").write_text(TEXT, encoding="utf-8")
        page_map = {"slug": SLUG, "pages": [
            {"scan_index": n, "image_file": f"page_{n:04d}.jpg",
             "printed_label_ocr": label, "printed_label_verified": False,
             "width": 1, "height": 1}
            for n, label in enumerate(("I", "II", "1"), 1)
        ]}
        for slug in (SLUG, RESTRICTED_SLUG):
            directory = facsimiles / slug
            directory.mkdir(parents=True)
            for n in range(1, 4):
                (directory / f"page_{n:04d}.jpg").write_bytes(JPEG)
            (directory / "page_map.json").write_text(
                json.dumps(dict(page_map, slug=slug)), encoding="utf-8")
        map_path = facsimiles / SLUG / "page_map.json"

        def write_map(value, path=map_path):
            # 明確遞增納秒 mtime，無需 sleep，也不手動清快取。
            old_mtime = path.stat().st_mtime_ns if path.exists() else 0
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value), encoding="utf-8")
            stamp = max(path.stat().st_mtime_ns, old_mtime + 1_000_000)
            os.utime(path, ns=(stamp, stamp))

        app = create_app()
        app.config["TESTING"] = True
        conn = db.get_db()
        with conn:
            for username in ("asphodelus", "student1"):
                db.create_user(conn, username, auth.hash_password("facsimile-test-password"),
                               email=f"{username}@example.com")
        conn.close()

        def login(username):
            client = app.test_client()
            response = client.get("/login")
            token = re.search(rb'name="_csrf" value="([^"]+)"', response.data).group(1).decode()
            response = client.post("/login", data={"username": username,
                                   "password": "facsimile-test-password", "_csrf": token})
            with client.session_transaction() as session:
                check(f"{username} 登入成功", response.status_code == 302 and bool(session.get("uid")))
            return client

        student = login("student1")
        creator = login("asphodelus")
        url = f"/library/{SLUG}"
        check("app 來自工作樹", pathlib.Path(sys.modules["app"].__file__).resolve().parents[1] == SITE)
        check("三個根目錄隔離", config.DB_PATH == tmp / "kosa.db"
              and config.CONTENT_ROOT == source and config.FACSIMILE_ROOT == facsimiles)
        for client, username in ((student, "student1"), (creator, "asphodelus")):
            for n in range(1, 4):
                with client.get(f"{url}/page/{n}") as response:
                    html = response.get_data(as_text=True)
                    check(f"{username} 頁面 {n} → 200", response.status_code == 200)
                    check(f"{username} 頁面 {n} 單張圖片", html.count("<img ") == 1
                          and f'src="{url}/page/{n}/image"' in html)
                    check(f"{username} 頁面 {n} 回讀本錨點", f'href="{url}#scan-{n:04d}"' in html)
                    check(f"{username} 頁面 {n} OCR 頁碼未驗", f"{page_map['pages'][n-1]['printed_label_ocr']}（OCR 未驗）" in html)
                    check(f"{username} 頁面 {n} 上一頁邊界", ('rel="prev"' in html) == (n > 1)
                          and (n == 1 or f'href="{url}/page/{n-1}"' in html))
                    check(f"{username} 頁面 {n} 下一頁邊界", ('rel="next"' in html) == (n < 3)
                          and (n == 3 or f'href="{url}/page/{n+1}"' in html))
                with client.get(f"{url}/page/{n}/image") as response:
                    check(f"{username} 圖片 {n} → JPEG 200", response.status_code == 200
                          and response.content_type == "image/jpeg" and response.data == JPEG
                          and response.content_length == len(JPEG))
                    check(f"{username} 圖片 {n} 私有快取", response.headers.get("Cache-Control") == "private, max-age=3600")

        for n in (0, 4, -1):
            for suffix in ("", "/image"):
                with student.get(f"{url}/page/{n}{suffix}") as response:
                    check(f"越界 {n}{suffix} → 404", response.status_code == 404)
        anon = app.test_client()
        for suffix in ("", "/image"):
            with anon.get(f"{url}/page/1{suffix}") as response:
                check(f"匿名 {suffix or 'page'} → 登入", response.status_code == 302
                      and "/login" in response.headers.get("Location", ""))
        with student.get(url) as response:
            html = response.get_data(as_text=True)
            anchors = re.findall(r'id="scan-(\d{4})"', html)
            check("讀本恰有三個不重複錨點", response.status_code == 200 and anchors == ["0001", "0002", "0003"], anchors)
            check("讀本沒有佔位字串", "KOSAFACSIMILE-" not in html)
            check("兩種頁界標記均有鏈接", all(f'href="{url}/page/{n}">▸ 對照原書掃描頁 {n}</a>' in html for n in range(1, 4)))

        # 沒有索引的書：同一次測試直接對照未改動的 render(原文)。
        baseline, _ = markdown_render.render(TEXT)
        with app.test_request_context():
            actual = content.get_book_html(NO_MAP_SLUG)[1]
        check("無 page_map 的渲染逐位元組相同", actual.encode("utf-8") == baseline.encode("utf-8"))
        with student.get(f"/library/{NO_MAP_SLUG}") as response:
            check("無 page_map 的讀本正文不變", response.status_code == 200
                  and baseline in response.get_data(as_text=True)
                  and 'class="facsimile-link"' not in response.get_data(as_text=True))
        for suffix in ("", "/image"):
            with student.get(f"/library/{NO_MAP_SLUG}/page/1{suffix}") as response:
                check(f"無 page_map {suffix or 'page'} → 404", response.status_code == 404)

        new_map_path = facsimiles / NO_MAP_SLUG / "page_map.json"
        write_map(dict(page_map, slug=NO_MAP_SLUG), new_map_path)
        with student.get(f"/library/{NO_MAP_SLUG}") as response:
            check("新增索引刷新原無圖讀本快取", response.get_data(as_text=True).count('id="scan-') == 3)
        new_map_path.unlink()
        with app.test_request_context():
            check("移除索引恢復原始渲染", content.get_book_html(NO_MAP_SLUG)[1] == baseline)
        loaded = content.get_page_map(SLUG)
        page_map["pages"][0]["printed_label_ocr"] = "IV"
        write_map(page_map)
        check("索引 mtime 改變重新讀取", content.get_page_map(SLUG)["pages"][0]["printed_label_ocr"] == "IV"
              and loaded["pages"][0]["printed_label_ocr"] == "I")
        for invalid in ("../x", "/tmp/x", "x/y", "x\n", ""):
            check(f"非法 slug {invalid!r} 不拼路徑", content.get_page_map(invalid) is None)

        # 真實存在的外部文件，防止 404 只是因為目標缺失。
        outside = facsimiles / "x"
        outside.write_bytes(JPEG)
        symlink = facsimiles / SLUG / "escape.jpg"
        symlink.symlink_to(outside)
        for image_file in ("../x", str(outside), "escape.jpg", "missing.jpg"):
            page_map["pages"][0]["image_file"] = image_file
            write_map(page_map)
            with student.get(f"{url}/page/1/image") as response:
                check(f"圖片 {image_file!r} → 404", response.status_code == 404)
        page_map["pages"][0]["image_file"] = "page_0001.jpg"
        write_map(page_map)

        for client, username in ((student, "student1"), (creator, "asphodelus")):
            codes = []
            for suffix in ("", "/page/1", "/page/1/image"):
                with client.get(f"/library/{RESTRICTED_SLUG}{suffix}") as response:
                    codes.append(response.status_code)
            check(f"{username} 受限書與 reader 守衛一致", codes == [codes[0]] * 3
                  and (codes[0] != 200 if username == "student1" else codes[0] == 200), codes)

        valid_page = dict(page_map["pages"][0])
        invalid_pages = [
            (f"缺 {field}", {key: value for key, value in valid_page.items() if key != field})
            for field in ("image_file", "scan_index")
        ] + [
            (f"{field}={value!r}", dict(valid_page, **{field: value}))
            for field, value in (("image_file", None), ("image_file", 1),
                                 ("image_file", []), ("image_file", ""),
                                 ("scan_index", None), ("scan_index", "1"),
                                 ("scan_index", 1.0), ("scan_index", True))
        ] + [("頁項目不是物件", None)]
        for name, invalid_page in invalid_pages:
            page_map["pages"][0] = invalid_page
            write_map(page_map)
            for suffix in ("", "/image"):
                with student.get(f"{url}/page/1{suffix}") as response:
                    check(f"索引 {name} {suffix or 'page'} → 404", response.status_code == 404)
        page_map["pages"][0] = dict(valid_page, image_file="page_map.json")
        write_map(page_map)
        with student.get(f"{url}/page/1/image") as response:
            check("書夾內真實 page_map.json 不能當 JPEG 發送", response.status_code == 404)
        page_map["pages"][0] = dict(valid_page, printed_label_ocr="<script>alert(1)</script>")
        write_map(page_map)
        with student.get(f"{url}/page/1") as response:
            html = response.get_data(as_text=True)
            check("OCR 印刷頁碼 HTML 已轉義", response.status_code == 200
                  and "<script>alert(1)" not in html
                  and "&lt;script&gt;alert(1)&lt;/script&gt;" in html)
        page_map["pages"][0] = valid_page
        write_map(page_map)

        # 純函式及 CLI 共用同一套渲染；預檢書沒有索引、子行程也沒有帳號。
        precheck_md = source / NO_MAP_SLUG / f"{NO_MAP_SLUG}_complete.md"
        precheck_out = tmp / "precheck.json"
        precheck_env = dict(os.environ, KOSA_DB=str(tmp / "precheck-no-db" / "kosa.db"),
                            KOSA_BRIDGE_DB=str(tmp / "precheck-no-db" / "bridge.db"),
                            KOSA_ALLOW_DB_INIT="0")

        def run_precheck(text):
            precheck_md.write_text(text, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SITE / "scripts/check_facsimile.py"),
                 "--precheck", "--slug", NO_MAP_SLUG, "--out", str(precheck_out)],
                cwd=SITE, env=precheck_env, capture_output=True, text=True, timeout=60)
            return result, json.loads(precheck_out.read_text(encoding="utf-8"))

        html, residuals = content.render_with_facsimile_links(TEXT, NO_MAP_SLUG)
        check("純函式不依賴 page_map", content.get_page_map(NO_MAP_SLUG) is None
              and html.count('id="scan-') == 3 and residuals == [])
        result, report = run_precheck(TEXT)
        check("三頁預檢退出碼 0", result.returncode == 0, result.stderr)
        check("三頁預檢 markers==anchors==3", report["markers"] == report["anchors"] == 3)
        check("三頁預檢通過且無殘留", report["pass"] is True
              and report["residual_count"] == 0 and report["residual_sample"] == [])
        check("預檢記錄 mode、slug 與原檔 sha256", report["mode"] == "precheck"
              and report["slug"] == NO_MAP_SLUG
              and report["complete_md_sha256"] == hashlib.sha256(precheck_md.read_bytes()).hexdigest())

        unclosed_fence = "# 未閉合圍欄\n\n```\n" + TEXT
        html, residuals = content.render_with_facsimile_links(unclosed_fence, NO_MAP_SLUG)
        check("未閉合 Markdown 圍欄回傳非空殘留", len(residuals) == 3
              and "<pre><code>" in html and "KOSAFACSIMILE-0001" in residuals)
        result, report = run_precheck(unclosed_fence)
        check("未閉合圍欄預檢非零退出且不通過", result.returncode != 0 and report["pass"] is False)
        check("未閉合圍欄預檢報告殘留", report["markers"] == 3 and report["anchors"] == 0
              and report["residual_count"] == 3 and report["residual_sample"] == residuals)
        result, report = run_precheck("```\n" + TEXT + TEXT)
        check("預檢殘留樣本最多五個", result.returncode != 0
              and report["residual_count"] == 6 and len(report["residual_sample"]) == 5)
        result, report = run_precheck(TEXT + TEXT)
        check("錨點重複即使計數相等仍不通過", result.returncode != 0 and report["pass"] is False
              and report["markers"] == report["anchors"] == 6 and report["residual_count"] == 0)
        result, report = run_precheck("# 沒有頁界\n\n正文。\n")
        check("零頁界預檢不通過", result.returncode != 0 and report["pass"] is False
              and report["markers"] == report["anchors"] == 0)
        check("預檢不建立數據庫", not (tmp / "precheck-no-db").exists())
        precheck_md.write_text(TEXT, encoding="utf-8")

        # 渲染後若標記落在不支援的上下文，必須顯式失敗。
        md = source / SLUG / f"{SLUG}_complete.md"
        old_mtime = md.stat().st_mtime_ns
        md.write_text("```text\n<!-- file page 0001 -->\n```\n", encoding="utf-8")
        os.utime(md, ns=(old_mtime + 1_000_000, old_mtime + 1_000_000))
        try:
            with app.test_request_context():
                content.get_book_html(SLUG)
        except ValueError as exc:
            check("殘留佔位字串拋錯", "Unreplaced facsimile placeholder" in str(exc))
            check("殘留錯誤包含 slug 與數量", SLUG in str(exc) and "1 residual(s)" in str(exc))
        else:
            check("殘留佔位字串拋錯", False)

    print("\n" + "=" * 66)
    print(f"通過 {len(PASS)}　失敗 {len(FAIL)}")
    if FAIL:
        print("失敗項：" + "、".join(FAIL))
    print("（臨時數據庫及三頁合成書已清理，未使用真書。）")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
