"""四層角色（creator / admin / worker / student）＋受限內容清單——**存取控制的單一權威來源**。

2026-08-01 事故背景（讀懂這段再改本文件）
------------------------------------------------
舊機制有兩個獨立的洞，疊在一起等於完全不設防：

1. `views_auth.register()` 對每個自助註冊者寫死 `full_access=1`。站點開放註冊、
   無郵箱驗證 → 任何陌生人 10 秒就能拿到與站長相同的權限。
2. `access.enforce()` 受 `CORPUS_CONTENT_GATING` 開關管，而生產機 `corpus.env`
   裏根本沒設這個變量 → 守衛第一行直接 return，一個請求都不攔。

**根因是「把權限當成註冊流程能寫進資料庫的一個旗標」。** 因此本模塊立下鐵律：

    權限一律按需從配置計算，絕不讀 users 表的 is_admin / full_access 欄位。

`users.is_admin` / `users.full_access` 兩列**保留但已失效**（不做 migration，
避免無謂風險）；任何代碼路徑——包括註冊、後台面板、將來新寫的功能——再怎麼往這兩列
寫值，都不可能提權。要給誰 admin，只有一條路：改 `/opt/corpus/corpus.env` 的
`CORPUS_ADMINS`，重啓 corpus-site。

角色定義
------------------------------------------------
- **creator**：`CORPUS_CREATOR`（默認 `asphodelus`）。擁有 admin 全部權限，外加
  「誰是 admin」的任免權。**任何人（含 admin）都不能修改／停用／刪除 creator 帳戶**，
  這是防鎖死的安全閥（見 `views_admin.py` 的 `_guard_creator`）。
- **admin**：creator ∪ `CORPUS_ADMINS` 白名單（逗號分隔的 username 或 email，
  大小寫不敏感）。能看**全部**受限內容，`/reports`、`/refs` 也是這一層。
- **worker**（2026-08-01 第四輪新增）：`CORPUS_PROJECTS` 裏某個專案的成員。
  **不是 admin 的子集**，是介於 admin 與 student 之間、範圍受限的一層：
  只看得到「他所屬專案 ∩ 該項目 `projects` 標籤」有交集的那幾項受限內容，
  其餘受限內容與 student 一樣 404；也**拿不到** admin 的站務能力
  （`/admin`、`/reports/content`、`/refs` 全走 `is_admin()`，worker 一律 404）。
  換句話說：worker ＝ student ＋ 他那幾項。
- **student**：其餘所有登錄帳號（含現有的 `khan`）。看不到受限內容。
- **anon**：未登錄。等同 student，另受各路由自身的 `login_required` 管。

worker 的兩把鑰匙（缺一不可，故意分兩處）
------------------------------------------------
① **人事**在 `CORPUS_PROJECTS`（部署配置，改 env + restart，不動代碼）；
② **內容**在 `inventory.py` 每項的 `projects=[…]`（內容側事實，屬代碼庫）。
判斷＝兩者取交集。分開放是因為這兩件事的變更節奏與審核標準不同：
換個人幫忙不該要求改代碼；而「哪份在版權材料對外多開一道口子」是版權決定，
必須留在代碼庫裏有 diff、有 review，不能靠改一個環境變量悄悄放行。

**本輪交付的是空機制**：`inventory.py` 裏沒有任何一項填了 `projects`，
`CORPUS_PROJECTS` 也沒設 → 判斷恒為空交集，行為與加這套之前逐字節一致。

兩個 admin 裝飾器怎麼選
------------------------------------------------
- `admin_required`：站務頁（/admin）。匿名 → 跳登錄頁，student → 404。
- `admin_only`：受版權管制的頁（/refs、/reports/content）。**匿名也 404**，
  不泄露路徑存在性。

在模板/邏輯裏判角色一律用 `roles.is_admin(user)`。**不要再開第二套白名單環境變量**
——一套 `CORPUS_ADMINS` 管到底，否則又會出現「兩套機制互不知情」的坑。
"""
import functools

from flask import g, has_request_context, redirect, url_for, request, abort

from . import config, inventory

ROLE_ANON = "anon"
ROLE_STUDENT = "student"
ROLE_WORKER = "worker"
ROLE_ADMIN = "admin"
ROLE_CREATOR = "creator"


# ============================================================
#  受限內容清單（🔴RED：在版權、無許可）
#  這裏列出的 slug：creator / admin 可訪問，其餘一律 **404**
#  （不是 403、不是跳登錄頁——不讓 student 與匿名訪客知道它存在）。
# ============================================================
#
# ⚠ 2026-08-01 第二輪改動：這三個集合**不再手寫**，由 `app/inventory.py` 的
#   逐項清冊派生。原因是同一批 slug 曾要維護兩份——一份決定「鎖不鎖」、
#   一份供報表分類——兩份遲早兜不上，而兜不上的方向多半是「報表說沒問題、
#   實際卻在裸奔」。現在鎖定與報表吃同一份資料，改內容只改 inventory.py。
#
#   版權依據（每項為什麼在這裏）也一併寫在 inventory.py，不再散落在註釋裏。

RESTRICTED_DICTS = inventory.restricted_slugs("dict")
RESTRICTED_BOOKS = inventory.restricted_slugs("book")
RESTRICTED_HTML_BOOKS = inventory.restricted_slugs("html_book")
# 非 slug 的受限資源（目前只有借詞表泰文釋義欄 loanwords_th_defs）。
# 併進同一張 kind 表，讓它也能走 can_view_item()／worker 專案分權，
# 而不是在 access.py 裏另寫一條特例。
RESTRICTED_RESOURCES = inventory.restricted_slugs("resource")

# kind → 清單。access.enforce_restricted_item() 與 content.py 的列表過濾共用。
RESTRICTED_SETS = {
    "dict": RESTRICTED_DICTS,
    "book": RESTRICTED_BOOKS,
    "html_book": RESTRICTED_HTML_BOOKS,
    "resource": RESTRICTED_RESOURCES,
}


def is_restricted(slug, kind) -> bool:
    """slug 是否屬於受限內容。kind ∈ {dict, book, html_book}。"""
    return bool(slug) and slug in RESTRICTED_SETS.get(kind, frozenset())


# ============================================================
#  角色判定（唯一權威：config，不碰資料庫欄位）
# ============================================================

def _field(user, key):
    """安全取 sqlite3.Row / dict 的欄位；缺失或 None 回空串。"""
    if user is None:
        return ""
    try:
        val = user[key]
    except (KeyError, IndexError, TypeError):
        return ""
    return (val or "").strip().lower() if isinstance(val, str) else ""


def _identities(user) -> set:
    """該用戶用來比對名單的身份串（username / email，已小寫去空）。
    admin 白名單與 worker 專案名單都用它，兩處認人的規則因此必然一致。"""
    return {_field(user, "username"), _field(user, "email")} - {""}


def is_creator(user) -> bool:
    """唯一固定帳號，按 username 認。不可被任何人修改／降級／刪除。"""
    if user is None or not config.CREATOR_USERNAME:
        return False
    return _field(user, "username") == config.CREATOR_USERNAME


def is_admin(user) -> bool:
    """creator ∪ CORPUS_ADMINS 白名單（username 或 email 命中皆可）。

    ⚠ 刻意**不**看 users.is_admin 欄位——那正是這次漏洞的形狀。
    """
    if user is None:
        return False
    if is_creator(user):
        return True
    if not config.ADMIN_WHITELIST:
        return False
    return bool(_identities(user) & config.ADMIN_WHITELIST)


def projects_of(user) -> frozenset:
    """該用戶所屬的 worker 專案 id 集合（username 或 email 命中皆算）。

    與 is_admin() 同一風格：按需從 config.PROJECT_MEMBERS 算，**不讀資料庫欄位**。
    admin/creator 不必列進任何專案——他們走 has_restricted_access() 那條全通路徑，
    這個函式只管「範圍受限」的那一層。
    """
    if user is None or not config.PROJECT_MEMBERS:
        return frozenset()
    me = _identities(user)
    if not me:
        return frozenset()
    return frozenset(pid for pid, members in config.PROJECT_MEMBERS.items()
                     if me & members)


def is_worker(user) -> bool:
    """是否為某個專案的工作人員（且尚未是 admin——admin 不必降級稱呼）。"""
    if user is None or is_admin(user):
        return False
    return bool(projects_of(user))


def role_of(user) -> str:
    if user is None:
        return ROLE_ANON
    if is_creator(user):
        return ROLE_CREATOR
    if is_admin(user):
        return ROLE_ADMIN
    if projects_of(user):
        return ROLE_WORKER
    return ROLE_STUDENT


def current_user():
    return g.get("user") if has_request_context() else None


def has_restricted_access(user=None) -> bool:
    """能否看受限（在版權）內容＝是否 admin 層以上。

    這是**全站唯一**的受限內容判斷函式：路由守衛、列表過濾、詞典釋義過濾、
    模板導航、將來的 /reports 全都走它，不要另寫第二個。

    非請求上下文（構建腳本離線調用 content.py）不過濾——那裏沒有請求也沒有讀者，
    過濾只會讓腳本靜默丟數據。網頁請求恒有上下文，故不影響線上判斷。
    """
    if user is None:
        if not has_request_context():
            return True
        user = current_user()
    return is_admin(user)


def can_view_item(slug, kind, user=None) -> bool:
    """**逐項**存取判斷——路由守衛、列表過濾、釋義過濾一律走這一個函式。

    判斷順序（與 CLAUDE 需求書的四條規則逐條對應）：
      1. 不在受限清冊裏的內容 → 恒可見（本函式對普通內容無副作用，可以放心到處調）。
      2. creator / admin → 恒可見，不受專案限制（走 has_restricted_access，
         連「離線腳本無請求上下文」的既有語義也一併繼承，不另寫一套）。
      3. 其餘用戶（含 student）→ 該項 `projects` 標籤 ∩ 該用戶所屬專案 非空才可見。
      4. 否則不可見（調用方負責轉成 404，而非 403）。

    這**不是**平行的第二套判斷：它把既有的 has_restricted_access() 包在第 2 步裏，
    admin 那條路徑一個字節都沒改；worker 只是在它回 False 之後多了一次交集判斷。
    `projects` 全空（本輪的狀態）時第 3 步恒為 False → 行為等同加它之前。
    """
    if not is_restricted(slug, kind):
        return True
    if has_restricted_access(user):
        return True
    if user is None:
        user = current_user()
    tags = inventory.projects_for(kind, slug)
    return bool(tags and (tags & projects_of(user)))


def blocked_slugs(kind, user=None) -> frozenset:
    """該用戶**看不到**的受限 slug 集合（admin 為空集；worker 已扣掉自己專案的）。

    給需要「一次拿一整份黑名單」的調用方用（Reader 的 dict.sqlite 釋義過濾），
    語義與 can_view_item 完全一致——它就是逐項調 can_view_item 算出來的。
    """
    return frozenset(s for s in RESTRICTED_SETS.get(kind, frozenset())
                     if not can_view_item(s, kind, user))


# ============================================================
#  裝飾器（/admin 現用；將來 /reports 直接複用同一個）
# ============================================================

def _admin_gate(view, anon_404):
    """admin 判定的共用實現。兩個裝飾器只差「匿名訪客怎麼辦」。

    ⚠ worker **不**從這裏放行，這是刻意的：專案分權開放的是「幾項受限內容」，
    不是站務能力。/admin、/reports/content、/refs 對 worker 與 student 一樣 404。
    要給誰站務權限只有 CORPUS_ADMINS 一條路，別在這裏加 `or is_worker(user)`。"""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("user")
        if user is None:
            if anon_404:
                abort(404)
            return redirect(url_for("auth.login", next=request.path))
        if not is_admin(user):
            abort(404)
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """admin 層專屬**站務**路由（/admin 等）。

    未登錄 → 跳登錄頁（creator 會話過期時還能自己登回來）；
    已登錄但非 admin → **404**，對 student 而言該路由不存在。
    """
    return _admin_gate(view, anon_404=False)


def admin_only(view):
    """admin 層專屬**受版權管制**的路由（/refs、內容狀態報表）。

    與 admin_required 的唯一區別：匿名訪客也吃 404，不跳登錄頁。

    為什麼要分兩個：跳登錄頁等於回答「這條路徑是存在的，只是你沒登錄」。
    對站務頁（/admin）無所謂——誰都知道網站有後台；但對在版權材料，
    連存在性都不該泄露，這與 access.enforce_restricted_item() 選 404 而非 403
    是同一條理由。判斷邏輯仍是唯一的 is_admin()，沒有第二套身份系統。
    """
    return _admin_gate(view, anon_404=True)


def creator_required(view):
    """creator 專屬路由（「誰是 admin」的任免權等）。目前無路由使用，留給後續。"""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("user")
        if user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not is_creator(user):
            abort(404)
        return view(*args, **kwargs)
    return wrapped
