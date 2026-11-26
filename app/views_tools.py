"""「工具介紹」欄目——配置梵語學習工具的教程（作者自製，泰語講解）。

介紹如何裝好 GoldenDict、Anki 等學習工具並接入站上數據。
- 落地頁 /tools：每個工具一張卡（視頻＋簡介＋「看圖文教程」入口）。
- 詳情頁 /tools/<slug>：視頻 ＋ 三語圖文教程（正文走 content/tools/<slug>.md，照 capsule_doc 慣例）。

數據走 content/tools_catalog.json（三語，與代碼分離）；教程正文走 content/tools/ 下的 markdown。
此欄目不入 access.py 的分級板塊目錄，故 section_for() 恆返回 None、enforce()（②層板塊
分級）放行——對**所有已登入用戶**常駐可見，不分權限層級。

⚠ 260804 全站登入牆（access.enforce_login_wall）生效後，本藍圖全部路由**需登入**：
不在 _LOGIN_WALL_ENDPOINTS 白名單內，未登錄訪客會被導向登錄頁。原本「公開頁（免登錄，
所有人可見）」的設計已變更；②層放行只代表登入後人人可見，不代表免登錄。
"""
import json
from flask import Blueprint, render_template, abort, g
from . import config, markdown_render

bp = Blueprint("tools", __name__)

TOOLS_DIR = config.CONTENT_DIR / "tools"
_LANG_SUFFIX = {"zh": "", "hans": ".hans", "en": ".en", "th": ".th"}

_CATALOG = None


def _catalog():
    global _CATALOG
    if _CATALOG is None:
        with open(config.CONTENT_DIR / "tools_catalog.json", encoding="utf-8") as f:
            _CATALOG = json.load(f)
    return _CATALOG


def _pick(val, lang):
    """三語字段取當前語言，缺則回退中文。純字串原樣返回。"""
    if isinstance(val, dict):
        return val.get(lang) or val.get("zh") or ""
    return val or ""


@bp.route("/tools")
def index():
    """工具落地頁。需登入（260804 起由全站登入牆統一擋，見模組 docstring）。"""
    cat = _catalog()
    lang = g.get("lang", "zh")
    tools = []
    for tdef in cat.get("tools", []):
        rel = tdef.get("related") or {}
        tools.append({
            "slug": tdef.get("slug", ""),
            "youtube_id": tdef.get("youtube_id", ""),
            "external_url": tdef.get("external_url", ""),
            "cover": tdef.get("cover", ""),
            "title": _pick(tdef.get("title"), lang),
            "blurb": _pick(tdef.get("blurb"), lang),
            "duration": tdef.get("duration", ""),
            "lang_badge": tdef.get("lang_badge", ""),
            "guide": bool(tdef.get("guide")),
            "rel_label": _pick(rel.get("label"), lang),
            "rel_url": rel.get("url", ""),
        })
    return render_template(
        "tools.html",
        title=_pick(cat.get("title"), lang),
        lede=_pick(cat.get("lede"), lang),
        note=_pick(cat.get("note"), lang),
        tools=tools,
    )


@bp.route("/tools/<slug>")
def guide(slug):
    cat = _catalog()
    tdef = next((t for t in cat.get("tools", []) if t.get("slug") == slug), None)
    if tdef is None or not tdef.get("guide"):
        abort(404)
    lang = g.get("lang", "zh")
    suffix = _LANG_SUFFIX.get(lang, "")
    path = TOOLS_DIR / f"{slug}{suffix}.md"
    if not path.exists():
        path = TOOLS_DIR / f"{slug}.md"    # 回退中文
    if not path.exists():
        abort(404)
    html, toc = markdown_render.render(path.read_text(encoding="utf-8"))
    rel = tdef.get("related") or {}
    return render_template(
        "tools_doc.html",
        title=_pick(tdef.get("title"), lang),
        body=html,
        toc=toc,
        youtube_id=tdef.get("youtube_id", ""),
        duration=tdef.get("duration", ""),
        lang_badge=tdef.get("lang_badge", ""),
        pdf=tdef.get("pdf", ""),
        rel_label=_pick(rel.get("label"), lang),
        rel_url=rel.get("url", ""),
    )
