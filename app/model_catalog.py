# -*- coding: utf-8 -*-
"""OpenRouter 模型目錄快取——「用戶自帶 API 金鑰」功能的資料底層。

設計依據：Obsidian `000_Claude/40_網站與平台/260804c-多模型接入架構審核.md` §1.3。
用戶要求的「定時同步」+「定價不寫死」，這裡用「過期即背景刷新」（stale-while-
revalidate，TTL 6 小時）實現——不另建 systemd timer：多一個定時零件就多一種
靜默失敗的方式（260804 剛發現 restic 備份 8/1 起靜默沒在跑，是活生生的教訓）。
SWR 把「同步」和「失敗降級」合併成同一套機制的默認行為：任何請求發現快取超過
6 小時沒更新，立刻先回舊資料，同時背景起一個執行緒去刷新；刷新失敗就繼續用
舊資料，不阻斷任何功能，只在超過 48 小時未更新時由呼叫端決定要不要在介面提示。

跟 ai_cache.py 同一個先例：獨立小庫 data/model_catalog.db，不塞進 kosa.db 或
ai_cache.db（純快取語義，可隨時整庫刪除重建，鍵型也跟其他庫無關）。
"""
import http.client
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config

DATA_DIR = config.DB_PATH.parent
DB_PATH = DATA_DIR / "model_catalog.db"

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
TTL_SECONDS = 6 * 3600
STALE_WARN_SECONDS = 48 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS models (
    id                TEXT PRIMARY KEY,   -- 'anthropic/claude-sonnet-5'
    name              TEXT,
    context_length    INTEGER,
    prompt_price      REAL,               -- USD per token（非每百萬）
    completion_price  REAL,
    modality          TEXT,
    is_free           INTEGER,
    raw               TEXT,               -- 該條完整原始 JSON，備用
    updated_at        REAL
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

_refresh_lock = threading.Lock()
_refreshing = False


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    return conn


def _meta_get(conn, k, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row["v"] if row else default


def _meta_set(conn, k, v) -> None:
    conn.execute(
        "INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
        (k, v),
    )


def _fetch_and_store() -> bool:
    """實際打 OpenRouter API。成功才整批覆寫 models 表；失敗只記錯誤、保留舊資料
    （SWR 的降級不是「刪掉重來」，是「這次不算數」）。"""
    req = urllib.request.Request(
        OPENROUTER_MODELS_URL, headers={"User-Agent": "kosa-site/1.0"}, method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, OSError,
            http.client.HTTPException) as e:
        # http.client.HTTPException（含 IncompleteRead）不是 OSError 的子類，
        # 之前漏接過一次：本機沙箱環境對這個 72KB+ 的回應偶有截斷，讓例外冒出
        # 這一層，把整個 prepare_translate 請求也拖垮。生產環境沒有這層沙箱，
        # 但無論如何，外部 API 的網路異常本來就該在這裡兜底，不該讓呼叫端崩潰。
        conn = get_conn()
        try:
            _meta_set(conn, "last_error", f"{type(e).__name__}: {e}")
            _meta_set(conn, "last_error_at", str(time.time()))
            conn.commit()
        finally:
            conn.close()
        return False

    items = data.get("data") or []
    now = time.time()
    conn = get_conn()
    try:
        conn.execute("DELETE FROM models")
        for m in items:
            mid = m.get("id")
            if not mid:
                continue
            pricing = m.get("pricing") or {}
            try:
                prompt_price = float(pricing.get("prompt") or 0) or None
            except (TypeError, ValueError):
                prompt_price = None
            try:
                completion_price = float(pricing.get("completion") or 0) or None
            except (TypeError, ValueError):
                completion_price = None
            is_free = 1 if mid.endswith(":free") else 0
            arch = m.get("architecture") or {}
            conn.execute(
                """INSERT INTO models (id, name, context_length, prompt_price, completion_price,
                     modality, is_free, raw, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (mid, m.get("name"), m.get("context_length"),
                 prompt_price, completion_price,
                 arch.get("modality"), is_free, json.dumps(m, ensure_ascii=False), now),
            )
        _meta_set(conn, "last_sync_at", str(now))
        _meta_set(conn, "last_sync_ok", "1")
        _meta_set(conn, "last_error", "")
        conn.commit()
    finally:
        conn.close()
    return True


def _maybe_background_refresh() -> None:
    global _refreshing
    with _refresh_lock:
        if _refreshing:
            return
        _refreshing = True

    def _run():
        global _refreshing
        try:
            _fetch_and_store()
        finally:
            with _refresh_lock:
                _refreshing = False

    threading.Thread(target=_run, daemon=True, name="model_catalog_refresh").start()


def _is_stale(conn) -> bool:
    last = _meta_get(conn, "last_sync_at")
    if last is None:
        return True
    return (time.time() - float(last)) > TTL_SECONDS


def list_models(force_refresh: bool = False) -> list:
    """回傳目前快取的模型列表（可能不是最新的）。過期（或 force_refresh）就在背景
    觸發刷新，但立即回傳現有資料，不讓使用者等——這正是 SWR 的核心。表是空的
    （冷啟動）是唯一必須同步等待的情況，否則沒有任何資料可回。"""
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM models ORDER BY id").fetchall()
        stale = force_refresh or _is_stale(conn)
    finally:
        conn.close()

    if not rows:
        _fetch_and_store()
        conn = get_conn()
        try:
            rows = conn.execute("SELECT * FROM models ORDER BY id").fetchall()
        finally:
            conn.close()
    elif stale:
        _maybe_background_refresh()

    return [dict(r) for r in rows]


def get_model(model_id: str):
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM models WHERE id=?", (model_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def sync_status() -> dict:
    """給管理頁用：讓「定時同步靜默死掉」這種事變成看得見的一行字，
    不再重演 restic 8/1 那種沒人發現的沉默失敗。"""
    conn = get_conn()
    try:
        last_sync_at = _meta_get(conn, "last_sync_at")
        last_error = _meta_get(conn, "last_error")
    finally:
        conn.close()
    age_hours = (time.time() - float(last_sync_at)) / 3600 if last_sync_at else None
    return {
        "last_sync_at": float(last_sync_at) if last_sync_at else None,
        "age_hours": age_hours,
        "stale_warn": age_hours is not None and age_hours > (STALE_WARN_SECONDS / 3600),
        "last_error": last_error or None,
    }


def estimate_cost(model_id: str, prompt_tokens: int, completion_tokens: int):
    """用快取單價（每 token 美元）估算成本。找不到模型或缺定價回 None，
    呼叫端自行決定要不要顯示「無法估算」。"""
    m = get_model(model_id)
    if not m or m.get("prompt_price") is None or m.get("completion_price") is None:
        return None
    return prompt_tokens * m["prompt_price"] + completion_tokens * m["completion_price"]
