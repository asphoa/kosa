"""四層角色（creator / admin / worker / student）＋受限內容清單——**存取控制的單一權威來源**。

2026-08-01 事故背景（讀懂這段再改本文件）
------------------------------------------------
舊機制有兩個獨立的洞，疊在一起等於完全不設防：

1. `views_auth.register()` 對每個自助註冊者寫死 `full_access=1`。站點開放註冊、
   無郵箱驗證 → 任何陌生人 10 秒就能拿到與站長相同的權限。
2. `access.enforce()` 受 `KOSA_CONTENT_GATING` 開關管，而生產機 `kosa.env`
   裏根本沒設這個變量 → 守衛第一行直接 return，一個請求都不攔。

**根因不是「資料庫裏有這個欄位」，而是「一條不受信任的寫入路徑能寫這個欄位」。**
當年 `full_access` 危險，危險在自助註冊（任何陌生人、無驗證）能把它寫成 1；
不在於它是一列。分清這件事，下面 2026-08-03 的改動才讀得懂。

    **站務權限**（誰是 admin）一律按需從配置計算，絕不讀 users 表的 is_admin 欄位。

`users.is_admin` 這一列當時被判定**永久失效**：任何代碼路徑再怎麼往它寫值，
都不可能拿到 admin。要給誰 admin，只有一條路：改 `/opt/kosa/kosa.env` 的
`KOSA_ADMINS`，重啓 kosa-site。
（⚠ 2026-08-04 起這條有一處**受控的**修訂——見下面同日一節。當時寫「永久」
沒有錯：那時整個站還沒有任何一條可信的權限寫入路徑；是 2026-08-03 的
full_access 先例先證明了「單一受保護寫入路徑」這個模式站得住，重新啓用
這一列才有了前提。）

2026-08-03：`full_access` 重新啓用為「**內容**授權」（讀這段再改 has_restricted_access）
------------------------------------------------
需求：把在版權內容開放給某位老師，但**不能**順帶給他站務能力。白名單做不到——
`KOSA_ADMINS` 是全有全無，進了名單就同時拿到 /admin、用戶管理、群發訊息。
worker 專案分權也不合用：那是「幾項」，這裏要的是「全部受限內容」。

故 `users.full_access` 恢復為一個**逐用戶的內容授權旗標**，且僅此而已：

  能開什麼 → 版權硬鎖那一層（受限詞典／整書／資料檔）恒可見，等同 admin 的內容視野；
              2026-08-03 晚起也包含 `/refs` 參考書語義檢索——那是**板塊級**的在版權
              內容（Mayrhofer/Salomon/Renou 的正文片段），同屬「內容」而非站務。
  開不到什麼 → `/admin`、`/reports/content`、用戶管理、邀請碼、群發訊息
              全部仍走 `is_admin()`，一個字節都沒放寬（見 `_admin_gate`）。

**為什麼這次安全（與 2026-08-01 的差別，逐條對照）：**

  ①**寫入路徑**：當年是 `views_auth.register()`——匿名、開放註冊、無郵箱驗證。
    現在全站只有一條寫入路徑：`views_admin.toggle_access`，掛 `@admin_required`。
    註冊仍顯式寫 `full_access=0`（見 views_auth.py），且是唯一的 create_user 調用方。
  ②**授權範圍**：當年 `is_full()` 一旗標通吃，等於站長權限。現在這個旗標只影響
    內容可見性，站務面完全不通——即使旗標被誤寫，最壞後果是多看到內容，
    不是拿到後台。
  ③**歷史髒數據**：舊庫裏 `full_access=1` 的行有兩批來源（註冊寫死、以及
    migrate() 曾把既有帳號一律 grandfather 成 1），全都不是任何人有意授的權。
    重新啓用讀取的同時，`db.migrate()` 用 `PRAGMA user_version` 做了一次性清零，
    並刪掉了那條 grandfather 語句。**若沒有這一步，本次改動等於當場給三個舊測試
    帳號開放全部在版權內容**——這是本輪最容易漏的一環。

⚠ 因此 `has_restricted_access()` 讀 `full_access` 是**刻意**的，不是舊 bug 復發。
若將來要新增任何能寫這一列的路徑，先問一句：那條路徑的調用者是誰驗過身的？
答不上來就別加。

2026-08-04：`users.is_admin` 重新啓用為「資料庫任命的 admin」（creator 網頁任免）
------------------------------------------------
需求（創始者原話）：「admin 和創建者的區別就是：我能刪除他們、能改動他們，
但是他們不能來改動我。」——即 creator 要能在 /admin 頁面直接任免 admin，
不必每次 ssh 改 env、重啓服務。

新判斷：`is_admin()` ＝ creator ∪ `KOSA_ADMINS` 白名單 ∪ `users.is_admin`＝1。
**疊加**而非取代：env 白名單原樣保留、優先級不變，服務器上已配置的 admin
繼續生效；資料庫這一列是第三個並列來源，不是新的權威。

**為什麼這次安全（與 2026-08-01 的差別，沿用 full_access 那節的對照框架）：**

  ①**寫入路徑**：全站只有一條——`views_admin.toggle_admin`，掛
    `@roles.creator_required`。比 toggle_access 的 `@admin_required` 收得更窄：
    admin 是站務權限、範圍比內容授權大得多，寫入路徑相應收緊到只有 creator
    一個人（env 指定的固定帳號）能按。註冊路徑仍顯式寫 `is_admin=0`。
  ②**授權範圍**：這一列給的是完整站務能力，所以第①條必須比 full_access 嚴。
    「誰能任免 admin」收在 creator 一人手裏，同時堵死「兩個 admin 互相授權、
    繞開 creator 擴權」的鏈條——admin 之間**不能**互相任免，這是刻意設計，
    不是漏做。要放寬只需把那條路由的裝飾器換回 admin_required（單點改動），
    但先想清楚上面那條共謀鏈再動。
  ③**歷史髒數據**：舊庫的 is_admin=1 殘留自 2026-08-01 之前「首個註冊者自動
    成為管理員」等已廢除的路徑（本機庫實測 creator 那行就還躺着一個 1），
    都不是新機制下有意授的權。`db.migrate()` 的 v2 一次性清零處理，
    與 full_access 的 v1 同一形狀——沒有這一步，重新啓用讀取的當下，
    髒數據就地變成生效的站務權限。
  ④**creator 保護鏈條完整**：creator 的 admin 身份來自 `is_creator()`（按
    username 判），**不依賴**這一列，清零、誤寫都動不到他；新路由另有顯式
    檢查拒絕以 creator 為操作對象（與 delete_user/toggle_active 同一保護）。
  ⑤**防鎖死**：env 白名單這條路保留，萬一資料庫損壞或誤操作，
    服務器上改 env 永遠能恢復出一個 admin——與 creator 安全閥同理。

⚠ 兩個旗標欄位的分工，一句話版：`full_access`＝內容鑰匙（admin_required 可發），
`is_admin`＝後台鑰匙（creator_required 才可發）。發鑰匙的門檻與鑰匙的權限成正比。

⚠ env 白名單裏的 admin，其資格「配置鎖定」在 /opt/kosa/kosa.env——後台按鈕
寫的是資料庫那一列，對 env 命中無效。UI 必須把這種 admin 標成「配置鎖定」
（見 is_env_admin() 與 admin.html），否則 creator 會以為按了按鈕就收回了權限。

角色定義
------------------------------------------------
- **creator**：`KOSA_CREATOR`（默認 `asphodelus`）。擁有 admin 全部權限，外加
  「誰是 admin」的任免權。**任何人（含 admin）都不能修改／停用／刪除 creator 帳戶**，
  這是防鎖死的安全閥（見 `views_admin.py` 的 `_guard_creator`）。
- **admin**：creator ∪ `KOSA_ADMINS` 白名單（逗號分隔的 username 或 email，
  大小寫不敏感）∪ 資料庫任命（`users.is_admin`＝1，僅 creator 能在後台寫，
  2026-08-04 起）。能看**全部**受限內容，`/reports` 站務報表也是這一層。
- **grantee**（2026-08-03 新增，不是新角色、是掛在 student/worker 上的一個旗標）：
  後台被管理員按下「給完整」的帳號。內容視野等同 admin（含 `/refs`），
  站務能力等同 student。
  給／收＝`/admin` 裏那顆按鈕（寫 `users.full_access`），不必改 env、不必重啓。
- **worker**（2026-08-01 第四輪新增）：`KOSA_PROJECTS` 裏某個專案的成員。
  **不是 admin 的子集**，是介於 admin 與 student 之間、範圍受限的一層：
  只看得到「他所屬專案 ∩ 該項目 `projects` 標籤」有交集的那幾項受限內容，
  其餘受限內容與 student 一樣 404；也**拿不到** admin 的站務能力
  （`/admin`、`/reports/content` 走 `is_admin()`，worker 一律 404）。
  `/refs` 對 worker 同樣 404，但理由不同：那是板塊級的內容鎖，一次檢索跨十本書、
  沒有 slug 可供逐項判斷，專案分權在那裏無從施力（見 `restricted_content_only`）。
  換句話說：worker ＝ student ＋ 他那幾項。
- **student**：其餘所有登錄帳號（含現有的 `khan`）。看不到受限內容。
- **anon**：未登錄。等同 student，另受各路由自身的 `login_required` 管。

worker 的兩把鑰匙（缺一不可，故意分兩處）
------------------------------------------------
① **人事**在 `KOSA_PROJECTS`（部署配置，改 env + restart，不動代碼）；
② **內容**在 `inventory.py` 每項的 `projects=[…]`（內容側事實，屬代碼庫）。
判斷＝兩者取交集。分開放是因為這兩件事的變更節奏與審核標準不同：
換個人幫忙不該要求改代碼；而「哪份在版權材料對外多開一道口子」是版權決定，
必須留在代碼庫裏有 diff、有 review，不能靠改一個環境變量悄悄放行。

**本輪交付的是空機制**：`inventory.py` 裏沒有任何一項填了 `projects`，
`KOSA_PROJECTS` 也沒設 → 判斷恒為空交集，行為與加這套之前逐字節一致。

三個裝飾器怎麼選（前兩個判 is_admin＝站務，第三個判 has_restricted_access＝內容）
------------------------------------------------
- `admin_required`：站務頁（/admin）。匿名 → 跳登錄頁，student → 404。
- `admin_only`：站務性質但不該泄露存在性的頁（/reports/content 鎖定台賬）。
  **匿名也 404**，不泄露路徑存在性。
- `restricted_content_only`：整個板塊即在版權**內容**的頁（/refs）。判斷改用
  `has_restricted_access()`，故被逐一授權的老師進得去、student 與 worker 一律 404。
  匿名也 404。選錯的後果是實打實的：掛 `admin_only` 等於讓「給老師看書」對 /refs
  失效；把它掛到 /admin 則等於把後台鑰匙一起發出去。

在模板/邏輯裏判角色一律用 `roles.is_admin(user)`。**不要再開第二套白名單環境變量**
——一套 `KOSA_ADMINS` 管到底，否則又會出現「兩套機制互不知情」的坑。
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
#  這裏列出的 slug：creator / admin（及 2026-08-03 起被逐一授予內容權限的帳號、
#  以及標到自己專案的 worker）可訪問，其餘一律 **404**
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

# kind → **已登記的**受限清單（原供 access.enforce_restricted_item() 與 content.py 共用）。
# ⚠ 2026-08-07 起這已**不是**判斷依據——判斷走 is_restricted()／inventory.is_released()，
#   未登記的 slug 也一律受限，故本表恒為真實受限集的一個子集。留着只有兩個用途：
#   啓動日誌計數，以及 blocked_slugs() 的起始池（那裏須另餵 universe 才算得完整）。
RESTRICTED_SETS = {
    "dict": RESTRICTED_DICTS,
    "book": RESTRICTED_BOOKS,
    "html_book": RESTRICTED_HTML_BOOKS,
    "resource": RESTRICTED_RESOURCES,
}


def is_restricted(slug, kind) -> bool:
    """slug 是否屬於受限內容。kind ∈ {dict, book, html_book, resource}。

    ⚠ 2026-08-07 極性反轉：舊實現是 `slug in RESTRICTED_SETS[kind]`——一份黑名單，
    沒列到就放行。現在改判 `inventory.is_released()`：**清冊裏明確放行的才不擋**，
    未登記的 slug、未知的 kind 一律受限（fail-closed）。理由見 inventory.RELEASED。

    `RESTRICTED_SETS` 因此不再是判斷依據，只剩「已登記的受限項」這一個枚舉用途。

    ⚠ 2026-08-07 補：空字串 slug 曾經 `bool(slug) and ...` 短路成 False（=不受限，
    也就是放行）——這正是這個函式最不該犯的錯：fail-closed 精神在最基本的邊界
    情況上倒退成 fail-open。空 slug 不可能對應任何已登記項，理應恒受限。
    """
    return (not slug) or not inventory.is_released(kind, slug)


# ============================================================
#  角色判定（唯一權威在本文件；讀的資料庫欄位僅限 full_access 與 is_admin
#  這兩個各自只有一條受保護寫入路徑的旗標，見頂部 08-03 / 08-04 兩節）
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


def _flag(user, key) -> bool:
    """安全取整數旗標欄（sqlite3.Row / dict 皆可）。缺欄、None、非數值一律 False。

    與 _field() 分開是因為那個專治字串欄（會對非 str 回空串），拿來讀 0/1 會恆假。
    """
    if user is None:
        return False
    try:
        val = user[key]
    except (KeyError, IndexError, TypeError):
        return False
    try:
        return bool(int(val))
    except (TypeError, ValueError):
        return False


def has_content_grant(user) -> bool:
    """該帳號是否被管理員**逐一授予**了「看全部受限內容」的權限（users.full_access）。

    ⚠ 這是全站唯一讀 users.full_access 的地方。讀它是刻意的——寫入路徑只有
    `views_admin.toggle_access`（@admin_required），與 2026-08-01 那條匿名註冊
    寫入路徑不是同一回事，詳見本文件頂部的逐條對照。

    **不要**在這裏 or 上 is_admin()：站務判斷與內容判斷要能分開看，
    合流只發生在 has_restricted_access() 那一處。
    """
    return _flag(user, "full_access")


def _identities(user) -> set:
    """該用戶用來比對名單的身份串（username / email，已小寫去空）。
    admin 白名單與 worker 專案名單都用它，兩處認人的規則因此必然一致。"""
    return {_field(user, "username"), _field(user, "email")} - {""}


def is_creator(user) -> bool:
    """唯一固定帳號，按 username 認。不可被任何人修改／降級／刪除。"""
    if user is None or not config.CREATOR_USERNAME:
        return False
    return _field(user, "username") == config.CREATOR_USERNAME


def is_env_admin(user) -> bool:
    """是否命中 KOSA_ADMINS 環境變量白名單（username 或 email 皆可）。

    單獨拆出來主要是給後台 UI 用：這種 admin 的資格「配置鎖定」在
    /opt/kosa/kosa.env，後台任免按鈕寫的是資料庫那一列、對 env 命中無效，
    UI 必須能區分顯示（badge「配置鎖定」＋不渲染按鈕），否則 creator 會以為
    按了按鈕就收回了權限。判斷合流仍只發生在 is_admin() 一處。
    """
    if user is None or not config.ADMIN_WHITELIST:
        return False
    return bool(_identities(user) & config.ADMIN_WHITELIST)


def is_db_admin(user) -> bool:
    """是否為資料庫任命的 admin（users.is_admin＝1）。

    ⚠ 這是全站唯一讀 users.is_admin 的地方（與 has_content_grant 之於
    full_access 同一格局）。2026-08-04 起讀它是**刻意**的：唯一寫入路徑是
    `views_admin.toggle_admin`（@creator_required），且 db.migrate() v2 已把
    歷史髒數據一次性清零——完整安全論證見本文件頂部同日一節。
    """
    return _flag(user, "is_admin")


def is_admin(user) -> bool:
    """creator ∪ KOSA_ADMINS 白名單 ∪ 資料庫任命（users.is_admin）。

    ⚠ 2026-08-01～08-04 之間這裏刻意**不**看 users.is_admin 欄位；08-04 起
    恢復讀取——不是舊 bug 復發，該列如今只有一條 @creator_required 的寫入
    路徑（歷史髒數據已由 migrate v2 清零），與當年「匿名註冊直接寫 1」
    是兩回事。逐條對照見本文件頂部 2026-08-04 一節。
    """
    if user is None:
        return False
    return is_creator(user) or is_env_admin(user) or is_db_admin(user)


def agent_allowed(user) -> bool:
    """能否使用 local:<tool> 本機橋接（Mac worker 執行 codex／claude／agy）——
    260811 T3.8 新增，取代 app/engines.py::engine_spec_ok() 原本寫死的
    `is_creator(user)` 呼叫。

    純粹的開放**機制**，不是這一輪要做的開放**決策**：`KOSA_AGENT_ACCESS`
    未設時（`config.AGENT_ACCESS_MODE` 預設值 `"creator"`）這個函式回傳的
    值，對任何 user 都逐字節等於原本的 `is_creator(user)`——這是刻意驗證過
    的性質（見 `tests/test_agent_access_rollout.py`），因為這個函式接手的
    是一個原本直接把 `is_creator` 燒進 `engine_spec_ok()` 的地方，換掉那一
    行呼叫不該連帶換掉今天的實際存取範圍。

    三種模式（`config.AGENT_ACCESS_MODE`，由 `KOSA_AGENT_ACCESS` 決定）：
      "creator" → 只有 creator。
      "list"    → creator ∪ `config.AGENT_USER_WHITELIST`
                  （`KOSA_AGENT_USERS`，同 `KOSA_ADMINS` 的解析規則）。
      "all"     → 任何登入使用者。
      其他未知值 → 一律當成 "creator"（fail-closed——存取門檻這種安全相關
                  判斷，遇到看不懂的設定值該收緊不該放寬）。

    creator 在三種模式下都恆為 True，且判斷順序上**先**判 is_creator()、
    不看 AGENT_ACCESS_MODE 是什麼——同 `is_admin()` 對 creator 的既有先例
    （creator 不依賴任何白名單或模式配置，見本檔案 `is_admin()` 對這一點
    的討論）：即使 `KOSA_AGENT_USERS` 被誤清空或 `KOSA_AGENT_ACCESS` 被設成
    不支援的值，creator 本人也不該被鎖在自己開的功能外面。

    ⚠ 這裡刻意**不**呼叫 `is_admin(user)`——被 `KOSA_ADMINS` 或
    `users.is_admin` 認定的一般 admin，在 "creator" 模式下**不能**用
    local:<tool>，這是延續 T3.4 之前 `engine_spec_ok()` 原本只認
    `is_creator()`（不是 `is_admin()`）的既有邊界：本機橋接燒的是站長個人
    的訂閱額度／本機算力，不是任何一種 admin 都能動用的站務資源，這條線
    T3.8 不打算鬆動，見 app/engines.py engine_spec_ok() 的既有 docstring。"""
    if user is None:
        return False
    if is_creator(user):
        return True
    mode = config.AGENT_ACCESS_MODE
    if mode == "all":
        return True
    if mode == "list":
        return bool(_identities(user) & config.AGENT_USER_WHITELIST)
    return False  # mode == "creator"（含任何未知值，fail-closed）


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
    """能否看受限（在版權）內容＝admin 層以上 **或** 被逐一授予內容權限。

    這是**全站唯一**的受限內容判斷函式：路由守衛、列表過濾、詞典釋義過濾、
    模板導航、將來的 /reports 全都走它，不要另寫第二個。

    ⚠ 2026-08-03：加上 `or has_content_grant(user)`。這是「內容」判斷，**不是**
    站務判斷——`_admin_gate`（/admin、/reports/content）仍然只認 is_admin()，
    別把這一行複製過去。理由與安全論證見本文件頂部。
    同日稍晚，/refs 從 `_admin_gate` 改掛 `restricted_content_only`，即改由本函式
    判斷——那是內容不是站務，這一改正是上面那條分野的第一次實際應用。

    非請求上下文（構建腳本離線調用 content.py）不過濾——那裏沒有請求也沒有讀者，
    過濾只會讓腳本靜默丟數據。網頁請求恒有上下文，故不影響線上判斷。
    """
    if user is None:
        if not has_request_context():
            return True
        user = current_user()
    return is_admin(user) or has_content_grant(user)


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


def blocked_slugs(kind, user=None, universe=None) -> frozenset:
    """該用戶**看不到**的 slug 集合（admin 為空集；worker 已扣掉自己專案的）。

    給需要「一次拿一整份黑名單」的調用方用（Reader 的 dict.sqlite 釋義過濾），
    語義與 can_view_item 完全一致——它就是逐項調 can_view_item 算出來的。

    ⚠ `universe`（2026-08-07 新增，配合極性反轉）：**實際存在的全部 slug**。
    起始池 RESTRICTED_SETS 只裝「清冊裏寫着受限」的那些，反轉後它不再等於真實受限
    集——一本沒登記進 inventory.py 的詞典現在也該擋，卻不會出現在起始池裏，於是
    這份黑名單漏掉它，而 sanskrit._glosses 的兜底分支正是靠「不在黑名單裏」放行的。
    所以凡是拿本函式當黑名單用的調用方，都要把自己那一側的全集餵進來
    （Reader ＝ dict.sqlite 裏實際有的 dict id，見 views_main._blocked_dicts）。
    黑名單天生要求枚舉全集，這是不餵不行的——白名單式的調用方（列表頁）
    則不必用本函式，直接逐項 can_view_item 即可。
    """
    pool = set(RESTRICTED_SETS.get(kind, frozenset()))
    if universe:
        pool |= set(universe)
    return frozenset(s for s in pool if not can_view_item(s, kind, user))


# ============================================================
#  裝飾器（/admin 現用；將來 /reports 直接複用同一個）
# ============================================================

def _admin_gate(view, anon_404):
    """admin 判定的共用實現。兩個裝飾器只差「匿名訪客怎麼辦」。

    ⚠ worker **不**從這裏放行，這是刻意的：專案分權開放的是「幾項受限內容」，
    不是站務能力。/admin、/reports/content 對 worker 與 student 一樣 404。
    要給誰站務權限只有 KOSA_ADMINS 一條路，別在這裏加 `or is_worker(user)`。

    ⚠ 2026-08-03 同理：`full_access` 授權的帳號（has_content_grant）也**不**從這裏
    放行。那個旗標買的是內容視野，不是後台鑰匙；整套設計就靠這一條分野成立——
    在這裏加 `or has_content_grant(user)` 會讓「給老師看書」變成「給老師改帳號」。"""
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
    """admin 層專屬**受版權管制**的路由（目前：內容狀態報表 /reports/content）。

    與 admin_required 的唯一區別：匿名訪客也吃 404，不跳登錄頁。

    為什麼要分兩個：跳登錄頁等於回答「這條路徑是存在的，只是你沒登錄」。
    對站務頁（/admin）無所謂——誰都知道網站有後台；但對在版權材料，
    連存在性都不該泄露，這與 access.enforce_restricted_item() 選 404 而非 403
    是同一條理由。判斷邏輯仍是唯一的 is_admin()，沒有第二套身份系統。

    ⚠ 2026-08-03 晚：/refs 已從這個裝飾器改掛下面的 `restricted_content_only`。
    /reports/content 留在這裏是刻意的——它是**站務報表**（列出全站鎖了哪些東西、
    依據是什麼），不是內容本身；被授權看書的老師沒有理由看到站點的鎖定台賬。
    """
    return _admin_gate(view, anon_404=True)


def restricted_content_only(view):
    """整個板塊本身即在版權**內容**的路由（目前：0 條，260807 晚 /refs 改走書級判斷後
    閒置，機制保留給未來真正整塊在版權、無 slug 可逐項判斷的新板塊）。
    判斷＝has_restricted_access()。

    與 `admin_only` 只差一處，而那一處正是本裝飾器存在的理由：`admin_only` 寫死
    `is_admin()`，會把後台按下「給完整」的老師一併擋在門外——而那個旗標的全部
    意義就是「這個人可以看在版權內容」。掛 admin_only 會讓「授權老師」這件事
    對這類板塊失效。

    反向也要守住：**不要**把這個裝飾器掛到 /admin 或 /reports/content 上。
    「內容判斷用 has_restricted_access、站務判斷用 is_admin」是這整套設計唯一的
    分界線（見 `_admin_gate` 的警告），掛錯裝飾器等於把分界線抹掉。

    ⚠ /refs 的歷史沿革：2026-08-03 晚起曾掛本裝飾器整塊鎖死十本參考書，理由是
    「檢索一次跨十本書返回片段，沒有單一 slug 可逐項判斷」。260807 重新核對
    inventory.REFS_BOOKS 發現十本裏其實四本本身已公有領域，前提不成立，改在
    views_refs.py 內部逐本過濾（`_visible_books()`），三條路由現改掛
    `auth.login_required`。見 views_refs.py 頂部與 80_reports/260807c/d。

    匿名一律 404（不跳登錄頁），與 `admin_only` 同一理由：連存在性都不泄露。
    這裏顯式判 `user is None`，不依賴 `has_restricted_access(None)` 的回退——
    那個函式在**無請求上下文**時對 None 回 True（那是給離線構建腳本的語義）。
    視圖裏永遠有上下文、跑不到那條分支，但安全判斷不該建立在「跑不到」上。
    """
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("user")
        if user is None or not has_restricted_access(user):
            abort(404)
        return view(*args, **kwargs)
    return wrapped


def creator_required(view):
    """creator 專屬路由。2026-08-04 起第一個使用者：views_admin.toggle_admin
    （「誰是 admin」的任免權——這正是當初預留本裝飾器時設想的用途）。

    匿名 → 跳登錄頁（與 admin_required 同理：creator 會話過期還能登回來）；
    已登錄但非 creator（**含 admin**）→ 404。admin 吃 404 是刻意的：
    任免 admin 的權力只在 creator 手裏，見頂部 2026-08-04 一節第②條。"""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("user")
        if user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not is_creator(user):
            abort(404)
        return view(*args, **kwargs)
    return wrapped
