"""全局配置。所有可變項都能用環境變量覆蓋，方便本地 / VPS 切換。"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # kosa-site/
DATA_DIR = BASE_DIR / "data"
CONTENT_DIR = BASE_DIR / "content"

# OCR 成品所在目錄。本地指向 ~/Claude/ocr/06_completed；
# VPS 上由 sync 腳本同步後用 KOSA_CONTENT_ROOT 覆蓋。
CONTENT_ROOT = Path(
    os.environ.get("KOSA_CONTENT_ROOT", str(Path.home() / "Claude/ocr/06_completed"))
)
FACSIMILE_ROOT = Path(
    os.environ.get("KOSA_FACSIMILE_ROOT", str(Path.home() / "Claude/ocr/07_facsimile"))
)

DB_PATH = Path(os.environ.get("KOSA_DB", str(DATA_DIR / "kosa.db")))
PROJECT_JSON = CONTENT_DIR / "project.json"
ABOUT_DIR = CONTENT_DIR / "about"   # 對外理念/方法五篇（zh 為 .md，hans/en/th 為 .hans.md/.en.md/.th.md）
CAPSULE_DIR = CONTENT_DIR / "capsule"   # 膠囊庫教材（三語，每 doc <slug>.{md,en.md,th.md}）

# 泰-梵借詞表（隨 content/ 同步）
LOANWORDS_CSV = Path(
    os.environ.get("KOSA_LOANWORDS_CSV",
                   str(CONTENT_DIR / "datasets" / "thai_sanskrit_loanwords.csv"))
)

# MDX 詞典目錄。本地指向 ~/Claude/Dictionaries/mdx；VPS 上由 KOSA_DICT_ROOT 覆蓋。
DICT_ROOT = Path(
    os.environ.get("KOSA_DICT_ROOT", str(Path.home() / "Claude/Dictionaries/mdx"))
)

# 字體源目錄（MDX 打包時用的那份，每個 dict 的 _mdd_resources 內容相同，取其中一份）。
FONT_ROOT = Path(
    os.environ.get("KOSA_FONT_ROOT",
        str(Path.home() / "Claude/Dictionaries/mdx_source/abhidhanacintamani/_mdd_resources"))
)

# MDX 源碼目錄（每個子目錄包含 source.txt 和 _mdd_resources/）。
DICT_SOURCE_ROOT = Path(
    os.environ.get("KOSA_DICT_SOURCE_ROOT",
        str(Path.home() / "Claude/Dictionaries/mdx_source"))
)

# Reader 用的兩個只讀 SQLite 庫。
# heritage_grammar：屈折形→詞幹的變格/變位表（Heritage 平台 batch_extract.py 產出）。
HERITAGE_GRAMMAR_DB = Path(
    os.environ.get("KOSA_HERITAGE_DB",
        str(Path.home() / "Claude/Heritage_Platform/output/heritage_grammar.sqlite"))
)
# dict.sqlite：149 萬條目、47 本詞典的統一全文庫（canonical_key 爲 IAST）。
DICT_SQLITE = Path(
    os.environ.get("KOSA_DICT_SQLITE",
        str(Path.home() / "Claude/Dictionaries/data/dict.sqlite"))
)
# Vidyut（ambuda-org，Rust 梵語 NLP 工具）語言資料目錄，`vidyut.download_data()` 產出。
# 260802 引入，跟 Heritage.py 並存（不是替代）——cheda/chandas 官方標「experimental」，
# 見 [[reference_vidyut_vs_heritage]]。
VIDYUT_DATA_DIR = Path(
    os.environ.get("KOSA_VIDYUT_DATA",
        str(Path.home() / "Claude/.cache/vidyut-data"))
)
# 詞根引用統一擴鍵表（零級→guṇa 單向）：{零級 IAST: [guṇa 詞頭 IAST,…]}，
# 使查零級根 kṛ 時亦命中德系詞典的 guṇa 詞頭 kar。缺失則不擴（graceful）。
# 隨代碼同步:放 app/ 下(BASE_DIR/app);源在 Dictionaries/concordance/,由 gen 腳本複製過來。
ROOT_EXPANSION = Path(
    os.environ.get("KOSA_ROOT_EXPANSION",
        str(BASE_DIR / "app" / "reader_expansion.json"))
)

# 註冊模式：默認要求「班級邀請碼」自助註冊（每班一碼，可多次兌換、可設過期、帶班級標籤）。
# 設環境變量 KOSA_OPEN_REG=1 則切回完全開放註冊（無需碼，僅蜜罐 + 每 IP 限流防濫用）。
OPEN_REGISTRATION = bool(os.environ.get("KOSA_OPEN_REG"))

# ============================================================
#  存取控制（四層角色：creator / admin / worker / student）
#  權威實現在 app/roles.py；那裏有 2026-08-01 漏洞的來龍去脈，改之前先讀。
# ============================================================

# creator：唯一固定帳號，擁有 admin 全部權限＋「誰是 admin」的任免權，
# 且任何人（含 admin）都不能修改／停用／刪除它——防鎖死的安全閥。
CREATOR_USERNAME = (os.environ.get("KOSA_CREATOR") or "asphodelus").strip().lower()


def _parse_admins(raw: str) -> frozenset:
    """KOSA_ADMINS：逗號分隔的 username 或 email，大小寫不敏感、忽略空項。"""
    return frozenset(p.strip().lower() for p in (raw or "").split(",") if p.strip())


# ─── local:<tool> 橋接存取門檻（KOSA_AGENT_ACCESS），260811 T3.8 ──────────
# 純粹的開放**機制**——今天的預設行為（未設此變量）逐字節等同「只有
# creator 能用 local:<tool>」，這是 app/engines.py::engine_spec_ok() 在
# T3.4 之前就有的寫死行為。這裡只是把它從「寫死 is_creator()」改成「可由
# 環境變量配置的三檔」，讓將來若要開放給更多使用者，只需要改一個環境變量、
# 不需要再回頭改程式碼——**是否真的要開放是一個獨立、尚未拍板的產品決策**，
# 這一輪不動這件事，見 app/roles.py::agent_allowed() 的完整說明。
#
#   creator（預設，未設此變量時的行為）→ 只有 creator。
#   list                              → creator ∪ KOSA_AGENT_USERS 白名單。
#   all                               → 任何登入使用者。
#
# 未知值一律當成 creator（fail-closed）——見 roles.agent_allowed()。
AGENT_ACCESS_MODE = (os.environ.get("KOSA_AGENT_ACCESS") or "creator").strip().lower()

# KOSA_AGENT_USERS：逗號分隔的 username 或 email，大小寫不敏感——解析邏輯
# 直接複用 _parse_admins()（下面 KOSA_ADMINS 用的那個），不新寫一份：兩者
# 語法承諾相同（逗號分隔、大小寫不敏感、忽略空段），沒有理由分岔成兩份
# 幾乎一樣又可能各自漂移的解析器。
AGENT_USER_WHITELIST = _parse_admins(os.environ.get("KOSA_AGENT_USERS", ""))


# admin 白名單。**目前刻意為空**——導師、投資方都還沒註冊帳號。
# 加人＝改 /opt/kosa/kosa.env 的 KOSA_ADMINS，然後 systemctl restart kosa-site。
# ⚠ 絕不要改成「讀資料庫裏某個旗標」：那正是 2026-08-01 漏洞的形狀（註冊流程
#   對每個自助註冊者寫死 full_access=1）。**站務**權限按需從本配置計算，不落庫。
# 註：2026-08-03 起 users.full_access 重新生效，但它只授**內容**可見性、且只能由
#   後台 @admin_required 的路由寫。這條「admin 不落庫」的鐵律未鬆動，
#   兩者的分野與安全論證見 app/roles.py 頂部。
ADMIN_WHITELIST = _parse_admins(os.environ.get("KOSA_ADMINS", ""))


# ─── worker（工作人員）專案分權，2026-08-01 第四輪 ────────────────────────
# 需求：請人幫忙校特定專案（例：核泰語詞源準確性）時，得讓他看到**那個專案涉及的
# 那幾項受限內容**，但不能因此看到全部受限內容，也不該拿到 admin 的站務能力。
# 所以 worker 不是 admin 的子集，是**範圍受限**的一層：admin 是「全部受限內容」，
# worker 是「我專案標到的那幾項」，其餘一律與 student 同待遇（404）。
#
# 格式（一個變量放多個專案，專案之間 `|`，專案內 `專案id:成員,成員`）：
#
#     KOSA_PROJECTS="thai-etym:somchai,nid@example.com|kale:alice"
#
# - 專案 id：小寫、無空白，自取；要與 inventory.py 裏項目的 `projects=[…]` 對得上。
# - 成員：username **或** email，大小寫不敏感，逗號分隔。
# - 默認空 → 機制在位但不生效，一個人都不多看到任何東西。
#
# 加一個專案／加一個人＝改 /opt/kosa/kosa.env 的 KOSA_PROJECTS，
# 再 `systemctl restart kosa-site`；**要開放哪幾項**則是改 app/inventory.py
# 對應項目的 `projects=[...]`（那是內容側的事實，屬於代碼庫，不放環境變量）。
# 兩者取交集才可見——人在名單、且項目標了同一個 id。
#
# ⚠ 與 ADMIN_WHITELIST 同樣的鐵律：按需從配置計算，**不落庫**。不要新增
#   users 表欄位來記「誰是 worker」，那正是 2026-08-01 漏洞的形狀。
def _parse_projects(raw: str) -> dict:
    """`p1:a,b|p2:c` → {"p1": frozenset({"a","b"}), "p2": frozenset({"c"})}。

    容錯：忽略空段、缺冒號的段、成員為空的專案；重複的專案 id 合併成員
    （而非後者覆蓋前者——覆蓋會讓人以為加了成員其實把人擠掉了）。
    """
    out = {}
    for chunk in (raw or "").split("|"):
        chunk = chunk.strip()
        if not chunk or ":" not in chunk:
            continue
        pid, members = chunk.split(":", 1)
        pid = pid.strip().lower()
        who = frozenset(m.strip().lower() for m in members.split(",") if m.strip())
        if not pid or not who:
            continue
        out[pid] = out.get(pid, frozenset()) | who
    return out


PROJECT_MEMBERS = _parse_projects(os.environ.get("KOSA_PROJECTS", ""))

# ─── 兩層門控的分工，別搞混（這是上次踩坑的地方）────────────────────────
# ① **版權硬鎖（item 級，無開關、恒生效）**：roles.RESTRICTED_* 裏列名的
#    在版權詞典／整書，只有 creator+admin 能訪問，其餘一律 404。
#    它**不看** CONTENT_GATING，關掉下面那個開關也照樣攔——版權暴露不能靠一個
#    可能忘了設的環境變量。
# ② **板塊粗分級（section 級，可選）**：下面的 CONTENT_GATING 管的是 14 個
#    導航板塊（library / reader / srs …）的整體可見性，供將來按班級收緊用，
#    與版權無關。默認關＝所有登錄用戶看到全部板塊。
#    它與 ① 共用同一個權限判斷（roles.has_restricted_access），不是兩套並行的
#    身份系統；唯一區別是 ① 恒開、② 靠這個開關。
CONTENT_GATING = bool(os.environ.get("KOSA_CONTENT_GATING"))

# 站點標識
SITE_TITLE = os.environ.get("KOSA_SITE_TITLE", "Kosa")
# 副標題三語文案改放 app/i18n.py 的 site_subtitle key（260807 QA 發現這裡寫死中文，
# 全站不論語言都顯示中文副標題），此處不再保留常數，避免又被誰接回來繞過 i18n。

# 署名 / 版權 / 許可（頁腳、致謝頁、作者元數據共用）
SITE_AUTHOR = os.environ.get("KOSA_AUTHOR", "Khan")
SITE_YEAR = os.environ.get("KOSA_YEAR", "2026")
SITE_URL = os.environ.get("KOSA_URL", "https://kosa.asphodelus.me")
# ⚠ 許可範圍：SITE_LICENSE 只適用於本站的【原創部分】——網站代碼、OCR 校理文本、
# 教學膠囊、多語翻譯與編排。第三方材料（CDSL 詞典、DCS 語法分析、Héritage、MITRA、
# CBETA、Batchelor/BodhiSvara、字體等）各依其自身許可，不被此聲明重新許可；
# 逐項來源與許可見 /credits colophon。無權把他人版権作品併入本許可（尤其 BY-SA 源
# 如 MITRA-parallel / Wikimedia 筆順須隔離，見 260709 版権審計）。
SITE_LICENSE = "CC BY-NC-SA 4.0"          # 僅原創部分
SITE_LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
SITE_LICENSE_SCOPE_URL = "/credits"       # 第三方材料的逐項許可清單


def _load_secret_key() -> str:
    """從環境變量讀；沒有就在 data/ 下生成一個持久化的，避免每次重啓登錄失效。"""
    env = os.environ.get("KOSA_SECRET_KEY")
    if env:
        return env
    key_file = DATA_DIR / "secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    key_file.write_text(key)
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    return key


SECRET_KEY = _load_secret_key()


# ============================================================
#  kosa ⇄ Mac codex agent 橋接（純個人管理員專用，不對學生開放）
# ============================================================
# 260811 Phase 3 T3.2：單一共享的 KOSA_BRIDGE_TOKEN 已被 per-worker token 取代
# （見 app/agent_tasks.py 的 workers 表／app/views_bridge_workers.py／
# app/views_agent_bridge.py 的鑑權重寫）——worker 現在各自在 bridge.db 的
# workers 表裡有一把獨立的 bearer token，鑑權查的是 token 的 sha256 雜湊，
# 不再依賴這裡的單一環境變量。故 `KOSA_BRIDGE_TOKEN` 這個環境變量與這裡原本
# 讀它的那行代碼一起**退役**——留這段註解而不是悄悄刪掉，是因為
# `KOSA_BRIDGE_TOKEN` 這個名字在 deploy/RUNBOOK.md、Mac 端
# ~/Claude/scripts/kosa_agent_worker.env 等地方仍可能被人找到，要讓後來的人
# 一眼看懂它為什麼消失、消失去了哪裡（那兩處尚未在本輪一併更新，屬於部署
# 相關的收尾，不在本輪 T3.1/T3.2 的程式碼改動範圍內）。
#
# AGENT_ENABLED 過去身兼兩職：①「這個功能有沒有被配置」的旗標（沒設 token
# 就 fail closed，整條路徑連 UI 都不出現）；②橋接鑑權本身的一部分（沒 token
# 就恆拒絕）。per-worker token 模式下②不再需要它——沒有任何已註冊、未撤銷的
# worker 時，bridge.db 的 workers 表是空的，find_worker_by_token() 天然找不到
# 任何相符的行，鑑權本來就會全部 401；fail-closed 的性質現在活在「有沒有
# 已註冊且未撤銷的 worker」這個資料庫事實裡，不再需要一個獨立的環境變量來
# 代表它。①（local:codex 這個工具本身要不要對 creator 開放）現在恆真——
# 工具層的授權邊界仍然完整地在 app/engines.py::engine_spec_ok() 的
# is_creator() 檢查那裡，這裡從來就不是唯一的閘門，拿掉它不會讓任何原本被
# 擋住的請求通過。
#
# ⚠ 這是本輪一個值得標記的行為變化，不是純粹的重構：舊版下若忘了設
# KOSA_BRIDGE_TOKEN，local:codex 整條路徑（包括 UI 按鈕）對 creator 都不可見；
# 新版下 creator 恆能看到並嘗試建立 local:codex 任務，即使還沒註冊任何
# worker——建出來的任務會停在 pending，直到有 worker 上線領取。這不是一個
# 授權層面的退步（任務仍然只有已註冊、未撤銷的 worker 才能領取，且
# engine_spec_ok() 仍然把它鎖在 creator），只是把「這個功能配置好了嗎」的
# 訊號從一個環境變量搬到了「worker 狀態」那個既有的 UI 區塊裡。
AGENT_ENABLED = True
