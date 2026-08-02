"""門控守衛。兩層，分工見 config.py 的說明，這裏是實現。

**① 版權硬鎖（item 級，恒生效、無開關）** — enforce_restricted_item()
    roles.RESTRICTED_{DICTS,BOOKS,HTML_BOOKS,RESOURCES} 裏列名的在版權內容，
    creator/admin 之外一律 **404**（不是 403、不是跳登錄頁——讓 student
    與匿名訪客連它存在都不知道）。不受 CONTENT_GATING 影響。
    唯一的例外是 worker 專案分權：被標進他所屬專案的那幾項可見，其餘照舊 404
    （見 roles.can_view_item；本輪交付時無任何項目標了專案，故此例外為空）。

    這一層攔三種形狀的東西，都在 enforce_restricted_item() 裏：
      a) 有 slug 的路由（詞典／整書）——按 (endpoint, slug) 判，見 _ITEM_GUARD；
      b) 預生成的詞典預覽片段——按 /static/preview/<slug>.html 路徑判；
      c) 受限的**靜態數據檔**（借詞 JSON）——按路徑判，見 _RESTRICTED_STATIC_*。
    b/c 都不經任何 view，掛裝飾器沒地方掛，只能攔在 before_request。

**② 板塊粗分級（section 級，可選）** — enforce() / can_see()
    把 14 個導航板塊分成 public 與 members，由 /admin/visibility 設置，
    受 CORPUS_CONTENT_GATING 開關管，默認關。與版權無關，供將來按班級收緊。

兩層共用同一個權限判斷 `roles.has_restricted_access()`，不存在第二套身份系統。
"""
from flask import g, request, abort
from . import db, config, roles

# 板塊目錄：(key, i18n_label)。順序＝管理頁與導航顯示順序。
SECTIONS = [
    ("library",      "nav_library"),
    ("readinglib",   "nav_readinglib"),
    ("dictionaries", "nav_dictionaries"),
    ("reader",       "nav_reader"),
    ("search",       "nav_search"),
    ("vidyut",       "nav_vidyut"),
    ("vedic",        "nav_vedic"),
    ("buddhist",     "nav_buddhist"),
    ("grammar",      "nav_grammar"),
    ("spoken",       "nav_spoken"),
    ("refs",         "nav_refs"),
    ("srs",          "nav_srs"),
    ("drill",        "nav_drill"),
    ("loanwords",    "nav_loanwords"),
    ("capsule",      "nav_capsule"),
]
SECTION_KEYS = [k for k, _ in SECTIONS]
DEFAULT_VISIBILITY = "members"

# endpoint（精確名）→ 板塊
_ENDPOINT_SECTION = {
    "main.library": "library", "main.reader": "library", "main.book_download": "library",
    "main.study_book": "library", "main.study_book_file": "library",
    "main.reader_lib_index": "readinglib",
    "main.dictionaries": "dictionaries", "main.dict_download": "dictionaries",
    "main.dict_source": "dictionaries", "main.dict_preview": "dictionaries",
    "main.font_download": "dictionaries", "main.font_download_all": "dictionaries",
    "main.reader_tool": "reader", "main.api_analyze": "reader", "main.api_dicts": "reader",
    "main.capsule": "capsule", "main.capsule_doc": "capsule",
    "hub.vedic": "vedic", "hub.buddhist": "buddhist", "hub.grammar": "grammar",
    "hub.grammar_kale": "grammar", "hub.grammar_kale_chapter": "grammar",
    "hub.pali_index": "buddhist", "hub.pali_reader": "buddhist",   # 巴利讀本歸佛典板塊
    # srs 藍圖只 gate 生詞本數據；whoami（登錄態探測，導航到處要用）不 gate：
    "srs.srs_get": "srs", "srs.srs_post": "srs",
}
# 整個藍圖歸一個板塊（按 endpoint 前綴）
_BP_SECTION = {"search": "search", "refs": "refs", "loanwords": "loanwords",
               "spoken": "spoken", "drill": "drill", "vidyut": "vidyut"}
# 靜態內容路徑 → 板塊（srs/drill/閱讀庫頁面是 /static 靜態文件，endpoint 為 'static'）。
# 只門控**入口頁**與**內容目錄**（data/audio）；不門控 /static/reader/ 下的共享 JS/CSS，
# 否則生詞本/drill 等自包含頁引用的共享資源會被連帶 403、頁面破掉。
# (kind, pattern, section)：exact=整條路徑相等；prefix=前綴匹配。
_PATH_SECTION = [
    ("exact",  "/static/reader/srs.html",   "srs"),
    ("exact",  "/static/reader/drill.html", "drill"),
    ("exact",  "/static/reader/",           "readinglib"),
    ("exact",  "/static/reader/index.html", "readinglib"),
    ("exact",  "/static/reader/read.html",  "readinglib"),
    ("prefix", "/static/reader/data/",      "readinglib"),
    ("prefix", "/static/reader/audio/",     "readinglib"),
]


def section_for(endpoint, path):
    """把一次請求歸到某板塊；非受控內容（站務頁、學堂、靜態資源）返回 None。"""
    if endpoint:
        sec = _ENDPOINT_SECTION.get(endpoint)
        if sec:
            return sec
        bp = endpoint.split(".", 1)[0]
        if bp in _BP_SECTION:
            return _BP_SECTION[bp]
    if path:
        for kind, pat, sec in _PATH_SECTION:
            if (kind == "exact" and path == pat) or (kind == "prefix" and path.startswith(pat)):
                return sec
    return None


def is_full(user) -> bool:
    """完整權限＝admin 層以上。**worker 不算**——專案分權開放的是逐項內容，
    不是整個板塊；把 worker 放進來等於讓他繞過 ② 層看到所有 members 板塊。

    ⚠ 2026-08-01 改：舊實現是 `user["is_admin"] or user["full_access"]`，讀資料庫
    欄位；而註冊流程對每個自助註冊者寫死 full_access=1 → 人人「完整權限」。
    現在一律委託 roles，按 creator 帳號名＋白名單按需計算，不碰那兩個欄位。
    """
    return roles.is_admin(user)


def _vismap():
    """本請求的板塊可見性（帶默認補齊），緩存在 g，避免一次請求多次查庫。"""
    vm = getattr(g, "_vismap", None)
    if vm is None:
        conn = db.get_db()
        stored = db.get_section_visibility(conn)
        conn.close()
        vm = {k: stored.get(k, DEFAULT_VISIBILITY) for k in SECTION_KEYS}
        g._vismap = vm
    return vm


def can_see(section_key) -> bool:
    """當前用戶能否看見某板塊（供模板導航門控）。"""
    if not config.CONTENT_GATING:      # 分級總開關關閉：人人可見全部
        return True
    if is_full(g.get("user")):
        return True
    return _vismap().get(section_key, DEFAULT_VISIBILITY) == "public"


def enforce():
    """before_request 守衛（第②層，板塊粗分級）：受限登錄用戶直訪 members 板塊 → 403。
    匿名請求交給各路由自身的 login_required（此處放行）；admin 層以上全放行。

    ⚠ 這一層受 CONTENT_GATING 開關管、默認關；**版權硬鎖不在這裏**，
    在下面的 enforce_restricted_item()，那個恒生效。"""
    if not config.CONTENT_GATING:      # 板塊分級開關關閉：不攔板塊（版權鎖不受影響）
        return
    user = g.get("user")
    if user is None or is_full(user):
        return
    sec = section_for(request.endpoint, request.path)
    if sec is None:
        return
    if _vismap().get(sec, DEFAULT_VISIBILITY) != "public":
        abort(403)


# ============================================================
#  ① 版權硬鎖（item 級）：恒生效，不看 CONTENT_GATING
# ============================================================

# endpoint → (view_args 裏放 slug 的參數名, 受限清單 kind)
_ITEM_GUARD = {
    "main.reader":           ("slug", "book"),        # /library/<slug>
    "main.book_download":    ("slug", "book"),        # /library/<slug>/download
    "main.study_book":       ("slug", "html_book"),   # /library/study/<slug>/
    "main.study_book_file":  ("slug", "html_book"),   # /library/study/<slug>/<file>
    "main.dict_download":    ("slug", "dict"),        # /dictionaries/<slug>/download
    "main.dict_source":      ("slug", "dict"),        # /dictionaries/<slug>/source
    "main.dict_preview":     ("slug", "dict"),        # /dictionaries/<slug>/preview
}

# 預生成的詞典預覽片段是 Flask 靜態文件（/static/preview/<slug>.html），
# **完全不經任何路由與登錄檢査**——匿名訪客直接就能取到在版權詞典的正文片段。
# 這是本次修復裏最隱蔽的一個洞，必須按路徑攔。
_PREVIEW_PREFIX = "/static/preview/"

# ------------------------------------------------------------
#  受限**靜態數據檔**（2026-08-01 第三輪）
# ------------------------------------------------------------
# 目前唯一一項：/learn/ 學生站的借詞 JSON。它的 `th` 欄（~4,845 條泰文釋義）
# 與已鎖詞典 `royal_institute_2011` 同一批爬取所得，ORST 版權完整
# （依據見 inventory.py 的 RESOURCES["loanwords_th_defs"]）。
#
# 為什麼不能沿用上面的 _ITEM_GUARD：那個按 (endpoint, slug) 判，而這是一個
# **檔案**，沒有 slug；更麻煩的是同一份檔案有兩個互不相干的處理器在服務——
#   ① /learn/assets/data/loanwords.json        → views_learn 的 catch-all 路由
#   ② /static/learn/assets/data/loanwords.json → Flask 內建 static 處理器
# 而 build.py 為每個語種各烤了一份副本（zh / en / th），於是實測有 6 個公開 URL
# 指向同一份數據。掛裝飾器只能堵住 ①，且要逐語種掛。
#
# 故按**路徑**攔在 before_request：一處堵死全部入口，將來 build.py 多烤一個
# 語種副本（/learn/de/assets/data/loanwords.json）或挪動目錄層級也自動在內。
# 比對用 basename 而非完整路徑，就是為了不被目錄層級調整繞開。
#
# ⚠ 2026-08-01 第四輪：basename → **清冊 key**（原本只是一個 basename 集合）。
# 改成映射是為了讓這個檔案也能被 worker 專案分權涵蓋——它現在與詞典/整書走
# 同一個 roles.can_view_item()，只是 kind 為 "resource"、"slug" 為清冊 key。
# 若不這麼做，「請人來核泰語詞源」這個正是用戶提的場景反而是唯一不能授權的東西。
_RESTRICTED_STATIC_ROOTS = ("/learn/", "/static/learn/")
_RESTRICTED_STATIC_KEYS = {"loanwords.json": "loanwords_th_defs"}


def enforce_restricted_item():
    """在版權內容（詞典／整書／受限資料檔）的硬鎖：無權訪問 → 404。

    404 而非 403 是刻意的：403 等於告訴對方「這裏有東西，只是你看不到」，
    對版權材料而言連存在性都不該泄露。

    ⚠ 第四輪改動：判斷從「是不是 admin」細化為 `roles.can_view_item(slug, kind)`
    ——**逐項**判。對 creator/admin 結果不變（恒 True，函式第二步就是舊的
    has_restricted_access）；對 worker 則按「該項 projects 標籤 ∩ 他的專案」放行。
    不能再在函式開頭用 has_restricted_access 提前 return，那樣 worker 會在還沒
    輪到逐項判斷之前就被當成 student 一刀切掉。
    """
    user = g.get("user")

    rule = _ITEM_GUARD.get(request.endpoint)
    if rule:
        arg, kind = rule
        slug = (request.view_args or {}).get(arg)
        if not roles.can_view_item(slug, kind, user):
            abort(404)

    path = request.path or ""
    if path.startswith(_PREVIEW_PREFIX) and path.endswith(".html"):
        slug = path[len(_PREVIEW_PREFIX):-len(".html")]
        if not roles.can_view_item(slug, "dict", user):
            abort(404)

    if path.startswith(_RESTRICTED_STATIC_ROOTS):
        key = _RESTRICTED_STATIC_KEYS.get(path.rsplit("/", 1)[-1])
        if key and not roles.can_view_item(key, "resource", user):
            abort(404)
