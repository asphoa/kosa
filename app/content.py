"""文獻庫內容層：掃描 OCR 成品目錄、合並元數據、渲染單本書（帶緩存）。

⚠ 存取控制：本層的三個列表函式（list_books / list_html_books / list_dicts）
與 list_dict_slugs / html_book_dir 都會對非 admin 層用戶**濾掉在版權內容**
（roles.RESTRICTED_*），因為「不讓 student 知道它存在」＝連目錄裏都不能出現。
真正的攔截在 access.enforce_restricted_item()（404）；這裏是列表側的同一決策，
兩處共用 roles.has_restricted_access()，不是另一套規則。
"""
import json
import re
import functools
from pathlib import Path
from . import config, i18n, markdown_render, roles

_CATALOG_CACHE = None
_DICT_CATALOG_CACHE = None
_STATUS_ORDER = {"終稿 S": 0, "已歸檔": 1, "雙源OCR+Opus終判": 2, "校對中": 3, "OCR 完成": 4}

_DICT_GROUP_ORDER = ["SA-EN", "SA-DE", "SA-FR", "EN-SA", "heritage", "SA-multi", "kosha", "thai", "index"]


def _catalog():
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        with open(config.CONTENT_DIR / "catalog.json", encoding="utf-8") as f:
            _CATALOG_CACHE = json.load(f)
    return _CATALOG_CACHE


def _dict_catalog():
    global _DICT_CATALOG_CACHE
    if _DICT_CATALOG_CACHE is None:
        with open(config.CONTENT_DIR / "dict_catalog.json", encoding="utf-8") as f:
            _DICT_CATALOG_CACHE = json.load(f)
    return _DICT_CATALOG_CACHE


def dict_group_labels(lang: str | None = None):
    """詞典分組標籤。不給 lang 回 {group_key: {zh, en, th}}；給了就回該語言的字串。

    ⚠ 譯文的權威來源是 app/i18n.py 的 `dgrp_*` 鍵——templates/dictionaries.html
    早就走這條路。dict_catalog.json 的 `groups` 只負責「有哪些組、什麼順序」，
    其值不再當顯示文字用；不在 catalog 裏另存一份譯文，是為了避免同樣九個標籤
    存兩處、日後漂移成詞典頁與閱讀器偏好面板文字不一致。

    缺 `dgrp_*` 鍵時退回 catalog 裏的原字串（三語同值），與 i18n 的
    「缺譯回退、永不報錯」一致。
    """
    out = {}
    for gk, raw in _dict_catalog().get("groups", {}).items():
        s = i18n.STRINGS.get("dgrp_" + gk)
        label = ({l: s.get(l) or s.get("zh") for l in i18n.LANGS}
                 if isinstance(s, dict) else {l: raw for l in i18n.LANGS})
        out[gk] = (label.get(lang) or label["zh"]) if lang else label
    return out


def category_labels():
    return _catalog().get("category_labels", {})


def _pretty(slug: str) -> str:
    return slug.replace("_", " ").replace("-", " ")


def _hidden(slug: str, kind: str) -> bool:
    """該 slug 對當前請求者是否應當隱藏（在版權且無權限）。

    2026-08-01 第四輪：改用逐項的 roles.can_view_item()，好讓 worker 在列表裏
    看得見自己專案那幾本——否則會出現「直接輸網址進得去、目錄裏卻找不到」的
    半吊子狀態。admin/匿名/student 的結果與改前完全相同。
    """
    return not roles.can_view_item(slug, kind)


def _main_md(book_dir: Path):
    cands = sorted(book_dir.glob("*_complete.md"))
    return cands[0] if cands else None


# 合法 slug 字符集。與 views_main 的 _SAFE_SLUG 同一規則（詞典/字體路由早就在用），
# 這裏補給整書那兩個函式——2026-08-04 安全體檢發現它們是全站唯一「拿請求參數
# 直接拼路徑、且不驗字符集」的地方。實測 CONTENT_ROOT 下 45 個書目錄名全部命中
# 本規則，所以這是純收緊、不影響任何既有內容。
#
# 為什麼放在 content 層而不是路由層：這兩個函式將來若被新路由或腳本調用，
# 驗證要一起被繼承；驗在路由上則是「每加一條路由都要記得補一次」的形狀。
_SAFE_SLUG = re.compile(r"^[A-Za-z0-9_-]+$")


def _read_provenance(book_dir: Path) -> dict:
    p = book_dir / "provenance.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
    return {}


def list_books():
    """返回所有可讀書的元數據列表（不渲染正文）。

    ⚠ 2026-08-07：補上 `d.name not in cat` 這一條，與 list_dicts() 對齊。
    在此之前本函式是全站唯一「掃目錄有什麼就上架什麼」的地方——CONTENT_ROOT
    指向 OCR 產線的即時輸出目錄（本機 ~/Claude/ocr/06_completed），只要一個目錄裏
    出現 *_complete.md 就會被列出並可讀，不經任何編目、也不經版權分類。詞典那邊
    早就是「先登記 dict_catalog.json 才上架」，整書這邊漏了同一道門。
    """
    cat = _catalog()["books"]
    out = []
    root = config.CONTENT_ROOT
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        if d.name not in cat:
            continue   # 只上架已編目整書（產線半成品/試跑目錄不外泄）
        if _hidden(d.name, "book"):     # 在版權整書：對 student/匿名不列出
            continue
        md = _main_md(d)
        if md is None:
            continue
        meta = cat.get(d.name, {})
        prov = _read_provenance(d)
        out.append({
            "slug": d.name,
            "title": meta.get("title") or _pretty(d.name),
            "subtitle": meta.get("subtitle"),
            "author": meta.get("author") or "—",
            "year": meta.get("year") or prov.get("year"),
            "category": meta.get("category", "D"),
            "status": meta.get("status") or "OCR 完成",
            "pages": prov.get("total_pages"),
            "book_type": prov.get("book_type"),
            "engines": _engines(prov),
        })
    out.sort(key=lambda b: (b["category"], _STATUS_ORDER.get(b["status"], 9), b["title"]))
    return out


def _engines(prov: dict):
    eng = []
    for step in prov.get("pipeline", []):
        e = step.get("engine")
        if e and e not in eng:
            eng.append(e)
    return eng


def books_by_category():
    """{category: [books...]}，供書架分區展示。"""
    groups = {}
    for b in list_books():
        groups.setdefault(b["category"], []).append(b)
    return groups


def get_book_meta(slug: str):
    for b in list_books():
        if b["slug"] == slug:
            return b
    return None


def _page_map_path(slug: str):
    if not _SAFE_SLUG.fullmatch(slug or ""):
        return None
    return config.FACSIMILE_ROOT / slug / "page_map.json"


def _page_map_mtime(slug: str) -> int:
    path = _page_map_path(slug)
    if path is None:
        return 0
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


@functools.lru_cache(maxsize=32)
def _page_map_cached(path: Path, mtime: int):
    return json.loads(path.read_text(encoding="utf-8"))


def get_page_map(slug: str):
    """讀取衍生頁圖索引；缺檔返回 None，檔案 mtime 改變即重新讀取。"""
    path = _page_map_path(slug)
    if path is None:
        return None
    try:
        return _page_map_cached(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None


_FILE_PAGE_RE = re.compile(r"<\\?!-- file page (\d+) -->")
_FACSIMILE_PLACEHOLDER_RE = re.compile(r"<p>KOSAFACSIMILE-(\d+)</p>")
_FACSIMILE_RESIDUAL_RE = re.compile(r"KOSAFACSIMILE-\d*")


def _facsimile_markdown(text: str) -> str:
    return _FILE_PAGE_RE.sub(
        lambda m: f"\n\nKOSAFACSIMILE-{int(m.group(1)):04d}\n\n", text)


def render_with_facsimile_links(text: str, slug: str) -> tuple[str, list[str]]:
    """純渲染：不讀索引、不拋殘留錯誤，供生成預檢與讀本共用。"""
    html, _ = markdown_render.render(_facsimile_markdown(text))

    def page_link(match):
        n = int(match.group(1))
        return (f'<a class="facsimile-link" id="scan-{n:04d}" '
                f'href="/library/{slug}/page/{n}">▸ 對照原書掃描頁 {n}</a>')

    html = _FACSIMILE_PLACEHOLDER_RE.sub(page_link, html)
    return html, _FACSIMILE_RESIDUAL_RE.findall(html)


@functools.lru_cache(maxsize=8)
def _render_cached(slug: str, mtime: float, page_map_mtime: int):
    book_dir = config.CONTENT_ROOT / slug
    md = _main_md(book_dir)
    text = md.read_text(encoding="utf-8")
    if get_page_map(slug) is None:
        return markdown_render.render(text, scholarly_markup=(slug == "Goto_2013"))
    html, residuals = render_with_facsimile_links(text, slug)
    if residuals:
        raise ValueError(f"Unreplaced facsimile placeholder in {slug}: {len(residuals)} residual(s)")
    # TOC 仍從與第一輪相同的佔位後文本取得，不改變標題 id／文字。
    _, toc = markdown_render.render(_facsimile_markdown(text))
    return html, toc


def _trim_toc(toc):
    """自適應目錄：默認只取 h1；h1 太少（<8）才逐級下沉到 h2、h3。
    應對 OCR 文本標題層級不一（教材幾百個小標題 vs 大書寥寥幾個）。"""
    for maxlvl in (1, 2, 3):
        sub = [t for t in toc if t["level"] <= maxlvl]
        if len(sub) >= 8 or maxlvl == 3:
            return sub
    return toc


def get_book_html(slug: str):
    """返回 (meta, html, toc) 或 None。按文件 mtime 緩存，內容變了自動重渲。"""
    if not _SAFE_SLUG.match(slug or ""):
        return None
    book_dir = config.CONTENT_ROOT / slug
    if not book_dir.is_dir():
        return None
    md = _main_md(book_dir)
    if md is None:
        return None
    meta = get_book_meta(slug)
    html, toc = _render_cached(slug, md.stat().st_mtime, _page_map_mtime(slug))
    return meta, html, _trim_toc(toc)


def get_book_md_path(slug: str):
    """返回主 Markdown 文件路徑，供下載用。"""
    if not _SAFE_SLUG.match(slug or ""):
        return None
    book_dir = config.CONTENT_ROOT / slug
    if not book_dir.is_dir():
        return None
    return _main_md(book_dir)


# ---- HTML 學習版書目（自包含 HTML 整目錄上架，如 StJames 泰語互動學習版）----

HTML_BOOK_ROOT = config.CONTENT_DIR / "html_books"


def list_html_books():
    """返回已編目且入口文件存在的 HTML 學習版書目（catalog.json 的 html_books 鍵）。"""
    cat = _catalog().get("html_books", {})
    out = []
    for slug, meta in cat.items():
        if meta.get("listed") is False:
            continue
        if _hidden(slug, "html_book"):   # St James 7 本：對 student/匿名不列出
            continue
        d = HTML_BOOK_ROOT / slug
        entry = meta.get("entry", "index.html")
        if not (d / entry).is_file():
            continue
        out.append({
            "slug": slug,
            "title": meta.get("title") or _pretty(slug),
            "subtitle": meta.get("subtitle"),
            "author": meta.get("author") or "—",
            "year": meta.get("year"),
            "status": meta.get("status") or "學習版",
            "entry": entry,
        })
    return out


def html_book_dir(slug: str):
    """已編目 HTML 書的目錄；未編目、目錄不存在、或無權訪問的在版權書返回 None
    （只認編目，防目錄外泄；受限書由調用方 abort(404)）。"""
    if _hidden(slug, "html_book"):
        return None
    if slug not in _catalog().get("html_books", {}):
        return None
    d = HTML_BOOK_ROOT / slug
    return d if d.is_dir() else None


def html_book_entry(slug: str) -> str:
    return _catalog().get("html_books", {}).get(slug, {}).get("entry", "index.html")


# ---- 詞典目錄 ----

def list_dicts(lang: str | None = None):
    """掃描 DICT_ROOT，返回所有有 .mdx 文件的詞典元數據列表。

    `lang`：詞典簡介 note 用哪個語言。dict_catalog.json 裏 note 現在存
    {zh, en, th} 三語物件（少數舊條目仍是純字串，一併相容）；不給 lang
    時預設 zh。缺譯一律回退中文，永不報錯——與 i18n.t() 的慣例一致。
    """
    cat = _dict_catalog().get("dicts", {})
    root = config.DICT_ROOT
    if not root.exists():
        return []
    dicts = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        if d.name not in cat:
            continue   # 只上架已編目詞典（試點/舊版/雜項目錄不外泄）
        if _hidden(d.name, "dict"):   # 在版權詞典：對 student/匿名不列出
            continue
        mdx = d / f"{d.name}.mdx"
        if not mdx.exists():
            continue
        mdd = d / f"{d.name}.mdd"
        meta = cat.get(d.name, {})
        mdx_size = mdx.stat().st_size
        mdd_size = mdd.stat().st_size if mdd.exists() else 0
        src = config.DICT_SOURCE_ROOT / d.name / "source.txt"
        raw_note = meta.get("note")
        if isinstance(raw_note, dict):
            note = raw_note.get(lang or "zh") or raw_note.get("zh")
        else:
            note = raw_note   # 相容尚未三語化的舊資料（純字串或 None）
        dicts.append({
            "slug":        d.name,
            "title":       meta.get("title") or d.name.replace("_", " "),
            "author":      meta.get("author") or "—",
            "year":        meta.get("year"),
            "group":       meta.get("group", "SA-EN"),
            "note":        note,
            "has_mdd":     mdd.exists(),
            "total_size":  mdx_size + mdd_size,
            "source_size": src.stat().st_size if src.exists() else 0,
        })
    dicts.sort(key=lambda x: (
        _DICT_GROUP_ORDER.index(x["group"]) if x["group"] in _DICT_GROUP_ORDER else 99,
        x["title"],
    ))
    return dicts


def list_dict_slugs():
    """返回所有有效詞典 slug 的集合（用於下載路由校驗）。只認已編目詞典。"""
    root = config.DICT_ROOT
    if not root.exists():
        return set()
    cat = _dict_catalog().get("dicts", {})
    return {d.name for d in root.iterdir()
            if d.is_dir() and d.name in cat and (d / f"{d.name}.mdx").exists()
            and not _hidden(d.name, "dict")}


# ---- 字體 ----

_FONT_FAMILIES = {
    "gentium_plus": {
        "name": "Gentium Plus",
        "desc": "IAST 變音符、拉丁、希臘字母；字典主力顯示字體",
        "files": ["GentiumPlus-Regular.ttf", "GentiumPlus-Bold.ttf",
                  "GentiumPlus-Italic.ttf", "GentiumPlus-BoldItalic.ttf"],
    },
    "charis_sil": {
        "name": "Charis SIL",
        "desc": "IAST 備選字體，風格更接近傳統書面排版",
        "files": ["CharisSIL-R.ttf", "CharisSIL-B.ttf",
                  "CharisSIL-I.ttf", "CharisSIL-BI.ttf"],
    },
    "noto_serif": {
        "name": "Noto Serif",
        "desc": "通用備選無縫字體（西文基礎）",
        "files": ["NotoSerif-Regular.ttf", "NotoSerif-Bold.ttf",
                  "NotoSerif-Italic.ttf", "NotoSerif-BoldItalic.ttf"],
    },
}


def list_font_families():
    root = config.FONT_ROOT
    families = []
    for key, meta in _FONT_FAMILIES.items():
        total = sum(
            (root / f).stat().st_size for f in meta["files"] if (root / f).exists()
        )
        families.append({
            "key":   key,
            "name":  meta["name"],
            "desc":  meta["desc"],
            "files": meta["files"],
            "total_size": total,
        })
    return families


def get_font_family(key):
    return _FONT_FAMILIES.get(key)


def font_root():
    return config.FONT_ROOT


def css_path():
    """dict.css 路徑——全部 47 本一致，取 FONT_ROOT 下的那份。"""
    return config.FONT_ROOT / "dict.css"


def dict_source_root():
    return config.DICT_SOURCE_ROOT


# ---- 詞典 nara 預覽（由 scripts/build_previews.py 預生成）----

_PREVIEW_DIR = config.BASE_DIR / "static" / "preview"
_PREVIEW_MANIFEST_CACHE = None
_PREVIEW_CSS_CACHE = None


def preview_manifest():
    """讀 static/preview/_manifest.json：{slug: {word, is_nara, found}}。"""
    global _PREVIEW_MANIFEST_CACHE
    if _PREVIEW_MANIFEST_CACHE is None:
        f = _PREVIEW_DIR / "_manifest.json"
        _PREVIEW_MANIFEST_CACHE = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return _PREVIEW_MANIFEST_CACHE


def has_preview(slug: str) -> bool:
    return (_PREVIEW_DIR / f"{slug}.html").exists()


def preview_fragment(slug: str) -> str:
    """該詞典 nara 條目的 HTML 片段（不含 css）。"""
    f = _PREVIEW_DIR / f"{slug}.html"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def preview_css() -> str:
    """共用 dict.css 全文（內聯進預覽 iframe 用）。"""
    global _PREVIEW_CSS_CACHE
    if _PREVIEW_CSS_CACHE is None:
        css = css_path()
        _PREVIEW_CSS_CACHE = css.read_text(encoding="utf-8") if css.exists() else ""
    return _PREVIEW_CSS_CACHE


# ============================================================
#  泰-梵借詞表
# ============================================================
import csv as _csv

_LOANWORDS_CACHE = None


def load_loanwords():
    """讀借詞表 CSV → list of dict（緩存）。"""
    global _LOANWORDS_CACHE
    if _LOANWORDS_CACHE is None:
        path = config.LOANWORDS_CSV
        if not path.exists():
            _LOANWORDS_CACHE = []
        else:
            with open(path, encoding="utf-8") as f:
                _LOANWORDS_CACHE = list(_csv.DictReader(f))
    return _LOANWORDS_CACHE


def loanword_review_queue():
    """待人工校對子集（confidence 為 uncertain / approx）。"""
    return [r for r in load_loanwords()
            if r.get("confidence") in ("uncertain", "approx")]


def loanword_stats():
    rows = load_loanwords()
    from collections import Counter
    cc = Counter(r.get("confidence", "") for r in rows)
    return {
        "total": len(rows),
        "high": cc.get("high", 0),
        "reviewed": cc.get("reviewed", 0),
        "uncertain": cc.get("uncertain", 0),
        "approx": cc.get("approx", 0),
        "queue": cc.get("uncertain", 0) + cc.get("approx", 0),
    }
