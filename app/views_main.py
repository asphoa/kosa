"""主站：首頁路由、進度儀表盤、文獻庫、單本閱讀、詞典庫、文件下載。全部需登錄。"""
import re
import io
import json
import zipfile
from flask import Blueprint, render_template, redirect, url_for, abort, g, send_file, send_from_directory, Response
from flask import request, jsonify
from . import config, content, markdown_render, sanskrit, roles
from .auth import login_required

bp = Blueprint("main", __name__)

_LANG_SUFFIX = {"zh": "", "en": ".en", "th": ".th"}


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
    # 公開頁（免登錄）：署名、引用格式、上游致謝、許可——便於他人引用與查證。
    return render_template("credits.html")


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
@login_required
def cost():
    """AI 使用成本報告（每任務一份）。content/cost/<slug>.md（+ .en.md/.th.md），按界面語言挑、新在前。"""
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    cdir = config.CONTENT_DIR / "cost"
    docs = []
    if cdir.exists():
        bases = sorted([p for p in cdir.glob("*.md")
                        if not p.name.endswith(".en.md") and not p.name.endswith(".th.md")],
                       reverse=True)
        for base in bases:
            path = cdir / f"{base.stem}{suffix}.md"
            if not path.exists():
                path = base                       # 回退中文
            body = _strip_frontmatter(path.read_text(encoding="utf-8"))
            html, _ = markdown_render.render(body)
            docs.append({"slug": base.stem, "html": html})
    return render_template("cost.html", docs=docs)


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


@bp.route("/preferences")
@login_required
def preferences():
    return render_template("preferences.html")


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
    result = content.get_book_html(slug)
    if result is None:
        abort(404)
    meta, html, toc = result
    return render_template("reader.html", meta=meta, body=html, toc=toc)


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
    return study_book_file(slug, content.html_book_entry(slug))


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
    dicts = content.list_dicts()
    groups = {}
    for d in dicts:
        groups.setdefault(d["group"], []).append(d)
    return render_template(
        "dictionaries.html",
        groups=groups,
        group_labels=content.dict_group_labels(),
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
                     download_name="sanskrit_corpus_fonts.zip", mimetype="application/zip")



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
    """
    return frozenset() if roles.has_restricted_access() else roles.RESTRICTED_DICTS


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
    groups = cat.get("groups", {})
    blocked = _blocked_dicts()
    out = []
    for d in sorted(sanskrit.SELECTABLE_DICTS - blocked):
        m = dmeta.get(d, {})
        out.append({
            "id": d,
            "title": m.get("title") or d.replace("_", " "),
            "group": m.get("group", "其他"),
        })
    return jsonify({"dicts": out, "groups": groups})
