"""內容分級門控：把登錄後的板塊分成 public（所有登錄用戶可見）與 members
（僅 full_access 用戶——憑有效邀請碼註冊者 / 管理員）。管理員在 /admin/visibility 設置。

兩處消費：
- before_request 守衛 enforce()：受限用戶直訪 members 板塊 → 403。
- 模板 can_see(key)：導航按可見性隱藏 members 板塊。

未在 section_visibility 表中設置的板塊，默認 **members**（白名單制，防版權內容
——如 StJames 學習版——因忘設而漏給公衆）。
"""
from flask import g, request, abort
from . import db, config

# 板塊目錄：(key, i18n_label)。順序＝管理頁與導航顯示順序。
SECTIONS = [
    ("library",      "nav_library"),
    ("readinglib",   "nav_readinglib"),
    ("dictionaries", "nav_dictionaries"),
    ("reader",       "nav_reader"),
    ("search",       "nav_search"),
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
    "hub.pali_index": "buddhist", "hub.pali_reader": "buddhist",   # 巴利讀本歸佛典板塊
    # srs 藍圖只 gate 生詞本數據；whoami（登錄態探測，導航到處要用）不 gate：
    "srs.srs_get": "srs", "srs.srs_post": "srs",
}
# 整個藍圖歸一個板塊（按 endpoint 前綴）
_BP_SECTION = {"search": "search", "refs": "refs", "loanwords": "loanwords",
               "spoken": "spoken", "drill": "drill"}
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
    """完整權限：管理員或 full_access=1。"""
    return bool(user) and (user["is_admin"] or user["full_access"])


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
    """before_request 守衛：受限登錄用戶直訪 members 板塊 → 403。
    匿名請求交給各路由自身的 login_required（此處放行）；完整權限用戶全放行。"""
    if not config.CONTENT_GATING:      # 分級總開關關閉：不攔任何內容
        return
    user = g.get("user")
    if user is None or is_full(user):
        return
    sec = section_for(request.endpoint, request.path)
    if sec is None:
        return
    if _vismap().get(sec, DEFAULT_VISIBILITY) != "public":
        abort(403)
