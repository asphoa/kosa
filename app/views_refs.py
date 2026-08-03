"""參考書語義檢索：語法書/詞源詞典（bge-m3 後端，見 ~/refbooks/refs_search_service.py）。
API 是對本機檢索服務（127.0.0.1:8801）的薄轉發。

⚠ 260803：由「creator/admin 專屬」重新開放為「登錄即可用」，供 MoU 簽約演示展示。

背景：260709a 版権審計 R4 曾因 10 部參考書多為 all-rights-reserved 的現代語法/
詞源書（Mayrhofer EWAia、Salomon、Renou…）而建議鎖到 admin/creator（見 git
history 舊版本）。260803 用戶明確拍板重新開放給一般登入用戶，接受片段曝光風險，
換取演示可見度。若未來要收緊，片段長度上限仍未實現在代碼裏，需要另外補上。

三個路由用同一個 `login_required`，維持與 `/search`（DCS 原典檢索）相同的門檻。
"""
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
