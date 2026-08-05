# -*- coding: utf-8 -*-
"""/ai-demo 翻譯（MITRA）／朗讀（Vāgdhenu）快取層。

260803 補：功能上線當天每次點擊都重新呼叫 Modal GPU（花錢+每次都要等冷啟動/生成延遲），
即使同一句五分鐘前才生成過。這裡加一層「先查快取，沒有才打 Modal，打完立刻存」。

⚠ 刻意不寫進 app/db.py 共用的 kosa.db／不改 app/db.py 的 SCHEMA：
同一時段另一個 session 正在改 db.py（訊息功能，見 git status，尚未 commit），
兩邊都改同一個檔案的 SCHEMA 字串太容易互相踩。這裡開一個獨立小 SQLite
（data/ai_cache.db，同樣被 deploy/sync.sh 的 --exclude '/data/' 排除，
不隨代碼同步，只活在伺服器本機，行為和 kosa.db 完全一致）。

存儲設計依內容形態分兩種（不是同一個表硬套兩種形狀）：
  - 翻譯是短文字 → 直接進 SQLite 一欄文字。
  - 音頻是二進位、體積大 → 收到後把解碼出的 WAV 落盤成真正的檔案
    （static/reader/audio_cache/<book>/<i>_<hash>.wav），DB 只存路徑+metadata；
    之後一律回一個 /static/... URL 給前端用 <audio src>，不再用 base64 塞回 JSON
    （瀏覽器原生可快取，也不會把回應體積灌大）。

鍵 = (book_id, sentence_i, engine)；另外存一份 text_hash——如果哪天書的內容修訂過，
同一個 (book, i, engine) 但輸入正文變了，查表時 hash 對不上會被當成未命中，自動重新生成，
不需要额外一套「手動失效」的機制。

260804 補：新增 engine 欄位（原本只有 MITRA 一種翻譯，PRIMARY KEY 是 (book_id, sent_i)）。
起因是要加 Typhoon 英→泰第二段翻譯——同一句要能同時存 MITRA 的英譯跟 Typhoon 的泰譯，
不能共用同一個 key 互相覆蓋。engine 預設值 'mitra_en' 用來相容舊資料；get_conn() 裡
的 _migrate() 會把舊表（沒有 engine 欄位）就地搬遷成新結構，不需要手動介入。
"""
import hashlib
import sqlite3
import time
from pathlib import Path

from . import config

_APP_ROOT = Path(__file__).resolve().parent.parent
# 用 config.DB_PATH.parent（同 db.py 的寫法），不用 _APP_ROOT/"data"：
# 生產環境 app/ 目錄整個唯讀（systemd ProtectSystem=strict，只開放
# ReadWritePaths=/opt/kosa/appdata），寫死 app/data 會在 sqlite3.connect()
# 時炸 "unable to open database file"（260804 發現：/ai-demo 三個端點全部
# 500，這裡就是根因——與同日的 corpus→kosa 改名無關，是 260803 這個
# 功能剛加時就沒套用 db.py 已經踩過的這個坑）。
DATA_DIR = config.DB_PATH.parent
DB_PATH = DATA_DIR / "ai_cache.db"
READER_DIR = _APP_ROOT / "static" / "reader"
AUDIO_DIR = READER_DIR / "audio_cache"

SCHEMA = """
CREATE TABLE IF NOT EXISTS translate_cache (
    book_id      TEXT NOT NULL,
    sent_i       INTEGER NOT NULL,
    engine       TEXT NOT NULL DEFAULT 'mitra_en',
    text_hash    TEXT NOT NULL,
    translation  TEXT NOT NULL,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    PRIMARY KEY (book_id, sent_i, engine)
);
CREATE TABLE IF NOT EXISTS audio_cache (
    book_id      TEXT NOT NULL,
    sent_i       INTEGER NOT NULL,
    text_hash    TEXT NOT NULL,
    audio_path   TEXT NOT NULL,   -- static/reader/ 之下的相對路徑
    sample_rate  INTEGER,
    duration_sec REAL,
    meter_used   TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    PRIMARY KEY (book_id, sent_i)
);
"""


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _safe_book_id(book_id: str) -> str:
    return "".join(c if (c.isalnum() or c in "-_") else "_" for c in book_id)[:80] or "book"


def _migrate(conn: sqlite3.Connection) -> None:
    """舊版 translate_cache 沒有 engine 欄位（PK 只有 book_id+sent_i）——就地搬遷成
    新結構，全部標成 engine='mitra_en'（舊資料本來就全是 MITRA 翻的）。全新資料庫
    （表還不存在）或已是新結構的資料庫，這裡直接跳過，交給下面的 SCHEMA 建表。"""
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "translate_cache" not in tables:
        return
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(translate_cache)")}
    if "engine" in cols:
        return
    conn.executescript("""
        ALTER TABLE translate_cache RENAME TO translate_cache_v1;
        CREATE TABLE translate_cache (
            book_id      TEXT NOT NULL,
            sent_i       INTEGER NOT NULL,
            engine       TEXT NOT NULL DEFAULT 'mitra_en',
            text_hash    TEXT NOT NULL,
            translation  TEXT NOT NULL,
            created_at   REAL NOT NULL,
            updated_at   REAL NOT NULL,
            PRIMARY KEY (book_id, sent_i, engine)
        );
        INSERT INTO translate_cache (book_id, sent_i, engine, text_hash, translation, created_at, updated_at)
            SELECT book_id, sent_i, 'mitra_en', text_hash, translation, created_at, updated_at
            FROM translate_cache_v1;
        DROP TABLE translate_cache_v1;
    """)
    conn.commit()


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _migrate(conn)
    conn.executescript(SCHEMA)
    return conn


# ---- 翻譯（MITRA 英譯 engine='mitra_en' ／ Typhoon 泰譯 engine='typhoon_th'）----

def get_translation(book_id: str, sent_i: int, text: str, engine: str = "mitra_en"):
    """命中回傳譯文字串；未命中或輸入原文已變（hash 對不上）回傳 None。"""
    h = _hash(text)
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT translation, text_hash FROM translate_cache WHERE book_id=? AND sent_i=? AND engine=?",
            (book_id, sent_i, engine),
        ).fetchone()
    finally:
        conn.close()
    if row and row["text_hash"] == h:
        return row["translation"]
    return None


def put_translation(book_id: str, sent_i: int, text: str, translation: str, engine: str = "mitra_en") -> None:
    h = _hash(text)
    now = time.time()
    conn = get_conn()
    try:
        conn.execute(
            """INSERT INTO translate_cache (book_id, sent_i, engine, text_hash, translation, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(book_id, sent_i, engine) DO UPDATE SET
                 text_hash=excluded.text_hash,
                 translation=excluded.translation,
                 updated_at=excluded.updated_at""",
            (book_id, sent_i, engine, h, translation, now, now),
        )
        conn.commit()
    finally:
        conn.close()


# ---- 朗讀（Vāgdhenu）----

def get_audio(book_id: str, sent_i: int, text: str):
    """命中且對應 WAV 檔仍在磁碟上才回傳 dict（含 audio_path 等欄位）；否則 None。"""
    h = _hash(text)
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM audio_cache WHERE book_id=? AND sent_i=?",
            (book_id, sent_i),
        ).fetchone()
    finally:
        conn.close()
    if not row or row["text_hash"] != h:
        return None
    if not (READER_DIR / row["audio_path"]).exists():
        return None
    return dict(row)


def put_audio(book_id: str, sent_i: int, text: str, wav_bytes: bytes,
              sample_rate=None, duration_sec=None, meter_used=None) -> str:
    """WAV 落盤（覆蓋舊檔，順帶清掉路徑不同的舊檔避免堆積），寫入/更新 metadata 列，
    回傳相對 static/reader/ 的路徑（給呼叫端拼 /static/reader/<path> URL 用）。"""
    h = _hash(text)
    safe_book = _safe_book_id(book_id)
    d = AUDIO_DIR / safe_book
    d.mkdir(parents=True, exist_ok=True)
    fname = f"{sent_i}_{h}.wav"
    rel_path = f"audio_cache/{safe_book}/{fname}"
    now = time.time()

    conn = get_conn()
    try:
        old = conn.execute(
            "SELECT audio_path FROM audio_cache WHERE book_id=? AND sent_i=?",
            (book_id, sent_i),
        ).fetchone()
        (d / fname).write_bytes(wav_bytes)
        if old and old["audio_path"] != rel_path:
            old_f = READER_DIR / old["audio_path"]
            try:
                if old_f.exists():
                    old_f.unlink()
            except OSError:
                pass
        conn.execute(
            """INSERT INTO audio_cache (book_id, sent_i, text_hash, audio_path, sample_rate,
                 duration_sec, meter_used, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(book_id, sent_i) DO UPDATE SET
                 text_hash=excluded.text_hash,
                 audio_path=excluded.audio_path,
                 sample_rate=excluded.sample_rate,
                 duration_sec=excluded.duration_sec,
                 meter_used=excluded.meter_used,
                 updated_at=excluded.updated_at""",
            (book_id, sent_i, h, rel_path, sample_rate, duration_sec, meter_used, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return rel_path
