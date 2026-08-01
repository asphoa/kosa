"""參考書語義檢索：語法書/詞源詞典（bge-m3 後端，見 ~/refbooks/refs_search_service.py）。
API 是對本機檢索服務（127.0.0.1:8801）的薄轉發。

⚠ 2026-08-01 第二輪：本板塊由「登錄即可用」收緊為 **creator/admin 專屬**。

原因＝260709a 版権審計 R4：這裏檢索的 10 部參考書多為 all-rights-reserved 的
現代語法/詞源書（Mayrhofer EWAia、Salomon、Renou…），暴露程度取決於返回給用戶
多少片段。審計原本的處置意見是「片段短、每書設上限、保持登錄牆」，但登錄牆
擋不住自助註冊者，且片段長度上限沒有實現在代碼裏。用戶拍板：整個板塊鎖到
admin/creator，寧可謹慎。

用 `roles.admin_only` 而非 `admin_required`——匿名訪客也吃 404，不跳登錄頁，
與在版權詞典/整書的 404 待遇一致（連存在性都不泄露）。
三個路由**全部**要掛，漏掉任何一個 API 都等於後門：頁面鎖了但 /api/refs-search
還在，照樣能把片段撈出來。
"""
import json
import os
import urllib.parse
import urllib.request

from flask import Blueprint, render_template, request, jsonify
from .roles import admin_only

bp = Blueprint("refs", __name__)

BACKEND = os.environ.get("REFS_BACKEND", "http://127.0.0.1:8801")


@bp.route("/refs")
@admin_only
def page():
    return render_template("refs.html")


@bp.route("/api/refs-search")
@admin_only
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
@admin_only
def books():
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/books", timeout=10) as r:
            return jsonify(json.load(r))
    except Exception:
        return jsonify({"books": []})
