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
    """取請求來源 IP——**唯一權威實作**，此站所有限流都該用這個，不要各自解析
    X-Forwarded-For（260807 之前 views_auth.py 跟這裡各有一份，取值方向還不一樣
    ——一個取首元素、一個取末元素，見下面的事故記錄）。

    ⚠ 2026-08-07 架構修正：改成直接信任 `request.remote_addr`，不再自己解析
    X-Forwarded-For。原因是這個站的 WSGI 伺服器（waitress）本身就有專門處理
    這件事的機制——`deploy/kosa-site.service` 的 `--trusted-proxy=127.0.0.1
    --trusted-proxy-headers=x-forwarded-for` 讓 waitress 自己核實並改寫
    `REMOTE_ADDR`（同時也會清洗 X-Forwarded-For 本身，只留可信的那一段）。
    用它做這件事比應用層手工解析更可靠：waitress 知道自己收到請求時實際的對端
    位址是不是配置裡信任的那個反代（Caddy），應用層永遠不可能知道這件事，
    只能盲信頭裡寫的字串——這正是下面事故的根本原因。

    ⚠ 事故記錄（260807 安全審查 S2/S6）：
      1. 生產的 waitress 啓動旗標當時**沒有** `--trusted-proxy`，於是預設
         `clear_untrusted_proxy_headers=True` 把 X-Forwarded-For 整個剝掉,
         `views_auth._client_ip()` 的 XFF 分支永遠走不到、一律回退
         `remote_addr`——而 Caddy 與 Flask 同機，這個值恒為 127.0.0.1。
         全站所有按 IP 分的限流（登入失敗、留言板、反饋、上傳）因此**共用同一個
         水桶**，任何匿名訪客送 60 次錯誤密碼即可讓全站登入癱瘓 10 分鐘,
         且可持續續杯——即使沒有一行代碼寫錯，光是「該加的旗標沒加」就等於
         限流全數失效。
      2. 這裡（ratelimit.py）取的是 XFF 的**首**元素，`views_auth.py` 取的是
         **末**元素——兩者當時因為問題 1 都吃不到真實 XFF，行為上看不出差異；
         一旦只修好問題 1（加上 --trusted-proxy）卻沒發現這裡沒對齊，Caddy 送出
         的會是 `<客戶端可偽造值>, <真實IP>`，這裡取首元素＝直接信了攻擊者
         自己填的值，等於限流器形同虛設卻不會有任何錯誤訊息提示。
    兩個問題疊在一起才是完整故事：光修 1 不修 2 會把「無限流」換成「可被繞過
    的限流」，兩者對使用者的後果一樣，都必須同一次改完。改用 `remote_addr`
    後兩個檔案自然收斂成同一個答案，不必再維護兩份、也不必記得哪個該取
    第幾個元素。"""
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
