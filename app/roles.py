"""三層角色（creator / admin / student）＋受限內容清單——**存取控制的單一權威來源**。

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
  大小寫不敏感）。能看受限內容，將來 `/reports` 欄目也用同一層。
- **student**：其餘所有登錄帳號（含現有的 `khan`）。看不到受限內容。
- **anon**：未登錄。等同 student，另受各路由自身的 `login_required` 管。

給將來 /reports 用
------------------------------------------------
直接 `from .roles import admin_required` 掛在路由上，或在模板/邏輯裏用
`roles.is_admin(user)`。**不要再開第二套白名單環境變量**——一套 `CORPUS_ADMINS`
管到底，否則又會出現「兩套機制互不知情」的坑。
"""
import functools

from flask import g, has_request_context, redirect, url_for, request, abort

from . import config

ROLE_ANON = "anon"
ROLE_STUDENT = "student"
ROLE_ADMIN = "admin"
ROLE_CREATOR = "creator"


# ============================================================
#  受限內容清單（🔴RED：在版權、無許可）
#  依據＝Obsidian 260709a-kosa版権審計 的 R1 / R2 兩節，版權判斷已定稿，
#  本文件只負責落地存取控制，不重做法律判斷。
#  這裏列出的 slug：creator / admin 可訪問，其餘一律 **404**
#  （不是 403、不是跳登錄頁——不讓 student 與匿名訪客知道它存在）。
# ============================================================

# R2：在版權詞典（修訂版／編纂版自帶版權，CDSL 的 BY-NC-SA 不能對抗這些出版社）。
# 其餘 40 本公有領域詞典維持現狀，對所有登錄用戶開放。
RESTRICTED_DICTS = frozenset({
    "royal_institute_2011",                      # R3 泰國皇家學術院詞典 2011（最緊）
    "apte_practical_1957",                       # Prasad Prakashan 修訂版
    "apte_practical_1957_th",                    # 上者的泰譯＝派生作品
    "edgerton_buddhist_hybrid_1953",             # Yale UP
    "stchoupak_dictionnaire_1959",               # Renou 歿 1966 → 法國保護至 2036
    "mani_puranic_encyclopedia_1975",            # Motilal
    "mehendale_mahabharata_cultural_index_1993",
    "meulenbeld_sanskrit_plants_1974",
    "sharma_gupta_inscriptions_names_1978",
    "sircar_indian_epigraphical_glossary_1966",  # Motilal
})

# R1（HTML 學習版）：St James 教材 7 本，~1997 倫敦，機構版權，UK life+70。
RESTRICTED_HTML_BOOKS = frozenset({
    "StJames_Mahabharata_1_TH",
    "StJames_Mahabharata_2_TH",
    "StJames_Mahabharata_3_TH",
    "StJames_Stories_of_Krishna_1_TH",
    "StJames_Stories_of_Krishna_2_TH",
    "StJames_Story_of_Rama_1_TH",
    "StJames_Story_of_Rama_2_TH",
})

# R1（OCR 閱讀庫整書）：CONTENT_ROOT 下的目錄名。登錄牆只降被發現概率，
# 不構成合法抗辯；整書複制在合理使用裏權重最差，故一併鎖進 creator/admin 層。
RESTRICTED_BOOKS = frozenset({
    "Goldman_Devavanipravesika",                 # Goldman 1999, UC Berkeley
    "Ruppel_Cambridge_Intro",                    # Ruppel 2017, CUP
    "Pancatantra_Olivelle",                      # Olivelle 譯 2006, OUP（風險最高）
    "Salomon_Indian_Epigraphy",                  # Salomon 1998, OUP
    "Deshpande_Sanskrit_Primer",                 # Deshpande 1999, U Michigan
    "Mayrhofer_Sanskrit_Grammar_Alabama_1972",   # Ford 譯本自帶版權
    "Mayrhofer_Sanskrit_Grammatik_German",       # 1978
    "Mayrhofer_BandI",                           # EWAia I 1992, Carl Winter
    "Mayrhofer_BandII",                          # EWAia II 1996, Carl Winter
    "Goto_2013",                                 # Gotō, Old Indo-Aryan Morphology
    "tys",                                       # Coulson, Teach Yourself Sanskrit 2003
    "assimil",                                   # Balbir, Le sanskrit (Assimil) 2013
    "spoken_sanskrit",                           # Chaturvedi, Spoken Sanskrit 1995
    # 泰文教材（泰 life+50，均為現代書）
    "BeginningSanskrit1_Ravi_Thai",              # เริ่มเรียนภาษาสันสกฤต ๑ (ระวี)
    "Sanskrit_Basic_MCRU",                       # สันสกฤตพื้นฐาน (มจร)
    "Sanskrit_LitHistory_Thai",                  # ประวัติวรรณคดีสันสกฤต
    "SKT_Thai_1-5",                              # แบบเรียนภาษาสันสกฤต (ศ. วิสุทธ์)
    "SKT_Thai_6-10",
    "SKT_Thai_11-15",
    "SKT_Thai_16-20",
    "SKT_Thai_21-25",
    "SKT_Thai_26-30",
    "SKT_Thai_31-34",
})

# kind → 清單。access.enforce_restricted_item() 與 content.py 的列表過濾共用。
RESTRICTED_SETS = {
    "dict": RESTRICTED_DICTS,
    "book": RESTRICTED_BOOKS,
    "html_book": RESTRICTED_HTML_BOOKS,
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
    return bool({_field(user, "username"), _field(user, "email")} - {""}
                & config.ADMIN_WHITELIST)


def role_of(user) -> str:
    if user is None:
        return ROLE_ANON
    if is_creator(user):
        return ROLE_CREATOR
    if is_admin(user):
        return ROLE_ADMIN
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


# ============================================================
#  裝飾器（/admin 現用；將來 /reports 直接複用同一個）
# ============================================================

def admin_required(view):
    """admin 層專屬路由。

    未登錄 → 跳登錄頁（creator 會話過期時還能自己登回來）；
    已登錄但非 admin → **404**，對 student 而言該路由不存在。
    """
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("user")
        if user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not is_admin(user):
            abort(404)
        return view(*args, **kwargs)
    return wrapped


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
