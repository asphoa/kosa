"""全局配置。所有可變項都能用環境變量覆蓋，方便本地 / VPS 切換。"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # corpus-site/
DATA_DIR = BASE_DIR / "data"
CONTENT_DIR = BASE_DIR / "content"

# OCR 成品所在目錄。本地指向 ~/Claude/ocr/06_completed；
# VPS 上由 sync 腳本同步後用 CORPUS_CONTENT_ROOT 覆蓋。
CONTENT_ROOT = Path(
    os.environ.get("CORPUS_CONTENT_ROOT", str(Path.home() / "Claude/ocr/06_completed"))
)

DB_PATH = Path(os.environ.get("CORPUS_DB", str(DATA_DIR / "corpus.db")))
PROJECT_JSON = CONTENT_DIR / "project.json"
ABOUT_DIR = CONTENT_DIR / "about"   # 對外理念/方法五篇（zh 為 .md，en/th 為 .en.md/.th.md）
CAPSULE_DIR = CONTENT_DIR / "capsule"   # 膠囊庫教材（三語，每 doc <slug>.{md,en.md,th.md}）

# 泰-梵借詞表（隨 content/ 同步）
LOANWORDS_CSV = Path(
    os.environ.get("CORPUS_LOANWORDS_CSV",
                   str(CONTENT_DIR / "datasets" / "thai_sanskrit_loanwords.csv"))
)

# MDX 詞典目錄。本地指向 ~/Claude/Dictionaries/mdx；VPS 上由 CORPUS_DICT_ROOT 覆蓋。
DICT_ROOT = Path(
    os.environ.get("CORPUS_DICT_ROOT", str(Path.home() / "Claude/Dictionaries/mdx"))
)

# 字體源目錄（MDX 打包時用的那份，每個 dict 的 _mdd_resources 內容相同，取其中一份）。
FONT_ROOT = Path(
    os.environ.get("CORPUS_FONT_ROOT",
        str(Path.home() / "Claude/Dictionaries/mdx_source/abhidhanacintamani/_mdd_resources"))
)

# MDX 源碼目錄（每個子目錄包含 source.txt 和 _mdd_resources/）。
DICT_SOURCE_ROOT = Path(
    os.environ.get("CORPUS_DICT_SOURCE_ROOT",
        str(Path.home() / "Claude/Dictionaries/mdx_source"))
)

# Reader 用的兩個只讀 SQLite 庫。
# heritage_grammar：屈折形→詞幹的變格/變位表（Heritage 平台 batch_extract.py 產出）。
HERITAGE_GRAMMAR_DB = Path(
    os.environ.get("CORPUS_HERITAGE_DB",
        str(Path.home() / "Claude/Heritage_Platform/output/heritage_grammar.sqlite"))
)
# dict.sqlite：149 萬條目、47 本詞典的統一全文庫（canonical_key 爲 IAST）。
DICT_SQLITE = Path(
    os.environ.get("CORPUS_DICT_SQLITE",
        str(Path.home() / "Claude/Dictionaries/data/dict.sqlite"))
)
# 詞根引用統一擴鍵表（零級→guṇa 單向）：{零級 IAST: [guṇa 詞頭 IAST,…]}，
# 使查零級根 kṛ 時亦命中德系詞典的 guṇa 詞頭 kar。缺失則不擴（graceful）。
# 隨代碼同步:放 app/ 下(BASE_DIR/app);源在 Dictionaries/concordance/,由 gen 腳本複製過來。
ROOT_EXPANSION = Path(
    os.environ.get("CORPUS_ROOT_EXPANSION",
        str(BASE_DIR / "app" / "reader_expansion.json"))
)

# 註冊模式：默認要求「班級邀請碼」自助註冊（每班一碼，可多次兌換、可設過期、帶班級標籤）。
# 設環境變量 CORPUS_OPEN_REG=1 則切回完全開放註冊（無需碼，僅蜜罐 + 每 IP 限流防濫用）。
OPEN_REGISTRATION = bool(os.environ.get("CORPUS_OPEN_REG"))

# 內容分級（板塊白名單）總開關：**默認關**——所有登錄用戶（含無邀請碼者）看到全部，
# 學生賬號與管理員所見相同。分級基建（full_access 列、section_visibility 表、/admin 面板）
# 全部保留待用；日後要按版權/班級收緊，設 CORPUS_CONTENT_GATING=1 即啓用。
CONTENT_GATING = bool(os.environ.get("CORPUS_CONTENT_GATING"))

# 站點標識
SITE_TITLE = os.environ.get("CORPUS_SITE_TITLE", "Sanskrit Corpus")
SITE_SUBTITLE = "वाणी · 梵典語料庫"

# 署名 / 版權 / 許可（頁腳、致謝頁、作者元數據共用）
SITE_AUTHOR = os.environ.get("CORPUS_AUTHOR", "Khan")
SITE_YEAR = os.environ.get("CORPUS_YEAR", "2026")
SITE_URL = os.environ.get("CORPUS_URL", "https://kosa.asphodelus.me")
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
    env = os.environ.get("CORPUS_SECRET_KEY")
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
