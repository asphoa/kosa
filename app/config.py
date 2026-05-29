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

# 站點標識
SITE_TITLE = os.environ.get("CORPUS_SITE_TITLE", "Sanskrit Corpus")
SITE_SUBTITLE = "वाणी · 梵典語料庫"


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
