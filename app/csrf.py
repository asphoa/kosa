"""CSRF（跨站請求偽造）防護——**全站統一守衛，不逐路由掛裝飾器**。

2026-08-04 安全體檢的遺留項，本輪補齊。體檢當時的結論是：全站沒有任何 CSRF
機制，唯一的緩解是 `SESSION_COOKIE_SAMESITE="Lax"`。Lax 確實擋掉了絕大多數
經典的跨站表單提交，所以那時不算裸奔；但它有一個**這個站真實存在**的缺口：

    reverie.asphodelus.me / yinyun.asphodelus.me 與 kosa.asphodelus.me 同屬
    `asphodelus.me` 這個註冊域名，瀏覽器判定為「同站（same-site）」，
    SameSite=Lax **不對它們設防**。那兩個站任何一處出現 XSS 或能被塞進用戶
    內容，就能借站長的登入態調 kosa 的後台接口（刪帳號、重置密碼、群發）。

⚠ 這個缺口是 token 機制關掉的，不是 Origin 檢查關掉的——理由見 `_check()`
第 2 步的註釋，那裏逐條寫了為什麼同站的兄弟子域名拿不到 token。

設計：為什麼是 before_request 全站守衛，而不是 @csrf_protect 裝飾器
------------------------------------------------
與 `access.py` 對 /refs 藍圖兜底、`access.enforce_restricted_item()` 攔靜態
路徑是同一條理由：**漏掛的裝飾器不會報錯，只會靜默裸奔**。全站 34 條路由裏
有 20 條會改數據，分散在 10 個 views 文件；靠「每加一條 POST 記得掛一次」
遲早會漏，而漏掉的那條恰恰不會有任何症狀。所以判斷放在 before_request：
**默認全攔，例外必須顯式登記**（見 EXEMPT_ENDPOINTS，目前為空）。

兩種提交方式怎麼各自拿到 token（缺一不可，兩邊都要覆蓋）
------------------------------------------------
① **HTML 表單**（後台那 10 顆按鈕、登入、註冊、留言板）：模板裏由
   `{{ csrf_field() }}` 直接渲染成隱藏欄，**不依賴 JavaScript**。表單是本站
   最危險的那批操作（刪帳號、改密碼），它們的防護不該建立在 JS 跑得起來上。
② **fetch / JSON 接口**（SRS 同步、drill、偏好、學生站進度、AI demo）：
   由 `static/js/csrf.js` 統一給 `window.fetch` 打補丁，自動附上
   `X-CSRF-Token` 請求頭。之所以走補丁而不是逐個改調用點：learn 板塊有約
   140 個靜態頁引用同一份 app.js，逐頁改既不可行、又會被下次構建覆蓋。

token 存在 session 裏（服務端簽名 cookie），另外鏡像一份到 JS 讀得到的
`csrf_token` cookie 供 ① 之外的前端取用。**校驗一律拿提交值與 session 裏那份
比對**，不是拿 cookie 跟 cookie 比——這是與經典「double submit cookie」
的關鍵差別：兄弟子域名可以往父域名 `.asphodelus.me` 上寫一個同名 cookie，
但寫不進本站的 session，所以注入只會讓校驗失敗（fail closed），不會被利用。
鏡像 cookie 也刻意**不設 Domain**（host-only），兄弟子域名讀不到。
"""
import hmac
import secrets

from flask import abort, g, request, session

# session 裏放 token 的鍵。以底線開頭，與業務鍵（uid）區分。
_SESSION_KEY = "_csrf_token"
# 前端取用的鏡像 cookie 名 / 請求頭名 / 表單欄名。三者要與 static/js/csrf.js 對齊。
COOKIE_NAME = "csrf_token"
HEADER_NAME = "X-CSRF-Token"
FORM_FIELD = "_csrf"

# 這些 HTTP 方法按規範是「安全」的（不改變服務端狀態），不校驗。
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

# 豁免名單（endpoint 名）。
#
# ⚠ 要往這裏加東西之前先回答：那條路徑的調用方是誰？如果答案是「瀏覽器裏的
# 本站頁面」，那它就能帶 token，不需要豁免。真正需要豁免的只有「非瀏覽器的
# 外部調用方」（第三方 webhook、機器對機器的 API），而那種東西需要的是它自己的
# 鑑權（簽名／API key），不是把 CSRF 關掉了事。
#
# 2026-08-08 起兩條:kosa ⇄ Mac codex agent 橋接的 worker 端點。調用方是用戶
# 自己 Mac 上的無人值守腳本(launchd 喚起,無瀏覽器、無 session),用的是它自己
# 的鑑權(Authorization: Bearer KOSA_BRIDGE_TOKEN,見 app/views_agent_bridge.py
# 的 _authorized())。這條路徑本來就走獨立於 session 的信任模型,豁免 CSRF 不
# 削弱防護——CSRF token 對一個不帶 cookie、不跑瀏覽器的調用方本來就沒有意義。
EXEMPT_ENDPOINTS = frozenset({"agent_bridge.poll", "agent_bridge.result"})


def get_token() -> str:
    """取本會話的 CSRF token，沒有就生成一個並存進 session。

    每會話一個 token（不是每請求一個）：每請求輪換在多標籤頁 / 並發 fetch 下
    會互相作廢，是典型的「安全措施把功能搞壞、於是被整個關掉」的來源。
    會話級 token 配上 session.clear()（登入/登出時換身份即換 token）已經足夠。
    """
    tok = session.get(_SESSION_KEY)
    if not tok:
        tok = secrets.token_urlsafe(32)
        session[_SESSION_KEY] = tok
    return tok


def _submitted_token() -> str:
    """從請求裏取前端提交的 token：表單欄優先，其次請求頭。

    兩個來源對應兩種提交方式（見模組頂部①②）。都取不到回空串，
    交給 `_check()` 統一拒絕——這裏不做判斷，只負責取值。
    """
    if request.form:
        val = request.form.get(FORM_FIELD)
        if val:
            return val
    return request.headers.get(HEADER_NAME, "")


def _origin_ok() -> bool:
    """Origin / Referer 是否為本站。**第二層**，不是主防線。

    只在請求頭**存在且與本站不符**時判否；兩個頭都缺就放行、交給 token 判斷。
    這樣取捨的理由：token 是主防線且足以獨立成立（見 `_check()` 第 2 步），
    而「缺 Origin 就拒絕」會誤傷少數會剝掉這兩個頭的隱私工具／代理。
    安全上不虧——真正的跨站攻擊帶的是**別人的** Origin，會在這裏被判否；
    能把 Origin 整個抹掉的攻擊者也拿不到 token。

    ⚠ 只比對 **host**，刻意不比對 scheme。這不是偷懶，是本站部署形態的硬要求：
    Caddy 終止 TLS 後以純 http 反代到 127.0.0.1:8000，而本應用**沒有掛
    ProxyFix**、不解讀 X-Forwarded-Proto（260807 之前，同一個「不信任反代頭」的
    立場也是 `views_auth._client_ip` 要手工解析 X-Forwarded-For 的理由；該檔案
    現已改用 waitress `--trusted-proxy` 讓伺服器自己核實 REMOTE_ADDR，見
    `ratelimit.client_ip()`——但那是**只信任 IP 這一個維度**，X-Forwarded-Proto
    仍未信任，下面這段比對邏輯的理由不受影響）。於是伺服器眼中 `request.host_url` 是
    `http://kosa.asphodelus.me/`，瀏覽器送來的 Origin 卻是 `https://…`——
    連 scheme 一起比會讓**線上每一個 POST 都被判成跨站**，整站寫入功能當場全掛。
    比 host 不比 scheme 沒有削弱防護：CSRF 要防的是「**別的網站**發起的請求」，
    而 host 就是區分網站的那一維；兄弟子域名 reverie/yinyun 的 host 不同，
    照樣被擋（這正是本輪要堵的那個缺口）。降級到 http 的攻擊面另由 Caddy 的
    HTTPS 跳轉與 HSTS 管，不歸這裏。

    ⚠ 2026-08-07 安全審查 S5 更正：HTTPS 跳轉一直是真的（Caddy 對自己管憑證的
    網域預設行為），但 HSTS 直到這次審查前**根本沒設**——`deploy/Caddyfile.kosa`
    裡完全沒有這個標頭。這段話曾經是一個建立在不存在的配置上的論證，容易讓
    後來的人以為那一面已經有人管了。現已在 Caddyfile 補上 HSTS，這段論證現在
    才算真的成立；如果之後又把 HSTS 拿掉，這裏的推論要一併重新檢查。
    """
    from urllib.parse import urlsplit

    origin = request.headers.get("Origin")
    if origin:
        return urlsplit(origin).netloc == request.host
    referer = request.headers.get("Referer")
    if referer:
        return urlsplit(referer).netloc == request.host
    return True


def _check() -> None:
    """校驗當前請求。不通過一律 abort(400)。"""
    # 1. 安全方法與豁免端點直接放行。
    if request.method in _SAFE_METHODS:
        return
    if request.endpoint in EXEMPT_ENDPOINTS:
        return

    # 2. token 比對——**主防線**，也是唯一能關掉「兄弟子域名同站」缺口的那一層。
    #
    #    為什麼 reverie/yinyun 上的惡意頁面拿不到這個 token（逐條）：
    #      a) 它在 session cookie 裏，而 session cookie 是 HttpOnly ＋ host-only，
    #         別的子域名的 JS 讀不到、也收不到；
    #      b) 鏡像出去的 csrf_token cookie 同樣 host-only（set_cookie 不帶 Domain），
    #         瀏覽器不會把它發給 kosa 之外的主機，兄弟子域名的 document.cookie 裏
    #         根本沒有這一項；
    #      c) 想改從本站頁面裏「讀」出隱藏欄的值，會被同源策略擋住——同站
    #         （same-site）不等於同源（same-origin），跨子域名讀 DOM 一樣不行；
    #      d) 兄弟子域名能做的只有往父域名寫一個同名 cookie，但下面比對的是
    #         **session 裏**那份，寫 cookie 影響不到它 → 只會讓校驗失敗。
    #    所以這個缺口確實被堵住了，且不依賴 SameSite、也不依賴第 3 步的 Origin。
    expected = session.get(_SESSION_KEY)
    submitted = _submitted_token()
    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        abort(400)

    # 3. Origin/Referer——第二層，擋住「token 不知怎麼泄漏了」之後的殘餘攻擊面。
    if not _origin_ok():
        abort(400)


def init_app(app) -> None:
    """掛上守衛、模板輔助函式、鏡像 cookie。

    ⚠ 這個 before_request **必須註冊在 `_load_user` 之前**（Flask 按註冊順序
    執行）：校驗要發生在任何副作用之前，而不是先把用戶載入好、甚至先跑完
    門控邏輯再說。app/__init__.py 裏的調用位置是刻意的，別往下挪。

    失敗回 400，且**不提示是被什麼擋的**——與登入限流那次同一條克制原則
    （見 views_auth）。Flask 內建的 400 頁面文案是通用的「請求無法理解」，
    不泄露站點有 CSRF 機制、更不提示怎麼繞；合法用戶幾乎撞不到這個頁面
    （表單的 token 是服務端渲染的，fetch 的由補丁自動附上）。
    """
    app.before_request(_check)

    @app.context_processor
    def _inject_csrf():
        # csrf_field()：模板裏一句 {{ csrf_field() }} 就渲染出隱藏欄。
        # 之所以給的是函式而不是渲染好的字串，是為了讓「忘了加」在 code review
        # 裏顯眼——表單裏有沒有這一行是一眼能掃出來的。
        from markupsafe import Markup

        def csrf_field():
            return Markup(
                f'<input type="hidden" name="{FORM_FIELD}" value="{get_token()}">'
            )

        return {"csrf_field": csrf_field, "csrf_token": get_token}

    @app.after_request
    def _mirror_cookie(resp):
        """把 token 鏡像成 JS 讀得到的 cookie，供 static/js/csrf.js 取用。

        httponly=False 是**故意**的——這一份就是要給前端 JS 讀的。它不是憑證：
        真正的權威副本在 session 裏，這份只是方便前端把值放進請求頭；
        被讀到、甚至被兄弟子域名覆蓋，都不會讓校驗通過（見 `_check()` 第 2 步 d）。
        不設 domain＝host-only，兄弟子域名收不到這個 cookie。

        ⚠ 這裏調 `get_token()`（會生成）而不是 `session.get()`（只讀取）。
        原因是實測踩到的一個坑：context processor 給模板的是**函式**，只有模板
        真的渲染了 `{{ csrf_field() }}` 才會觸發生成。於是純瀏覽頁面（閱讀器、
        生詞本、學生站——這些頁上一個表單都沒有）走完全程也不會有 token，
        鏡像 cookie 自然是空的，前端 fetch 補丁取不到值 → 所有數據同步收 400。
        改成在這裏生成，等於「任何一次頁面訪問都先把 token 備好」，
        前端要用的時候一定拿得到。
        """
        if request.endpoint in ("static",):
            return resp          # 靜態資源不必每次都帶 Set-Cookie
        tok = get_token()
        if tok and request.cookies.get(COOKIE_NAME) != tok:
            resp.set_cookie(
                COOKIE_NAME, tok, samesite="Lax", httponly=False,
                secure=bool(app.config.get("SESSION_COOKIE_SECURE")),
            )
        return resp
