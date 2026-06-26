"""參考書語義檢索:語法書/詞源詞典(bge-m3 後端,見 ~/refbooks/refs_search_service.py)。
頁面與 API 均需登錄(版權書,只對註冊用戶開放);API 是對本機檢索服務(127.0.0.1:8801)的薄轉發。"""
import json
import os
import urllib.parse
import urllib.request

from flask import Blueprint, render_template, request, jsonify
from .auth import login_required

bp = Blueprint("refs", __name__)

BACKEND = os.environ.get("REFS_BACKEND", "http://127.0.0.1:8801")


@bp.route("/refs")
@login_required
def page():
    return render_template("refs.html")


@bp.route("/api/refs-search")
@login_required
def api():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"error": "query too short"}), 400
    try:
        limit = min(max(int(request.args.get("limit", 20)), 1), 50)
    except ValueError:
        limit = 20
    params = urllib.parse.urlencode({
        "q": q[:500],
        "limit": limit,
        "book": (request.args.get("book") or "")[:80],
    })
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/search?{params}", timeout=60) as r:
            return jsonify(json.load(r))
    except Exception as e:
        return jsonify({"error": f"refs backend unavailable: {e.__class__.__name__}"}), 502


@bp.route("/api/refs-books")
@login_required
def books():
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/books", timeout=10) as r:
            return jsonify(json.load(r))
    except Exception:
        return jsonify({"books": []})
