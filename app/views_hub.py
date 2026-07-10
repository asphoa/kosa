"""主題欄目（吠陀 / 佛典 / 文法）。

為擬引入的外部開放語料（VedaWeb、SuttaCentral、CBETA、Vidyut-Prakriya…）預留
導航欄目與『籌備中』卡位。內容數據走 content/hub_catalog.json（三語），與代碼分離。

公開頁（免登錄）——只是路線圖式的資源介紹，無版權內容；便於引用與對外展示。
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
