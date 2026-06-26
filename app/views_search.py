"""語義檢索:英文/概念/IAST 詞 → 梵語原典(三路融合後端,見 ~/dcs_search/search_service.py)。
頁面與 API 均需登錄;API 是對本機檢索服務(127.0.0.1:8800)的薄轉發。"""
import json
import os
import urllib.parse
import urllib.request

from flask import Blueprint, render_template, request, jsonify
from .auth import login_required

bp = Blueprint("search", __name__)

BACKEND = os.environ.get("SEARCH_BACKEND", "http://127.0.0.1:8800")


@bp.route("/search")
@login_required
def page():
    return render_template("search.html")


@bp.route("/api/semantic-search")
@login_required
def api():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"error": "query too short"}), 400
    params = urllib.parse.urlencode({
        "q": q[:500],
        "limit": min(int(request.args.get("limit", 20)), 50),
        "filter": "none" if request.args.get("filter") == "none" else "default",
    })
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/search?{params}", timeout=120) as r:
            return jsonify(json.load(r))
    except Exception as e:
        return jsonify({"error": f"search backend unavailable: {e.__class__.__name__}"}), 502
