"""參考書語義檢索：語法書/詞源詞典（bge-m3 後端，見 ~/refbooks/refs_search_service.py）。
API 是對本機檢索服務（127.0.0.1:8801）的薄轉發。

門檻（260807 晚起）：書級判斷，不再是板塊級整鎖
------------------------------------------------
260709a 版権審計 R4 原本判定「10 部參考書整塊都是在版權內容」，故用
`roles.restricted_content_only` 板塊級鎖死。260807 重新核對
`inventory.REFS_BOOKS` 發現這個前提不準確：10 本裏只有 6 本真的
all-rights-reserved（Mayrhofer EWAia I/II、Salomon、Renou、Wackernagel
AiG II,2、Kale 校訂本《雲使》），另外 4 本（Lanman 1884、Wackernagel
AiG I/II,1/III）本身已公有領域，此前只是隨板塊一併連坐鎖住。

用戶決定（見 80_reports/260807c、260807d）：**開放這 4 本 PD 書的檢索給
所有登入用戶，另 6 本繼續只對 `roles.has_restricted_access()` 的帳號開放**。
三條路由改掛 `login_required`（與 /search 同級），書級過濾邏輯下移到
`_visible_books()`／`api()`／`books()` 內部，逐次請求判斷，不再靠
`access.RESTRICTED_SECTIONS` 的板塊級 before_request 兜底（該集合 260807
起已移除 'refs'）。

**片段長度上限仍未實現在代碼裏**——這是那 6 本繼續留鎖的直接理由：後端
一次返回的片段可達 chunk 上限（~6000 字元／~1700 token），對已在版權的
書而言，開放等同直接發布正文段落。片段截斷是將來若要把這 6 本也開放的
前置工作，屬獨立待辦，不是這次改動的一部分。

`book=` 查詢參數若指向受限書而請求者無權限：不報錯、不 404，靜默當作
「該書對你不存在」處理（结果為空），呼應原本「不洩露存在性」的精神，
但不再用整塊 404——一般用戶合法看得到 /refs 頁面本身與 4 本 PD 書的結果，
只是那 6 本從他們的檢索範圍與書單裏消失。
"""
import json
import os
import urllib.parse
import urllib.error
import urllib.request

from flask import Blueprint, g, render_template, request, jsonify

from . import inventory, roles
from .auth import login_required

bp = Blueprint("refs", __name__)

BACKEND = os.environ.get("REFS_BACKEND", "http://127.0.0.1:8801")

_CLEAR_REFS_BOOKS = frozenset(
    slug for slug, meta in inventory.REFS_BOOKS.items() if meta["status"] == inventory.CLEAR
)


def _visible_books(user) -> frozenset:
    """本次請求者能查哪些 refs 書：授權帳號＝全部 10 本，一般用戶＝僅 4 本 PD 書。"""
    if roles.has_restricted_access(user):
        return frozenset(inventory.REFS_BOOKS)
    return _CLEAR_REFS_BOOKS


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

    visible = _visible_books(g.get("user"))
    requested_book = (request.args.get("book") or "")[:80]
    if requested_book:
        # 指名查一本書：不在可見範圍內就當查無此書（見頂部說明），不轉發給後端。
        if requested_book not in visible:
            return jsonify({"query": q, "results": []})
        backend_limit = limit
    else:
        # 跨書查詢：受限用戶要多拿一些再過濾，免得篩掉受限書後剩不到 limit 條。
        backend_limit = limit if visible == frozenset(inventory.REFS_BOOKS) else min(limit * 3, 50)

    params = urllib.parse.urlencode({
        "q": q[:500],
        "limit": backend_limit,
        "book": requested_book,
    })
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/search?{params}", timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            if e.code == 503:
                try:
                    detail = json.load(e).get("detail", {})
                except (ValueError, AttributeError):
                    detail = {}
                if isinstance(detail, dict) and detail.get("error") == "refs_embedding_unavailable":
                    reason = detail.get("reason")
                    if reason not in {"encoder_busy", "encoder_timeout", "encoder_unavailable"}:
                        reason = "encoder_unavailable"
                    return jsonify({"error": "refs embedding unavailable", "reason": reason}), 503
            return jsonify({"error": "refs backend unavailable"}), 502
        finally:
            e.close()
    except Exception as e:
        return jsonify({"error": f"refs backend unavailable: {e.__class__.__name__}"}), 502

    if visible != frozenset(inventory.REFS_BOOKS):
        data["results"] = [row for row in data.get("results", []) if row.get("book") in visible][:limit]
    return jsonify(data)


@bp.route("/api/refs-books")
@login_required
def books():
    visible = _visible_books(g.get("user"))
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/books", timeout=10) as r:
            data = json.load(r)
    except Exception:
        return jsonify({"books": []})
    if visible != frozenset(inventory.REFS_BOOKS):
        data["books"] = [b for b in data.get("books", []) if b.get("book") in visible]
    return jsonify(data)
