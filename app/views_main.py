"""主站：首頁路由、進度儀表盤、文獻庫、單本閱讀、詞典庫、文件下載。全部需登錄。"""
import logging
import re
import io
import json
from pathlib import Path
import zipfile
from flask import Blueprint, render_template, redirect, url_for, abort, g, send_file, send_from_directory, Response
from flask import request, jsonify
from . import config, content, markdown_render, sanskrit, roles, db, cost_data
from .auth import login_required

bp = Blueprint("main", __name__)
log = logging.getLogger(__name__)

_LANG_SUFFIX = {"zh": "", "hans": ".hans", "en": ".en", "th": ".th"}
# 非中文（繁體）語言的檔名後綴，用來把譯本從「基準文檔」清單裡濾掉。
# 直接由 _LANG_SUFFIX 導出，新增語言時不必再記得回來補一條 endswith。
_TRANSLATED_MD = tuple(f"{s}.md" for s in _LANG_SUFFIX.values() if s)


def _project():
    """按當前語言載入 project.<lang>.json，缺則回退 project.json（中文）。"""
    lang = g.get("lang", "zh")
    cand = config.CONTENT_DIR / f"project.{lang}.json"
    path = cand if cand.exists() else config.PROJECT_JSON
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            nl = text.find("\n", end + 1)
            return text[nl + 1:] if nl != -1 else ""
    return text


ABOUT_DOCS = ["01", "02", "03", "04", "05", "06", "07", "08", "09"]


@bp.route("/static/reader/")
def reader_lib_index():
    # 裸目錄 → index.html（生產上 Caddy 也有同款 redir；這裡兜底，本地開發亦可用）
    return redirect("/static/reader/index.html")


@bp.route("/credits")
def credits():
    # 署名、引用格式、上游致謝、許可——便於他人引用與查證，這正是需要對匿名
    # 訪客開放的頁面（外部引用者/查證者本來就不會先登入）。260804 全站登入牆
    # 上線時曾漏掉這條，導致連 /credits 都被導向登錄頁；260807 補回
    # access._LOGIN_WALL_ENDPOINTS 的 "main.credits" 白名單項，此頁免登錄。
    return render_template("credits.html")


@bp.route("/health")
def health():
    """服務存活探針，供 Caddy／外部監控輪詢。免登錄（見 access._LOGIN_WALL_ENDPOINTS）。
    順帶對四個 SQLite 庫各跑一次 SELECT 1，把「服務活著但資料庫連不上」也算異常，
    不只是回一個空的 200。"""
    from . import discussions, model_catalog, ai_cache

    checks = {}
    for name, get_conn in (
        ("kosa", db.get_db),
        ("discussions", discussions.get_conn),
        ("model_catalog", model_catalog.get_conn),
        ("ai_cache", ai_cache.get_conn),
    ):
        try:
            conn = get_conn()
            try:
                conn.execute("SELECT 1")
                checks[name] = "ok"
            finally:
                conn.close()
        except Exception as e:
            # 260807 安全審查 S8：這裡曾把例外訊息原樣塞進回應——這個端點免登入,
            # DB 出錯時可能把檔案路徑等內部細節回給匿名訪客。細節寫日誌,回應只給
            # 狀態碼夠 Caddy/監控判斷用就好。
            log.error("health check failed for %s: %s", name, e)
            checks[name] = "error"

    ok = all(v == "ok" for v in checks.values())
    return jsonify({"status": "ok" if ok else "error", "db": checks}), (200 if ok else 503)


@bp.route("/about")
@login_required
def about():
    return render_template("about.html", docs=ABOUT_DOCS)


@bp.route("/about/<doc>")
@login_required
def about_doc(doc):
    if doc not in ABOUT_DOCS:
        abort(404)
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = config.ABOUT_DIR / f"{doc}{suffix}.md"
    if not path.exists():
        path = config.ABOUT_DIR / f"{doc}.md"   # 回退中文
    if not path.exists():
        abort(404)
    text = _strip_frontmatter(path.read_text(encoding="utf-8"))
    html, toc = markdown_render.render(text)
    return render_template("about_doc.html", doc=doc, body=html, toc=toc)


# ---- 膠囊庫（為泰國學生的梵語教學法教材，中/泰/英三語）----

_CAPSULE_CATALOG = None
_CAPSULE_GROUP_ORDER = ["lessons", "research", "method"]


def _capsule_catalog():
    global _CAPSULE_CATALOG
    if _CAPSULE_CATALOG is None:
        with open(config.CONTENT_DIR / "capsule_catalog.json", encoding="utf-8") as f:
            _CAPSULE_CATALOG = json.load(f)
    return _CAPSULE_CATALOG


@bp.route("/capsule")
@login_required
def capsule():
    cat = _capsule_catalog()
    lang = g.get("lang", "zh")
    by_group = {}
    for d in cat["docs"]:
        title = d["title"].get(lang) or d["title"].get("zh") or d["slug"]
        by_group.setdefault(d["group"], []).append({"slug": d["slug"], "title": title})
    groups = [(gk, cat["groups"][gk].get(lang) or cat["groups"][gk]["zh"], by_group[gk])
              for gk in _CAPSULE_GROUP_ORDER if gk in by_group]
    return render_template("capsule.html", groups=groups)


@bp.route("/capsule/<doc>")
@login_required
def capsule_doc(doc):
    cat = _capsule_catalog()
    entry = next((d for d in cat["docs"] if d["slug"] == doc), None)
    if entry is None:
        abort(404)
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = config.CAPSULE_DIR / f"{doc}{suffix}.md"
    if not path.exists():
        path = config.CAPSULE_DIR / f"{doc}.md"   # 回退中文（方法文檔無 en/th）
    if not path.exists():
        abort(404)
    text = _strip_frontmatter(path.read_text(encoding="utf-8"))
    html, toc = markdown_render.render(text)
    title = entry["title"].get(lang) or entry["title"].get("zh") or doc
    return render_template("capsule_doc.html", body=html, toc=toc, title=title)


@bp.route("/achievements")
@login_required
def achievements():
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = config.CONTENT_DIR / f"achievements{suffix}.md"
    if not path.exists():
        path = config.CONTENT_DIR / "achievements.md"
    if not path.exists():
        abort(404)
    text = _strip_frontmatter(path.read_text(encoding="utf-8"))
    html, toc = markdown_render.render(text)
    return render_template("achievements.html", body=html, toc=toc)


@bp.route("/cost")
@roles.admin_only
def cost():
    """AI 使用成本報告（每任務一份）。content/cost/<slug>.md（+ .hans.md/.en.md/.th.md），按界面語言挑、新在前。"""
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    cdir = config.CONTENT_DIR / "cost"
    docs = []
    if cdir.exists():
        bases = sorted([p for p in cdir.glob("*.md")
                        if not p.name.endswith(_TRANSLATED_MD)],
                       reverse=True)
        for base in bases:
            path = cdir / f"{base.stem}{suffix}.md"
            if not path.exists():
                path = base                       # 回退中文
            body = _strip_frontmatter(path.read_text(encoding="utf-8"))
            html, _ = markdown_render.render(body)
            # 摺疊區的標題：抽渲染後第一個 h1/h2 的純文字，抽不到就用檔名 slug
            m = re.search(r"<h[12][^>]*>(.*?)</h[12]>", html, re.S)
            title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else base.stem
            docs.append({"slug": base.stem, "html": html, "title": title})
    return render_template(
        "cost.html", docs=docs,
        vendor_rows=cost_data.vendor_summary(),
        ledger_months=cost_data.ledger_months(),
        grand_total=cost_data.grand_total_usd(),
        unsettled_total=cost_data.unsettled_total_usd(),
        monthly_series=cost_data.monthly_series(),
        committed_metered=cost_data.committed_vs_metered(),
        run_rate=cost_data.run_rate(),
        dup_flags=cost_data.duplicate_flags(),
        payer_options=cost_data.PAYER_OPTIONS,
        is_admin=roles.is_admin(g.get("user")),
        is_creator=roles.is_creator(g.get("user")),
    )


@bp.route("/cost/ledger/<invoice_id>/status", methods=["POST"])
@roles.creator_required
def cost_ledger_status(invoice_id):
    """台賬表格那兩顆下拉選單的寫入端點。260821：改結算狀態/付款人只留給 creator——
    這頁面本身是 admin_only（任何 admin 都能看，包含資助人本人的 admin 帳號），
    但誰欠誰錢、算不算結算是站長一個人的記帳判斷，不該任何 admin 都能改。
    非 creator（含其他 admin）一律 404，跟 toggle_admin 同一套裝飾器同一條理由。
    找不到這個發票號一律 404，payer 不在白名單內一律 400——不接受任意字串，
    這欄位是要長期記帳用的。"""
    invoice_ids = {inv["id"] for v in cost_data.VENDORS.values() for inv in v["invoices"]}
    if invoice_id not in invoice_ids:
        abort(404)
    data = request.get_json(silent=True) or {}
    settled = bool(data.get("settled"))
    payer = data.get("payer")
    try:
        cost_data.set_ledger_status(invoice_id, settled, payer)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "invoice_id": invoice_id, "settled": settled, "payer": payer})


@bp.route("/cost/spend/<vendor>")
@roles.admin_only
def cost_vendor(vendor):
    """單一供應商的逐筆發票明細。金額/日期任何登錄用戶可見；下載 PDF 另走 admin_required。"""
    v = cost_data.VENDORS.get(vendor)
    if v is None:
        abort(404)
    lang = g.get("lang", "zh")
    invoices = sorted(v["invoices"], key=lambda inv: inv["date"])
    return render_template(
        "cost_vendor.html", vendor_key=vendor, vendor=v, invoices=invoices,
        total_native=round(sum(inv["amount"] for inv in invoices), 2),
        total_usd=cost_data.vendor_total_usd(vendor),
        is_admin=roles.is_admin(g.get("user")),
    )


@bp.route("/cost/spend/<vendor>/<invoice_id>/download")
@roles.admin_only
def cost_invoice_download(vendor, invoice_id):
    """原始發票 PDF——含個人帳單地址，僅 admin/creator 可下載。"""
    v = cost_data.VENDORS.get(vendor)
    if v is None:
        abort(404)
    inv = next((i for i in v["invoices"] if i["id"] == invoice_id), None)
    if inv is None:
        abort(404)
    path = config.CONTENT_DIR / "invoices" / vendor / inv["file"]
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=inv["file"],
                      mimetype="application/pdf")


@bp.route("/roadmap")
@login_required
def roadmap():
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = config.CONTENT_DIR / f"roadmap{suffix}.md"
    if not path.exists():
        path = config.CONTENT_DIR / "roadmap.md"
    if not path.exists():
        abort(404)
    text = _strip_frontmatter(path.read_text(encoding="utf-8"))
    html, toc = markdown_render.render(text)
    return render_template("roadmap.html", body=html, toc=toc)


@bp.route("/hindi")
def hindi():
    # 面向印度訪客的印地語橋接構想引介，用於引起興趣，非完整教材。
    # ⚠ 260804 全站登入牆生效後這裡改為**需登入**（原「公開頁（免登錄）」設計已變更）：
    # 不在 access._LOGIN_WALL_ENDPOINTS 白名單內，未登錄訪客一律先被導向登錄頁。
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = config.CONTENT_DIR / f"hindi{suffix}.md"
    if not path.exists():
        path = config.CONTENT_DIR / "hindi.md"
    if not path.exists():
        abort(404)
    text = _strip_frontmatter(path.read_text(encoding="utf-8"))
    html, toc = markdown_render.render(text)
    return render_template("hindi.html", body=html, toc=toc)


@bp.route("/preferences")
@login_required
def preferences():
    return render_template("preferences.html")


@bp.route("/modules")
@login_required
def modules():
    """260811 Phase 2 T2.4：通用「模組」管理頁——列表/建立/編輯/刪除，資料全走
    app/views_modules.py 的 JSON API，這裡只出殼（同 preferences 的既定作法：
    路由只 render_template，狀態與互動邏輯留給頁面自己的 JS）。"""
    return render_template("modules.html")


@bp.route("/")
def index():
    if g.get("user") is None:
        return redirect(url_for("auth.login"))
    return redirect(url_for("main.dashboard"))


@bp.route("/dashboard")
@login_required
def dashboard():
    project = _project()
    groups = content.books_by_category()
    labels = content.category_labels()
    readable = sum(len(v) for v in groups.values())
    return render_template("dashboard.html", project=project, groups=groups,
                           labels=labels, readable=readable)


def _learn_total_lessons() -> int:
    try:
        with open(config.BASE_DIR / "static" / "learn" / "course.json", encoding="utf-8") as f:
            return len(json.load(f))
    except (OSError, json.JSONDecodeError):
        return 0


def _blob_data(conn, table, uid):
    """讀某用戶的 blob 並解出 JSON;沒存過或壞掉一律回 None,呼叫端自行判斷「尚無資料」。"""
    row = db.get_blob(conn, table, uid)
    if not row:
        return None
    try:
        return json.loads(row["data"])
    except (TypeError, ValueError):
        return None


@bp.route("/me")
@login_required
def my_content():
    """我的內容:彙總三個各自獨立的個人數據 blob(上課進度/生詞本/詞形操練),
    純唯讀展示,不新建任何寫入邏輯——資料本身早就在存,只是先前沒有一個地方能一次看到。"""
    conn = db.get_db()
    learn = _blob_data(conn, "learn_data", g.user["id"]) or {}
    srs = _blob_data(conn, "srs_data", g.user["id"]) or {}
    drill = _blob_data(conn, "drill_data", g.user["id"]) or {}
    conn.close()

    done = learn.get("done") if isinstance(learn.get("done"), list) else []
    total_lessons = _learn_total_lessons()
    bank = srs.get("bank") if isinstance(srs.get("bank"), list) else []
    drill_cards = drill.get("cards") if isinstance(drill.get("cards"), dict) else {}

    return render_template(
        "my_content.html",
        lessons_done=len(done), lessons_total=total_lessons, week=learn.get("week"),
        vocab_saved=len(bank), drill_practiced=len(drill_cards),
    )


@bp.route("/me/sources")
@login_required
def my_sources():
    """「我的內容」下拉選單第二項——獨立成頁,純前端 JS 驅動(my_sources.js),
    伺服器只給頁殼,見該檔頂部註解。260813b 從 my_content.html 拆出來:三塊
    互不相干的資料塞一頁使用者反映看不清楚。"""
    return render_template("my_sources.html")


@bp.route("/me/discussions")
@login_required
def my_discussions():
    """「我的內容」下拉選單第三項——獨立成頁,純前端 JS 驅動(my_discussions.js)。
    260813b 從 my_content.html 拆出來,理由同上。"""
    return render_template("my_discussions.html")


@bp.route("/library")
@login_required
def library():
    groups = content.books_by_category()
    labels = content.category_labels()
    html_books = content.list_html_books()
    total = sum(len(v) for v in groups.values()) + len(html_books)
    return render_template("library.html", groups=groups, labels=labels,
                           html_books=html_books, total=total)


@bp.route("/library/<slug>")
@login_required
def reader(slug):
    meta = content.get_book_meta(slug)
    study = meta.get("study_edition") if meta else None
    if study and content.html_book_dir(study) is not None:
        return redirect(url_for("main.study_book", slug=study))
    result = content.get_book_html(slug)
    if result is None:
        abort(404)
    meta, html, toc = result
    return render_template("reader.html", meta=meta, body=html, toc=toc)


def _facsimile_page(slug, n):
    page_map = content.get_page_map(slug)
    if not isinstance(page_map, dict) or not isinstance(page_map.get("pages"), list):
        abort(404)
    if n < 1 or n > len(page_map["pages"]):
        abort(404)
    page = page_map["pages"][n - 1]
    if (not isinstance(page, dict) or type(page.get("scan_index")) is not int
            or page["scan_index"] != n or not isinstance(page.get("image_file"), str)
            or not page["image_file"]):
        abort(404)
    return page_map, page


@bp.route("/library/<slug>/page/<int:n>")
@login_required
def facsimile(slug, n):
    page_map, page = _facsimile_page(slug, n)
    return render_template(
        "facsimile.html", slug=slug, meta=content.get_book_meta(slug),
        page=page, n=n, total=len(page_map["pages"]), anchor=f"scan-{n:04d}")


@bp.route("/library/<slug>/page/<int:n>/image")
@login_required
def facsimile_image(slug, n):
    _, page = _facsimile_page(slug, n)
    book_dir = (config.FACSIMILE_ROOT / slug).resolve()
    try:
        if Path(page["image_file"]).suffix != ".jpg":
            abort(404)
        image_path = (book_dir / page["image_file"]).resolve()
        image_path.relative_to(book_dir)
    except (ValueError, TypeError, OSError, RuntimeError):
        abort(404)
    if image_path.suffix != ".jpg" or not image_path.is_file():
        abort(404)
    response = send_file(image_path, mimetype="image/jpeg", max_age=3600)
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@bp.route("/library/<slug>/download")
@login_required
def book_download(slug):
    md_path = content.get_book_md_path(slug)
    if md_path is None:
        abort(404)
    return send_file(
        md_path,
        as_attachment=True,
        download_name=md_path.name,
        mimetype="text/markdown; charset=utf-8",
    )


# ---- HTML 學習版（自包含 HTML 書，登錄門控直出；版權書絕不公開）----

@bp.route("/library/study/<slug>/")
@login_required
def study_book(slug):
    entry = content.html_book_entry(slug)
    # Nested editions need their actual URL so relative fonts/PDF links resolve.
    if "/" in entry:
        if content.html_book_dir(slug) is None:
            abort(404)
        return redirect(url_for("main.study_book_file", slug=slug, fname=entry))
    return study_book_file(slug, entry)


@bp.route("/library/study/<slug>/<path:fname>")
@login_required
def study_book_file(slug, fname):
    d = content.html_book_dir(slug)
    if d is None:
        abort(404)
    resp = send_from_directory(d, fname)
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


# ---- 詞典庫 ----

@bp.route("/dictionaries")
@login_required
def dictionaries():
    dicts = content.list_dicts(g.lang)
    groups = {}
    for d in dicts:
        groups.setdefault(d["group"], []).append(d)
    return render_template(
        "dictionaries.html",
        groups=groups,
        # 分組標題模板走 t('dgrp_' + group_key)，不需要再傳一份標籤進去
        total=len(dicts),
        font_families=content.list_font_families(),
        preview_manifest=content.preview_manifest(),
    )


_SAFE_SLUG = re.compile(r"^[A-Za-z0-9_-]+$")


# ---- 字體下載 ----

@bp.route("/fonts/<family>/download")
@login_required
def font_download(family):
    if not _SAFE_SLUG.match(family):
        abort(404)
    meta = content.get_font_family(family)
    if meta is None:
        abort(404)
    root = content.font_root()
    files = [root / f for f in meta["files"] if (root / f).exists()]
    if not files:
        abort(404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for f in files:
            zf.write(f, f.name)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name=f"{family}.zip", mimetype="application/zip")


@bp.route("/fonts/all/download")
@login_required
def font_download_all():
    root = content.font_root()
    families = content.list_font_families()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for fam in families:
            for fname in fam["files"]:
                fp = root / fname
                if fp.exists():
                    zf.write(fp, fname)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name="kosa_fonts.zip", mimetype="application/zip")



@bp.route("/dictionaries/<slug>/download")
@login_required
def dict_download(slug):
    if not _SAFE_SLUG.match(slug):
        abort(404)
    if slug not in content.list_dict_slugs():
        abort(404)
    dict_dir = config.DICT_ROOT / slug
    files = [dict_dir / f"{slug}{ext}" for ext in (".mdx", ".mdd") if (dict_dir / f"{slug}{ext}").exists()]
    if not files:
        abort(404)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for f in files:
            zf.write(f, f.name)
        # 把 dict.css 一並打入（每本共用同一份，GoldenDict 需要在同目錄）
        css = config.DICT_SOURCE_ROOT / slug / "_mdd_resources" / "dict.css"
        if css.exists():
            zf.write(css, "dict.css")
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name=f"{slug}.zip", mimetype="application/zip")


@bp.route("/dictionaries/<slug>/source")
@login_required
def dict_source(slug):
    if not _SAFE_SLUG.match(slug):
        abort(404)
    if slug not in content.list_dict_slugs():
        abort(404)
    src = content.dict_source_root() / slug / "source.txt"
    if not src.exists():
        abort(404)
    return send_file(src, as_attachment=True,
                     download_name=f"{slug}_source.txt",
                     mimetype="text/plain; charset=utf-8")


@bp.route("/dictionaries/<slug>/preview")
@login_required
def dict_preview(slug):
    """nara 詞條的實時渲染（內聯 dict.css）。供詞典頁 iframe 嵌入。"""
    if not _SAFE_SLUG.match(slug):
        abort(404)
    if slug not in content.list_dict_slugs() or not content.has_preview(slug):
        abort(404)
    fragment = content.preview_fragment(slug)
    css = content.preview_css()
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<style>{css}\n"
        "html,body{margin:0;background:transparent}"
        "body{padding:14px 16px;font-size:15px;line-height:1.6}"
        "</style></head><body>"
        f"{fragment}"
        "</body></html>"
    )
    return Response(html, mimetype="text/html")


# ---- 梵語 Reader（務實版形態分析）----

_SAMPLE_PASSAGE = (
    "dharmakṣetre kurukṣetre samavetā yuyutsavaḥ\n"
    "māmakāḥ pāṇḍavāś caiva kim akurvata saṃjaya\n"
    "narāṇāṃ ca narādhipam"
)


@bp.route("/reader")
@login_required
def reader_tool():
    return render_template("reader_analyze.html", sample=_SAMPLE_PASSAGE,
                           gram_labels=sanskrit.labels_for(g.lang))


def _blocked_dicts():
    """對當前用戶不可見的在版權詞典 id 集合（admin 層以上為空）。

    Reader 的釋義來自 dict.sqlite，與 /dictionaries 的下載路由是**兩條獨立通道**；
    只攔下載不攔釋義等於沒攔——dict.sqlite 裏眞裝着 Apte 1957（9 萬條）、
    Edgerton、Stchoupak 等在版權詞典。

    ⚠ 2026-08-07：餵 universe＝dict.sqlite 的全部 dict id。極性反轉後「受限」不再
    等於「清冊裏標了 RESTRICTED」，未登記的詞典同樣該擋；黑名單要擋得住未登記的
    東西，就必須拿到全集逐一判，光靠 RESTRICTED_SETS 那份已登記清單會漏。
    這條黑名單同時餵給 sanskrit._glosses 的兜底分支，那裏正是靠它把庫裏
    默認優先序之外的詞典擋掉的。
    """
    return roles.blocked_slugs("dict", universe=sanskrit.ALL_DB_DICTS)


@bp.route("/api/analyze")
@login_required
def api_analyze():
    word = (request.args.get("word") or "").strip()
    if not word or len(word) > 60:
        return jsonify({"word": word, "analyses": [], "glosses": [], "lemmas": []})
    blocked = _blocked_dicts()
    # 用戶自選詞典（逗號分隔，白名單過濾、保序去重、剔除受限本）
    raw = (request.args.get("dicts") or "").strip()
    sel = None
    if raw:
        seen = set()
        sel = [d for d in raw.split(",")
               if d in sanskrit.SELECTABLE_DICTS and d not in blocked
               and not (d in seen or seen.add(d))] or None
    return jsonify(sanskrit.analyze(word, getattr(g, "lang", "en"), sel, blocked))


@bp.route("/api/dicts")
@login_required
def api_dicts():
    """全部可選詞典（id + 標題 + 分組），供 Reader 詞典選擇器列全庫任選。
    受限的在版權詞典對 student 不出現在選擇器裏（連名字都不給）。"""
    cat = content._dict_catalog()
    dmeta = cat.get("dicts", {})
    # 整包 {zh,en,th} 送前端，由 read.html 按當前介面語言挑——
    # 閱讀器的語言切換不重新請求本接口，服務端先解析會鎖死在請求當下的語言。
    groups = content.dict_group_labels()
    blocked = _blocked_dicts()
    out = []
    for d in sorted(sanskrit.SELECTABLE_DICTS - blocked):
        m = dmeta.get(d, {})
        out.append({
            "id": d,
            "title": m.get("title") or d.replace("_", " "),
            # 默認組跟 content.list_dicts() 對齊。原本這裏寫死中文 "其他"，
            # 於是沒登記在 dict_catalog 的詞典（boehtlingk_roth_grosses_1855_bi/_en）
            # 在英/泰介面的偏好面板裏頂着一個中文組名，且與詞典頁的分組不一致。
            "group": m.get("group", "SA-EN"),
        })
    return jsonify({"dicts": out, "groups": groups})
