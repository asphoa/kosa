"""參考書語義檢索：語法書/詞源詞典（bge-m3 後端，見 ~/refbooks/refs_search_service.py）。
API 是對本機檢索服務（127.0.0.1:8801）的薄轉發。

門檻（260803 晚起）：三個路由全掛 `roles.restricted_content_only`
------------------------------------------------
即「admin **或** 被後台逐一授予內容權限的帳號」（`roles.has_restricted_access`）。
匿名、student、worker 一律 **404**——不是 403、不跳登錄頁，連存在性都不泄露。
導航列的入口也同步隱藏（`access.RESTRICTED_SECTIONS`），否則就會給 student 掛一條
指向 404 的連結，等於用另一種方式把它的存在講出來。

為什麼是這個門檻，而不是 `login_required` 或 `admin_only`
------------------------------------------------
內容側事實：260709a 版権審計 R4 判定這 10 部參考書多為 all-rights-reserved 的現代
語法/詞源書（Mayrhofer EWAia I/II、Salomon、Renou…，逐本依據見
`inventory.REFS_BOOKS`）。檢索直接返回其正文片段，且**片段長度上限至今沒有實現在
代碼裏**——後端返回多少就吐多少，這是收緊的直接理由，也是將來若要再放寬必須先補的
前置條件。

- `login_required`（260803 白天為 MoU 演示短暫改成這個）：任何自助註冊帳號都能全文
  檢索在版權詞源詞典。用戶當日稍晚看到後明確要求收回。
- `admin_only`：判斷寫死 `is_admin()`，會把後台按下「給完整」的老師也擋在門外——
  而那個旗標的全部意義就是「這個人可以看在版權內容」。掛它等於讓授權機制對 /refs
  失效，正是本次要避免的。
- 故用 `restricted_content_only`：與詞典/整書的版權硬鎖同一個判斷函式，
  「授權老師」在全站的內容視野因此是一致的，不會出現「書看得到、檢索進不去」。

⚠ 這裏是**板塊級**鎖，不是逐項：一次檢索跨十本書、請求裏沒有 slug 可判，
故 worker 專案分權在這裏無從施力（worker 與 student 一樣 404）。
十本中 4 本本身已 PD，是隨板塊一併鎖定，非因其自身版權。
"""
import json
import os
import urllib.parse
import urllib.request

from flask import Blueprint, render_template, request, jsonify

from . import roles

bp = Blueprint("refs", __name__)

BACKEND = os.environ.get("REFS_BACKEND", "http://127.0.0.1:8801")


@bp.route("/refs")
@roles.restricted_content_only
def page():
    return render_template("refs.html")


@bp.route("/api/refs-search")
@roles.restricted_content_only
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
@roles.restricted_content_only
def books():
    try:
        with urllib.request.urlopen(f"{BACKEND}/api/refs/books", timeout=10) as r:
            return jsonify(json.load(r))
    except Exception:
        return jsonify({"books": []})
