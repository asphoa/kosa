"""Flask 應用工廠。"""
import logging
from datetime import timedelta

from flask import Flask, g, request, make_response, render_template
from . import (config, db, auth, csrf, i18n, access, roles, inventory,
               discussions, ai_cache, bridge_db)


def create_app():
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # 上線走 HTTPS 時由環境變量打開，本地 http 調試保持關閉
        SESSION_COOKIE_SECURE=bool(__import__("os").environ.get("KOSA_HTTPS")),
        # 260807 安全審查：原本沒設這個值，取 Flask 預設 31 天——簽名 cookie 即使
        # 使用者按了登出（session.clear() 只是叫瀏覽器換一張新的，簽發時的舊那張
        # 在伺服器眼裡照樣簽名有效），只要被竊取過就能被重放到期滿為止。縮到 14
        # 天不是修復（那件事是 session_epoch，見 auth.load_current_user），是縮小
        # 重放窗口的第二層——兩件事都做，理由不同、缺一不夠。
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=1 * 1024 * 1024,
        # 2026-08-03 的教訓：debug=False 時 Jinja 的 auto_reload 預設是 False，
        # 模板只在進程首次渲染時編譯一次、之後常駐記憶體。於是「rsync 新模板上線、
        # 但 restart 排在 rsync 之前（或根本忘了 restart）」會產生一個極難查的狀態：
        # 伺服器上 grep 得到新那行、curl 新路由回 200，可瀏覽器拿到的仍是舊導航——
        # 磁碟是新的、進程記憶體是舊的，兩邊都「沒錯」。
        # 打開 auto_reload 後 Jinja 每次渲染會 stat 一下模板檔（本站流量下開銷可忽略），
        # 模板改動不再依賴 restart 的先後順序。⚠ 這是安全網，不是免死金牌：
        # 改 .py 仍然必須 restart（Python 模組不會熱重載）。
        TEMPLATES_AUTO_RELOAD=True,
    )

    # 三個庫的建表/遷移都在這裏跑**一次**（單線程、請求進來之前）。
    # discussions/ai_cache 原本是在各自的 get_conn() 裏每次呼叫都重跑一遍
    # （＝每個請求好幾次 executescript + PRAGMA table_info，還把一次性的
    # ALTER/RENAME 結構遷移暴露在多線程並發下），已改成與 db.py 同一分工：
    # 建表歸 init_db()、開連接歸 get_conn()。⚠ 之後若有新的獨立 SQLite 模組，
    # 照這個形狀加一行，別再把 schema 放回 get_conn。
    db.init_db()
    discussions.init_db()
    ai_cache.init_db()
    bridge_db.init_db()

    # ⚠ 260806c CP3-3 發現：CSRF 的 _check() 會存取 request.form 來取送出的
    # token（app/csrf.py:_submitted_token），這個存取本身就觸發 Werkzeug 對
    # multipart 請求體的解析、進而按當前 max_content_length 判斷是否 413——
    # 而這一步發生在**任何** blueprint 級 before_request 之前（Flask 先跑完
    # 全部 app 級 before_request，才輪到匹配藍圖的 before_request）。所以像
    # views_sources.py 的 `_raise_body_limit_for_upload` 那種掛在 @bp.before_request
    # 上的逐路由放寬，對大檔案上傳完全來不及生效，會在 CSRF 這一關就先被
    # 默認的 1MB 上限攔截 413。修法：body 限制的放寬必須也掛在 app 級
    # before_request，且**先於** csrf.init_app(app) 註冊，才能搶在 CSRF 檢查
    # 讀 request.form 之前生效。目前只有 sources.api_upload_source 需要這個
    # （OCR/回饋截圖的既有放寬掛在 blueprint 級，實測似乎因為那兩處歷來的
    # 圖片體積都沒真的頂到 1MB 才沒觸發同一個坑，不在本輪任務範圍內，未動）。
    @app.before_request
    def _raise_body_limit_for_source_upload():
        if request.endpoint == "sources.api_upload_source":
            from .views_sources import _UPLOAD_BODY_LIMIT
            request.max_content_length = _UPLOAD_BODY_LIMIT

    # ⚠ CSRF 守衛必須**先於**下面的 `_load_user` 註冊——Flask 按註冊順序跑
    # before_request，校驗要發生在任何副作用之前。詳見 app/csrf.py 頂部。
    csrf.init_app(app)

    # 啓動時把兩層門控的**實際**狀態寫進日誌。2026-08-01 的教訓：代碼裏有個
    # CONTENT_GATING 開關、生產 env 裏沒設，於是守衛一直是空轉的，而沒人看得出來。
    # 現在 journalctl -u kosa-site 一眼能核對線上到底攔沒攔。
    log = logging.getLogger(__name__)
    log.warning(
        "[access] 版權硬鎖=恒開（%d 詞典 / %d 整書 / %d HTML書 / %d 資源）· creator=%s · "
        "admin 白名單=%s · 板塊粗分級=%s",
        len(roles.RESTRICTED_DICTS), len(roles.RESTRICTED_BOOKS),
        len(roles.RESTRICTED_HTML_BOOKS), len(roles.RESTRICTED_RESOURCES),
        config.CREATOR_USERNAME,
        ",".join(sorted(config.ADMIN_WHITELIST)) or "（空）",
        "開" if config.CONTENT_GATING else "關",
    )
    # 會話 cookie 的**實際**狀態。2026-08-04 安全體檢加：SESSION_COOKIE_SECURE
    # 靠生產 env 設 KOSA_HTTPS 才會打開，忘了設就靜默降級成「會話 cookie 允許
    # 走明文 HTTP」——與 CONTENT_GATING 那次一模一樣的形狀（開關在代碼裏、
    # 值在別處、沒設也不報錯）。故照同一辦法：把生效值打進啓動日誌。
    log.warning(
        "[session] cookie Secure=%s（KOSA_HTTPS %s）· HttpOnly=%s · SameSite=%s",
        app.config["SESSION_COOKIE_SECURE"],
        "已設" if __import__("os").environ.get("KOSA_HTTPS") else "**未設**",
        app.config["SESSION_COOKIE_HTTPONLY"], app.config["SESSION_COOKIE_SAMESITE"],
    )
    # worker 專案分權的**實際**狀態。同樣是 2026-08-01 的教訓：機制在代碼裏、
    # 配置在別處，只有把兩邊的交集打進日誌才看得出線上到底生不生效。
    _cfg_ids, _inv_ids = set(config.PROJECT_MEMBERS), set(inventory.all_project_ids())
    log.warning(
        "[access] worker 專案分權：配置專案=%s · 清冊已標專案的項目 id=%s · 生效=%s",
        ",".join(f"{p}({len(m)}人)" for p, m in sorted(config.PROJECT_MEMBERS.items()))
        or "（空）",
        ",".join(sorted(_inv_ids)) or "（空）",
        "是" if (_cfg_ids & _inv_ids) else "否（機制在位但不放行任何內容）",
    )
    # 兩邊對不上是「加了人卻沒開內容」或「開了內容卻沒人」——都不會報錯，
    # 只會靜默地什麼也不發生，所以必須在啓動時明着喊出來。
    for _pid in sorted(_cfg_ids - _inv_ids):
        log.warning("[access] ⚠ 專案 %s 有成員，但 inventory.py 裏沒有任何項目標了它"
                    "——該成員登入後一項也看不到。", _pid)
    for _pid in sorted(_inv_ids - _cfg_ids):
        log.warning("[access] ⚠ 專案 %s 在 inventory.py 標了項目，但 KOSA_PROJECTS "
                    "裏沒有任何成員——該標籤目前不放行任何人。", _pid)

    @app.before_request
    def _load_user():
        auth.load_current_user()
        g.lang = i18n.resolve_lang()
        # ③ 全站登入牆（2026-08-04，白名單以外未登錄一律導向登錄頁）：
        # 排在最前面——g.user 是 None 時，下面①②「登錄後看哪一層」的判斷
        # 對他毫無意義，沒必要先跑那些再被這裏攔下來。
        rv = access.enforce_login_wall()
        if rv is not None:
            return rv
        # ① 版權硬鎖（恒生效）：在版權詞典/整書，非 admin 層 → 404。
        rv = access.enforce_restricted_item()
        if rv is not None:
            return rv
        # ② 板塊粗分級（受 CONTENT_GATING 管，默認關）：members 板塊 → 403。
        # 均放在用戶加載之後；abort() 會拋 HTTPException 交給對應 handler。
        return access.enforce()

    @app.errorhandler(403)
    def _forbidden(e):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def _not_found(e):
        # admin_required/admin_only/restricted_content_only 對非授權用戶一律
        # abort(404)（刻意不暴露路徑存在性，見 app/roles.py），沒有這個
        # handler 就會退回 Werkzeug 的預設醜陋錯誤頁。
        return render_template("404.html"), 404

    @app.after_request
    def _persist_lang(resp):
        # 用 ?lang=xx 顯式切換時，把選擇寫入 cookie（一年）
        q = (request.args.get("lang") or "").lower()
        if q in i18n.LANGS:
            resp.set_cookie("lang", q, max_age=31536000, samesite="Lax",
                            secure=app.config.get("SESSION_COOKIE_SECURE", False))
        return resp

    @app.context_processor
    def _inject():
        unread_msg_count = 0
        unread_feedback_count = 0
        if g.get("user"):
            _c = db.get_db()
            unread_msg_count = db.unread_message_count(_c, g.user["id"])
            if roles.is_admin(g.user):
                unread_feedback_count = db.unread_feedback_count(_c)
            _c.close()
        return {
            "unread_msg_count": unread_msg_count,
            "unread_feedback_count": unread_feedback_count,
            "current_user": g.get("user"),
            "SITE_TITLE": config.SITE_TITLE,
            "SITE_SUBTITLE": i18n.t("site_subtitle"),
            "SITE_AUTHOR": config.SITE_AUTHOR,
            "SITE_YEAR": config.SITE_YEAR,
            "SITE_URL": config.SITE_URL,
            "SITE_LICENSE": config.SITE_LICENSE,
            "SITE_LICENSE_URL": config.SITE_LICENSE_URL,
            "t": i18n.t,
            "lang": g.get("lang", i18n.DEFAULT_LANG),
            "html_lang": i18n.HTML_LANG.get(g.get("lang", i18n.DEFAULT_LANG), "zh-Hant"),
            "status_label": i18n.status_label,
            "unit_book": i18n.unit_book,
            "lang_switch": i18n.lang_switch,
            "can_see": access.can_see,   # 板塊導航門控：{% if can_see('library') %}
            # 角色門控：{% if is_admin %}…{% endif %}。將來 /reports 的導航入口
            # 直接用這個，不要另開變量。
            "is_admin": roles.is_admin(g.get("user")),
            "is_creator": roles.is_creator(g.get("user")),
            # worker（專案工作人員）。⚠ 模板裏**不要**拿它當 admin 用：
            # 它只表示「此人有某專案的逐項權限」，站務入口一律仍看 is_admin。
            "is_worker": roles.is_worker(g.get("user")),
            "user_role": roles.role_of(g.get("user")),
            # 逐項判斷，供模板決定要不要渲染某段受限內容（如借詞泰文釋義）：
            # {% if can_view_item('loanwords_th_defs', 'resource') %}…{% endif %}
            "can_view_item": roles.can_view_item,
            # 列表頁的受限標誌：{% if is_restricted(b.slug, 'book') %}。
            # 只有 admin/creator 會看到受限項目（其餘人在 content.py 那層就被濾掉了），
            # 所以這個標誌實際只對他們渲染——目的是別讓受限品混在正常內容裏認不出來。
            "is_restricted": roles.is_restricted,
            # 標誌的懸停說明＝該項的版權依據，直接取自 inventory 清冊，不另寫一份文案。
            "restricted_basis": lambda slug, kind: inventory.lookup(kind, slug)["basis"],
        }

    from .views_auth import bp as auth_bp
    from .views_main import bp as main_bp
    from .views_admin import bp as admin_bp
    from .views_loanwords import bp as loanwords_bp
    from .views_srs import bp as srs_bp
    from .views_search import bp as search_bp
    from .views_refs import bp as refs_bp
    from .views_wordusage import bp as wordusage_bp
    from .views_quoteid import bp as quoteid_bp
    from .views_grammar_ref import bp as grammarref_bp
    from .views_parallels import bp as parallels_bp
    from .views_senserank import bp as senserank_bp
    from .views_drill import bp as drill_bp
    from .views_learn import bp as learn_bp
    from .views_progress import bp as progress_bp
    from .views_hub import bp as hub_bp
    from .views_tools import bp as tools_bp
    from .views_spoken import bp as spoken_bp
    from .views_contact import bp as contact_bp
    from .views_reports import bp as reports_bp
    from .views_vidyut import bp as vidyut_bp
    from .views_messages import bp as messages_bp
    from .views_ai_demo import bp as ai_demo_bp
    from .views_translit import bp as translit_bp
    from .views_discuss import bp as discuss_bp
    from .views_feedback import bp as feedback_bp
    from .views_actions import bp as actions_bp
    from .views_roundtable import bp as roundtable_bp
    from .views_modules import bp as modules_bp
    from .views_sources import bp as sources_bp
    from .views_scope import bp as scope_bp
    from .views_agent import bp as agent_bp
    from .views_agent_bridge import bp as agent_bridge_bp
    from .views_bridge_workers import bp as bridge_workers_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(loanwords_bp)
    app.register_blueprint(srs_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(refs_bp)
    app.register_blueprint(wordusage_bp)
    app.register_blueprint(quoteid_bp)
    app.register_blueprint(grammarref_bp)
    app.register_blueprint(parallels_bp)
    app.register_blueprint(senserank_bp)
    app.register_blueprint(drill_bp)
    app.register_blueprint(learn_bp)
    app.register_blueprint(progress_bp)
    app.register_blueprint(hub_bp)
    app.register_blueprint(tools_bp)
    app.register_blueprint(spoken_bp)
    app.register_blueprint(contact_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(vidyut_bp)
    app.register_blueprint(messages_bp)
    app.register_blueprint(ai_demo_bp)
    app.register_blueprint(translit_bp)
    app.register_blueprint(discuss_bp)
    app.register_blueprint(feedback_bp)
    app.register_blueprint(actions_bp)
    app.register_blueprint(roundtable_bp)
    app.register_blueprint(modules_bp)
    app.register_blueprint(sources_bp)
    app.register_blueprint(scope_bp)
    app.register_blueprint(agent_bp)
    app.register_blueprint(agent_bridge_bp)
    app.register_blueprint(bridge_workers_bp)

    @app.template_filter("filesize")
    def _filesize_filter(size):
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size // 1024} KB"
        return f"{size / (1024 * 1024):.1f} MB"

    return app
