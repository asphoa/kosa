"""Spoken Sanskrit 教學視頻學習頁——YouTube嵌入播放 + 逐句梵/泰/英同步字幕面板。

資料源：content/spoken/catalog.json（課列表）+ content/spoken/<uid>.json（單課字幕時間軸）。
梵語行沿用 /reader 既有的可點查詞機制（呼叫 /api/analyze），不另起爐灶。
"""
import json
import re
from flask import Blueprint, render_template, abort
from . import config
from .auth import login_required

bp = Blueprint("spoken", __name__)

SPOKEN_DIR = config.CONTENT_DIR / "spoken"
_UID_RE = re.compile(r"^[a-z0-9]+$")


@bp.after_request
def _noindex(resp):
    # 字幕譯文是原創成果，不讓搜索引擎索引/緩存（登入牆已擋匿名爬蟲，這是雙保險）
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


_CATALOG = None


def _catalog():
    global _CATALOG
    if _CATALOG is None:
        with open(SPOKEN_DIR / "catalog.json", encoding="utf-8") as f:
            _CATALOG = json.load(f)
    return _CATALOG


@bp.route("/spoken")
@login_required
def index():
    lessons = sorted(_catalog()["lessons"], key=lambda x: x["lesson"])
    return render_template("spoken_index.html", lessons=lessons)


@bp.route("/spoken/<uid>")
@login_required
def lesson(uid):
    if not _UID_RE.match(uid):
        abort(404)
    path = SPOKEN_DIR / f"{uid}.json"
    if not path.exists():
        abort(404)
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    all_lessons = sorted(_catalog()["lessons"], key=lambda x: x["lesson"])
    idx = next((i for i, x in enumerate(all_lessons) if x["uid"] == uid), None)
    prev_uid = all_lessons[idx - 1]["uid"] if idx is not None and idx > 0 else None
    next_uid = all_lessons[idx + 1]["uid"] if idx is not None and idx + 1 < len(all_lessons) else None
    return render_template("spoken_lesson.html", doc=doc, cues=doc["cues"],
                           prev_uid=prev_uid, next_uid=next_uid)
