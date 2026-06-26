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

# 站點標識
SITE_TITLE = os.environ.get("CORPUS_SITE_TITLE", "Sanskrit Corpus")
SITE_SUBTITLE = "वाणी · 梵典語料庫"

# 署名 / 版權 / 許可（頁腳、致謝頁、作者元數據共用）
SITE_AUTHOR = os.environ.get("CORPUS_AUTHOR", "Khan")
SITE_YEAR = os.environ.get("CORPUS_YEAR", "2026")
SITE_URL = os.environ.get("CORPUS_URL", "https://corpus.asphodelus.me")
SITE_LICENSE = "CC BY-NC-SA 4.0"
SITE_LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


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
