"""主題欄目（吠陀 / 佛典 / 文法）。

為擬引入的外部開放語料（VedaWeb、SuttaCentral、CBETA、Vidyut-Prakriya…）預留
導航欄目與『籌備中』卡位。內容數據走 content/hub_catalog.json（三語），與代碼分離。

本欄目內容只是路線圖式的資源介紹，無版權內容。
⚠ 260804 全站登入牆（access.enforce_login_wall）生效後，本藍圖**全部路由都需登入**
——vedic / buddhist / grammar / grammar_kale / grammar_kale_chapter / pali_index /
pali_reader 一個不例外，未登錄訪客會被導向登錄頁。原本「公開頁（免登錄）、便於引用與
對外展示」的設計已變更；這些路由沒有掛 @login_required，是因為登入牆在 before_request
統一擋，不是因為它們免登錄。
（access.py 的②層板塊分級仍照舊：這幾個路由歸 vedic/buddhist/grammar 板塊，
決定的是「登入之後看不看得到」，與登入牆是兩回事。）
資源眞正接入後，把對應卡片 status 改為 partial/live 並在 blurb 補上入口鏈接即可。
"""
import json
import re
from flask import Blueprint, render_template, abort, g
from . import config

bp = Blueprint("hub", __name__)

SECTION_ORDER = ["vedic", "buddhist", "grammar"]
BUDDHIST_DIR = config.CONTENT_DIR / "buddhist"
_UID_RE = re.compile(r"^[a-z0-9.]+$")

_CATALOG = None


def _catalog():
    global _CATALOG
    if _CATALOG is None:
        with open(config.CONTENT_DIR / "hub_catalog.json", encoding="utf-8") as f:
            _CATALOG = json.load(f)
    return _CATALOG


def _pick(val, lang):
    """三語字段取當前語言，缺則回退中文。純字串原樣返回。"""
    if isinstance(val, dict):
        return val.get(lang) or val.get("zh") or ""
    return val or ""


def _render(section_key):
    cat = _catalog()
    sections = cat.get("sections", {})
    sec = sections.get(section_key)
    if sec is None:
        abort(404)
    lang = g.get("lang", "zh")
    resources = [
        {
            "name": r.get("name", ""),
            "provider": r.get("provider", ""),
            "blurb": _pick(r.get("blurb"), lang),
            "brings": _pick(r.get("brings"), lang),
            "license": r.get("license", ""),
            "url": r.get("url", ""),
            "internal": r.get("internal_url", ""),
            "status": r.get("status", "planned"),
        }
        for r in sec.get("resources", [])
    ]
    tabs = [
        (k, _pick(sections[k].get("title"), lang))
        for k in SECTION_ORDER if k in sections
    ]
    return render_template(
        "hub.html",
        section_key=section_key,
        title=_pick(sec.get("title"), lang),
        lede=_pick(sec.get("lede"), lang),
        resources=resources,
        tabs=tabs,
    )


@bp.route("/vedic")
def vedic():
    return _render("vedic")


@bp.route("/buddhist")
def buddhist():
    return _render("buddhist")


@bp.route("/grammar")
def grammar():
    return _render("grammar")


# ---- Kale《高等梵語語法》泰譯參考頁（184 條，公有領域原文＋原創泰語詮釋）----

KALE_DIR = config.CONTENT_DIR / "kale"
_KALE_CHAPTERS = None


def _kale_chapters():
    """懶載入並緩存全部語法點，按章分組；沒有章節目錄時回傳空列表而非報錯。"""
    global _KALE_CHAPTERS
    if _KALE_CHAPTERS is None:
        chapters = []
        for man_path in sorted(KALE_DIR.glob("*/manifest.json")):
            with open(man_path, encoding="utf-8") as f:
                man = json.load(f)
            base = man_path.parent
            points = []
            for sec in man.get("sections", []):
                with open(base / sec["file"], encoding="utf-8") as f:
                    points.extend(json.load(f))
            chapters.append({
                "key": base.name,
                "title_th": man.get("title_th", base.name),
                "title_en": man.get("title_en", base.name),
                "source": man.get("source", ""),
                "points": points,
            })
        _KALE_CHAPTERS = chapters
    return _KALE_CHAPTERS


@bp.route("/grammar/kale")
def grammar_kale():
    """章節索引頁——不在此頁塞全部 184 點（試過，單頁 95,000+ px 高，體驗很差，
    連自動化截圖工具在深捲動位置都會失敗），每章各自成頁。"""
    chapters = _kale_chapters()
    total = sum(len(c["points"]) for c in chapters)
    return render_template("kale_grammar_index.html", chapters=chapters, total=total)


@bp.route("/grammar/kale/<chapter_key>")
def grammar_kale_chapter(chapter_key):
    chapters = _kale_chapters()
    chapter = next((c for c in chapters if c["key"] == chapter_key), None)
    if chapter is None:
        abort(404)
    idx = chapters.index(chapter)
    prev_ch = chapters[idx - 1] if idx > 0 else None
    next_ch = chapters[idx + 1] if idx < len(chapters) - 1 else None
    return render_template("kale_grammar_chapter.html", chapter=chapter,
                           chapters=chapters, prev_ch=prev_ch, next_ch=next_ch)


# ---- 巴利讀本（SuttaCentral CC0 三語段落對齊，佛典欄目首個實接）----

def _pali_catalog():
    with open(BUDDHIST_DIR / "catalog.json", encoding="utf-8") as f:
        return json.load(f)


@bp.route("/buddhist/pali")
def pali_index():
    lang = g.get("lang", "zh")
    texts = [
        {
            "uid": t["uid"],
            "acronym": t["acronym"],
            "title_pli": t["title"].get("pli", ""),
            "title_tr": t["title"].get(lang) or t["title"].get("en") or "",
            "collection": _pick(t["collection"], lang),
            "blurb": _pick(t["blurb"], lang),
            "n": t["n_segments"],
        }
        for t in _pali_catalog().get("texts", [])
    ]
    return render_template("pali_index.html", texts=texts)


@bp.route("/buddhist/pali/<uid>")
def pali_reader(uid):
    if not _UID_RE.match(uid):
        abort(404)
    path = BUDDHIST_DIR / f"{uid}.json"
    if not path.exists():
        abort(404)
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    lang = g.get("lang", "zh")
    doc["title_tr"] = doc["title"].get(lang) or doc["title"].get("en") or ""
    doc["collection_l"] = _pick(doc["collection"], lang)
    doc["blurb_l"] = _pick(doc["blurb"], lang)
    return render_template("pali_reader.html", doc=doc)
