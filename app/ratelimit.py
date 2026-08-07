# -*- coding: utf-8 -*-
"""應用層輕量限流的共用實作——原本 views_feedback.py／views_contact.py 各自抄了
一份一模一樣的 `_rate_ok`（記憶體字典 + 時間戳滑動窗），這裡抽成一份。

刻意不改實作方式，只改「放在哪裡」：仍是**單進程記憶體**的粗粒度防洪水閘，不是
分散式限流，重啟即清空、多 worker 不共享。它擋的是「腳本連發」，不是精確計費——
真正要計費的額度走 discussions.py 的 daily_usage（持久化、按用戶而非按 IP）。

⚠ key 要自己帶命名空間。原本兩個檔案各有獨立的 `_HITS` 字典（views_contact.py
的 docstring 明講「各檔獨立限流器，互不共用狀態」），合併成一個字典後若直接拿
IP 當 key，反饋與留言板會互相吃掉對方的配額。呼叫端一律傳
`f"feedback:{ip}"`／`f"contact:{ip}"` 這種前綴形式，維持原本的隔離語義。
"""
import threading
import time

from flask import request

_LOCK = threading.Lock()
_HITS: dict[str, list[float]] = {}   # "<命名空間>:<ip>" -> 最近命中時間戳

# 記憶體上限的兜底：原本每個檔案一個字典時鍵數天然分散，現在共用一個字典，
# 長時間執行下（每個來訪 IP 一個鍵）會單調成長。超過這個鍵數就順手掃掉一天
# 以上沒動靜的鍵——用 24h 這個遠大於任何現有窗口（600s）的期限，保證不會提早
# 清掉還在生效的窗口、削弱任何一個限流器。
_SWEEP_AT = 4096
_SWEEP_AGE = 86400


def client_ip() -> str:
    """取請求來源 IP。跟原本兩個檔案裡的 `_client_ip` 逐字相同：信任 X-Forwarded-For
    的第一段（本站前面固定有反向代理），沒有就退回 remote_addr。"""
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or "?"


def rate_ok(key: str, max_calls: int, window_seconds: int) -> bool:
    """key 在 window_seconds 內是否還沒用滿 max_calls 次。回 True 表示放行，
    **並且已經把這一次記進窗口**（跟原本 `_rate_ok` 一樣是「檢查並計數」一體，
    不是純查詢）；回 False 表示超限，不計數。"""
    now = time.time()
    with _LOCK:
        if len(_HITS) > _SWEEP_AT:
            for k in [k for k, v in _HITS.items() if not v or now - v[-1] > _SWEEP_AGE]:
                del _HITS[k]
        hits = [ts for ts in _HITS.get(key, []) if now - ts < window_seconds]
        if len(hits) >= max_calls:
            _HITS[key] = hits
            return False
        hits.append(now)
        _HITS[key] = hits
        return True
