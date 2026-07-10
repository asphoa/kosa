"""Flask 應用工廠。"""
from flask import Flask, g, request, make_response, render_template
from . import config, db, auth, i18n, access


def create_app():
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # 上線走 HTTPS 時由環境變量打開，本地 http 調試保持關閉
        SESSION_COOKIE_SECURE=bool(__import__("os").environ.get("CORPUS_HTTPS")),
        MAX_CONTENT_LENGTH=1 * 1024 * 1024,
    )

    db.init_db()

    @app.before_request
    def _load_user():
        auth.load_current_user()
        g.lang = i18n.resolve_lang()
        # 內容分級門控：受限用戶（無邀請碼註冊者）直訪 members 板塊 → 403。
        # 放在用戶加載之後；abort() 會拋 HTTPException 交給 403 handler。
        return access.enforce()

    @app.errorhandler(403)
    def _forbidden(e):
        return render_template("403.html"), 403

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
        return {
            "current_user": g.get("user"),
            "SITE_TITLE": config.SITE_TITLE,
            "SITE_SUBTITLE": config.SITE_SUBTITLE,
            "SITE_AUTHOR": config.SITE_AUTHOR,
            "SITE_YEAR": config.SITE_YEAR,
            "SITE_URL": config.SITE_URL,
            "SITE_LICENSE": config.SITE_LICENSE,
            "SITE_LICENSE_URL": config.SITE_LICENSE_URL,
            "t": i18n.t,
            "lang": g.get("lang", i18n.DEFAULT_LANG),
            "html_lang": i18n.HTML_LANG.get(g.get("lang", i18n.DEFAULT_LANG), "zh-Hant"),
            "status_label": i18n.status_label,
            "lang_switch": i18n.lang_switch,
            "can_see": access.can_see,   # 導航門控：{% if can_see('library') %}
        }

    from .views_auth import bp as auth_bp
    from .views_main import bp as main_bp
    from .views_admin import bp as admin_bp
    from .views_loanwords import bp as loanwords_bp
    from .views_srs import bp as srs_bp
    from .views_search import bp as search_bp
    from .views_refs import bp as refs_bp
    from .views_drill import bp as drill_bp
    from .views_learn import bp as learn_bp
    from .views_progress import bp as progress_bp
    from .views_hub import bp as hub_bp
    from .views_tools import bp as tools_bp
    from .views_spoken import bp as spoken_bp
    from .views_contact import bp as contact_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(loanwords_bp)
    app.register_blueprint(srs_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(refs_bp)
    app.register_blueprint(drill_bp)
    app.register_blueprint(learn_bp)
    app.register_blueprint(progress_bp)
    app.register_blueprint(hub_bp)
    app.register_blueprint(tools_bp)
    app.register_blueprint(spoken_bp)
    app.register_blueprint(contact_bp)

    @app.template_filter("filesize")
    def _filesize_filter(size):
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size // 1024} KB"
        return f"{size / (1024 * 1024):.1f} MB"

    return app
