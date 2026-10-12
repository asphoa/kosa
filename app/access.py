"""門控守衛。三層，分工見 config.py 的說明，這裏是實現。

**① 版權硬鎖（item 級，恒生效、無開關）** — enforce_restricted_item()
    roles.RESTRICTED_{DICTS,BOOKS,HTML_BOOKS,RESOURCES} 裏列名的在版權內容，
    creator/admin 之外一律 **404**（不是 403、不是跳登錄頁——讓 student
    與匿名訪客連它存在都不知道；且**不出任何提示**，連結／卡片／列表項在他們
    眼裏根本不渲染，見 content.py 的過濾）。不受 CONTENT_GATING 影響。
    兩個例外，都在 roles.can_view_item 裏：
      - worker 專案分權：被標進他所屬專案的那幾項可見，其餘照舊 404
        （目前無任何項目標了專案，故此例外為空）；
      - 逐用戶內容授權（2026-08-03）：後台按下「給完整」的帳號，受限內容
        全部可見（users.full_access，見 roles.has_content_grant）。他仍**不是**
        admin——/admin、/reports/content 對他一樣 404。

    另有**板塊級**硬鎖 RESTRICTED_SECTIONS（目前只有 /refs），見下方定義：
    整塊都是在版權內容、沒有 slug 可逐項判，故只能整塊攔。判斷同樣是
    roles.has_restricted_access()，所以被授權的老師在這裏也一併放行。

    這一層攔三種形狀的東西，都在 enforce_restricted_item() 裏：
      a) 有 slug 的路由（詞典／整書）——按 (endpoint, slug) 判，見 _ITEM_GUARD；
      b) 預生成的詞典預覽片段——按 /static/preview/<slug>.html 路徑判；
      c) 受限的**靜態數據檔**（借詞 JSON）——按路徑判，見 _RESTRICTED_STATIC_*。
    b/c 都不經任何 view，掛裝飾器沒地方掛，只能攔在 before_request。

**② 板塊粗分級（section 級，可選）** — enforce() / can_see()
    把 14 個導航板塊分成 public 與 members，由 /admin/visibility 設置，
    受 KOSA_CONTENT_GATING 開關管，默認關。與版權無關，供將來按班級收緊。

①②兩層共用同一個權限判斷 `roles.has_restricted_access()`，不存在第二套身份系統。

**③ 全站登入牆（2026-08-04）** — enforce_login_wall()
    用戶明確要求：**除白名單外，未登錄一律看不到任何東西**——這是比①②更基礎的一層，
    問的是「有沒有登錄」，不是「登錄後看得到哪一層」，故獨立於上面兩層、且排在最前面
    （g.user 一旦是 None，後面兩層的差異對他毫無意義）。
    白名單只有：登入/註冊/登出三個路由、渲染任何頁面都需要的共用靜態資源
    （/static/css /static/js /static/img）、`/api/whoami`（登錄態探測，本來就设計成
    給未登錄者呼叫）。首頁 `/` 不必列入白名單——Caddy 的 `@omhome` 直接在反代到 Flask
    之前就地服務落地頁，這個路徑從未真正抵達這裏。
    ⚠ 這一層修的是 2026-08-04 稽核發現的真實漏洞：/static/reader/ 下的閱讀器（含
    272 本書的逐詞語法/詞典數據）、/learn/、/tools、/grammar 等一大片內容完全沒有
    `@login_required`，是純靜態檔案或未掛裝飾器的路由，未登錄訪客能直接讀取——
    含部分在版權詞典數據（見①層修復記錄）。以前的做法是逐路由掛裝飾器，這正是
    「忘掛一個就裸奔」的形狀；這層改用白名單反著來：除非明確列出，否則一律要求登錄，
    以後新增路由不會被漏掉。
"""
import posixpath

from flask import g, request, abort, redirect, url_for
from . import db, config, roles


def _normalized_path() -> str:
    """`request.path` 正規化後的版本——只給下面的路徑前綴比對用，不影響 Flask
    路由派發本身（那個看的是原始 request.path，不受這個函式影響）。

    ⚠ 2026-08-07：這是本檔案 260807 安全審查抓到的漏洞的根因修復。
    enforce_login_wall()/enforce_restricted_item() 原本直接對**未正規化**的
    request.path 做前綴比對，而 Flask 的 static 檔案處理器在解析實際檔案時
    會先正規化路徑再找檔案——兩邊看到的不是同一個目標。
    `/static/css/../preview/x.html` 對前綴比對是「白名單前綴 /static/css/」
    （於是登入牆放行、版權硬鎖的 `_PREVIEW_PREFIX` 判斷也對不上而漏判），
    對檔案伺服器卻真的解析成 /static/preview/x.html——版權詞典正文片段對
    匿名訪客可讀，正式站上已確認可利用（260807 Fable 安全審查 S1，已回報）。
    `..`／`.` 在這裡先摺平，讓兩邊看到的是同一個字串，此後兩層守衛才有意義。
    百分號編碼（`%2e%2e`）不需要另外處理：WSGI 伺服器交給 Flask 之前就已經
    解碼過 PATH_INFO，`request.path` 拿到的本來就是解碼後的明文。"""
    return posixpath.normpath(request.path or "/")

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

# ------------------------------------------------------------
#  板塊級版權硬鎖（2026-08-03 晚起；260807 晚 refs 移出，改走書級判斷）
# ------------------------------------------------------------
# 這裏列的板塊**整個**都是在版權內容，且沒有 slug 可供逐項判斷，故只能整塊鎖。
# 與 ② 層那個可配置的 public/members 分級**不是**一回事：它恒生效、不看
# CONTENT_GATING、不受 /admin/visibility 影響，語義等同 ① 層的版權硬鎖。
#
# 🔴 260807 晚：refs 已移出這個集合。260709a 審計的前提原是「10 部參考書
# 整塊都是版權內容」，但重新核對 inventory.REFS_BOOKS 發現其實只有 6 本
# 真的 all-rights-reserved（Mayrhofer EWAia I/II、Salomon、Renou、
# Wackernagel AiG II,2、Kale 校訂本），另外 4 本（Lanman 1884、Wackernagel
# AiG I/II,1/III）本身已公有領域，此前只是隨板塊一併連坐鎖住——前提不成立，
# 板塊級硬鎖不再適用。改為**書級**判斷（跟詞典/整書同一套模式）：一般登入
# 用戶可查那 4 本 PD 書，另 6 本仍只對 has_restricted_access() 的帳號開放，
# 判斷邏輯搬進 views_refs.py 本身逐本過濾檢索結果，不再靠這裏的板塊級
# before_request 兜底。片段長度上限仍未實現，是那 6 本繼續留鎖的直接理由，
# 見 80_reports/260807c、260807d 兩份報告。
#
# 這個集合目前為空，機制保留：將來若真的出現「整塊都是版權內容、無法逐項
# 判斷」的新板塊，同樣加進來即可，餵給下面同一組 can_see()／
# enforce_restricted_item()。
RESTRICTED_SECTIONS = frozenset()

# endpoint（精確名）→ 板塊
_ENDPOINT_SECTION = {
    "main.library": "library", "main.reader": "library", "main.book_download": "library",
    "main.facsimile": "library", "main.facsimile_image": "library",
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
    """完整權限＝admin 層以上，**或**被管理員逐一授予內容權限（users.full_access）。
    **worker 不算**——專案分權開放的是逐項內容，不是整個板塊；把 worker 放進來
    等於讓他繞過 ② 層看到所有 members 板塊。

    ⚠ 2026-08-01：舊實現是 `user["is_admin"] or user["full_access"]`，直接讀兩個
    資料庫欄位；而當時註冊流程對每個自助註冊者寫死 full_access=1 → 人人「完整權限」。
    ⚠ 2026-08-03：改為委託 `roles.has_restricted_access()`。看起來像是把上面那行改
    回來了，其實不是，差別有二：(a) 判斷收攏進 roles 這一個權威函式，不在這裏自己
    讀欄位——is_admin 那一列仍然永久無效，只有 full_access 這一列有效；(b) full_access
    的寫入路徑已從「匿名自助註冊」換成「後台 @admin_required 的單一路由」。
    照這樣接上，① 版權硬鎖與 ② 板塊分級對同一個人的判斷必然一致，
    不會出現「書看得到、板塊進不去」這種兩套機制互不知情的裂縫。

    （本層受 CONTENT_GATING 管、生產環境默認關，故此改動目前不改變線上行為。）
    """
    return roles.has_restricted_access(user)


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
    """當前用戶能否看見某板塊（供模板導航門控）。

    ⚠ 版權硬鎖那幾個板塊（RESTRICTED_SECTIONS）判在最前面、且在 CONTENT_GATING
    之前——因為生產機沒設那個開關，判在後面等於恒不生效（這正是 2026-08-01 事故
    第 2 條的形狀：守衛第一行就 return，一個請求都不攔）。這裏的順序是刻意的。
    """
    if section_key in RESTRICTED_SECTIONS:
        user = g.get("user")
        return user is not None and roles.has_restricted_access(user)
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
    "main.facsimile":        ("slug", "book"),        # /library/<slug>/page/<n>
    "main.facsimile_image":  ("slug", "book"),        # /library/<slug>/page/<n>/image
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

    # 板塊級硬鎖兜底（260807 起 RESTRICTED_SECTIONS 通常為空——refs 已改走
    # 書級判斷，見上方定義處說明）。機制保留給未來真正整塊在版權的板塊。
    if section_for(request.endpoint, request.path) in RESTRICTED_SECTIONS:
        if user is None or not roles.has_restricted_access(user):
            abort(404)

    rule = _ITEM_GUARD.get(request.endpoint)
    if rule:
        arg, kind = rule
        slug = (request.view_args or {}).get(arg)
        if not roles.can_view_item(slug, kind, user):
            abort(404)

    path = _normalized_path()
    if path.startswith(_PREVIEW_PREFIX) and path.endswith(".html"):
        slug = path[len(_PREVIEW_PREFIX):-len(".html")]
        if not roles.can_view_item(slug, "dict", user):
            abort(404)

    if path.startswith(_RESTRICTED_STATIC_ROOTS):
        key = _RESTRICTED_STATIC_KEYS.get(path.rsplit("/", 1)[-1])
        if key and not roles.can_view_item(key, "resource", user):
            abort(404)


# ============================================================
#  ③ 全站登入牆（2026-08-04）：白名單以外，未登錄一律導向登錄頁
# ============================================================

# 精確 endpoint 白名單：登入/註冊/登出本身，以及登錄態探測（未登錄者本就要能呼叫）。
# main.health：健康檢查探針供 Caddy／外部監控輪詢，不能要求先登入。
# agent_bridge.poll / agent_bridge.result（2026-08-08）：kosa ⇄ Mac codex agent
# 橋接的 worker 端點。調用方是無人值守腳本，天生沒有登入 session、也不該有——
# 它走的是完全獨立的 Bearer token 鑑權（見 app/views_agent_bridge.py），這裡
# 只是不讓「全站登入牆」這一層更早攔截，不是替它關掉鑑權；沒帶對 token 一樣會
# 在 views_agent_bridge._guard() 被 401 擋下，本白名單只解決「先被導向 /login
# 而不是先被判 401」的順序問題。
_LOGIN_WALL_ENDPOINTS = frozenset({
    "auth.login", "auth.register", "auth.logout", "srs.whoami", "main.health", "main.credits",
    "agent_bridge.poll", "agent_bridge.result",
})

# 路徑前綴白名單：渲染**任何**頁面（含登錄/註冊頁本身）都需要的共用靜態資源。
# 不含 /static/reader/、/static/learn/ 等內容目錄——那些正是這層要攔的東西。
# /static/audio/ceremony/：260813 加，om 落地頁（匿名可見，Caddy 直服，本來就在
# 登入牆之外）按 Enter 播放的典禮唱誦音檔，訪客本來就還沒登入，音檔若被登入牆攔下
# 會靜默播放失敗（<audio> 收到 302 轉去 /login 的 HTML，不是音檔）。刻意只白名單這一個
# 子目錄，不是整個 /static/audio/，避免以後別的音檔內容被誤放行。典禮結束後這段
# 首頁播放邏輯會被撤掉，屆時這條白名單也一併移除。
_LOGIN_WALL_PATH_PREFIXES = ("/static/css/", "/static/js/", "/static/img/", "/static/audio/ceremony/")


def enforce_login_wall():
    """未登錄訪客除白名單外一律導向登錄頁。是比①②更基礎的一層，判斷只有
    「有沒有登錄」，跟①②「登錄後看哪一層」無關，故獨立判斷、排在最前面。

    對已登錄用戶（含 student，非僅 admin/full）永遠放行——這層不做任何
    版權/分級判斷，那是①②的事；這裏只擋純匿名訪客。"""
    if g.get("user") is not None:
        return None
    if request.endpoint in _LOGIN_WALL_ENDPOINTS:
        return None
    path = _normalized_path()
    if path.startswith(_LOGIN_WALL_PATH_PREFIXES):
        return None
    return redirect(url_for("auth.login", next=request.path))
