"""學生學習前台 pāṭha · /learn/

服務由 `眞假/paatha/build.py --into static/learn` 烤出的靜態學生站
（四角教學法課頁、結晶課命名儀式、學生版 reader 三色濾鏡、帶走頁）。

增量、不破壞既有路由；與 corpus 學者前台同機同棧、共用部署。
源碼與設計：眞假/paatha/、40_網站與平台/260625-學生學習網站-設計提案.md。
"""
from pathlib import Path

from flask import Blueprint, redirect, send_from_directory, abort

bp = Blueprint("learn", __name__)

LEARN_DIR = Path(__file__).resolve().parent.parent / "static" / "learn"


@bp.route("/learn")
def learn_root():
    return redirect("/learn/")


@bp.route("/learn/")
def learn_index():
    if not (LEARN_DIR / "index.html").exists():
        abort(404)
    return send_from_directory(LEARN_DIR, "index.html")


@bp.route("/learn/<path:subpath>")
def learn_file(subpath):
    if not LEARN_DIR.exists():
        abort(404)
    if (LEARN_DIR / subpath).is_dir():
        subpath = subpath.rstrip("/") + "/index.html"
    try:
        return send_from_directory(LEARN_DIR, subpath)
    except Exception:
        abort(404)
