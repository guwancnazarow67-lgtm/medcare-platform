"""Ilova fabrikasi: barcha qismlar (blueprintlar, filtrlar, xato sahifalari, xavfsizlik) shu yerda yig'iladi.

Eslatma: og'ir importlar funksiyalar ichida — shunda `app.core` (sof mantiq) Flask kengaytmalarisiz ham import qilinadi."""
import os
from datetime import date


def create_app(config_name=None, overrides=None):
    """config_name: 'development' | 'production' | 'testing' (standart: APP_ENV yoki development).
    overrides: testlar uchun alohida sozlamalar (masalan, boshqa database)."""
    from flask import Flask
    from config import get_config
    from .extensions import db, login_manager, csrf, limiter, migrate
    from .logging_config import configure_logging

    config_class = get_config(config_name)
    app = Flask(__name__)
    app.config.from_object(config_class)
    if overrides:
        app.config.update(overrides)
    config_class.finalize(app.config)              # SECRET_KEY tekshiruvi (production'da majburiy) va engine parametrlari

    os.makedirs(os.path.join(app.config["BASE_DIR"], "instance"), exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    configure_logging(app)

    if app.config.get("TRUST_PROXY"):              # nginx/Cloudflare orqasida to'g'ri IP aniqlash uchun
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)   # SQLite uchun batch rejim

    _register_blueprints(app)
    _register_template_helpers(app)
    _register_error_handlers(app)
    _register_security_headers(app)
    _register_auth_hooks()

    from .cli import register_cli
    register_cli(app)

    with app.app_context():
        from . import models  # noqa: F401
        db.create_all()                            # faqat YO'Q jadvallarni yaratadi, mavjudlariga tegmaydi
        if app.config.get("UPGRADE_DB_ON_START"):
            from .db_upgrade import upgrade_schema
            upgrade_schema(db)
        if app.config.get("SEED_ON_START"):
            from .seed import seed_database
            seed_database()
        if app.config.get("AI_RETENTION_DAYS", 0) > 0:     # ixtiyoriy: eski AI suhbatlarni avtomatik tozalash
            try:
                from .services.ai_service import purge_old_conversations
                purge_old_conversations(app.config["AI_RETENTION_DAYS"])
            except Exception:
                app.logger.exception("AI suhbatlarni tozalashda xato")
    return app


def _register_blueprints(app):
    from .main import bp as main_bp
    from .auth import bp as auth_bp
    from .doctors import bp as doctors_bp
    from .appointments import bp as appointments_bp
    from .pharmacy import bp as pharmacy_bp
    from .ai import bp as ai_bp
    from .admin import bp as admin_bp
    from .doctor_panel import bp as doctor_panel_bp
    from .courier_panel import bp as courier_panel_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(doctors_bp, url_prefix="/doctors")
    app.register_blueprint(appointments_bp, url_prefix="/appointments")
    app.register_blueprint(pharmacy_bp, url_prefix="/pharmacy")
    app.register_blueprint(ai_bp, url_prefix="/ai")
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(doctor_panel_bp)
    app.register_blueprint(courier_panel_bp)


def _register_template_helpers(app):
    from flask import request, url_for, session
    from flask_login import current_user
    from .core.security_utils import is_safe_link

    @app.template_filter("money")
    def money(v):
        return f"{int(v or 0):,}".replace(",", " ") + " so'm"

    @app.template_filter("safe_url")
    def safe_url(u):
        """Reklama havolasida javascript: kabi xavfli manzillar bo'lsa, '#' qaytaradi."""
        return u if is_safe_link(u) else "#"

    @app.context_processor
    def inject_globals():
        from .models import Notification
        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()

        def page_url(n):            # sahifalash havolasi (filtrlarni saqlab qoladi)
            args = {**(request.view_args or {}), **request.args.to_dict(), "page": n}
            return url_for(request.endpoint, **args)

        cart = session.get("cart", {})
        cart_count = sum(v for v in cart.values() if isinstance(v, int)) if isinstance(cart, dict) else 0
        return dict(unread_count=unread, cart_count=cart_count, page_url=page_url, today=date.today())


def _register_error_handlers(app):
    from flask import render_template, request, jsonify
    from flask_wtf.csrf import CSRFError
    from .extensions import db

    def respond(code, text):
        # AJAX (JSON) so'rovlarga JSON, oddiy sahifalarga chiroyli xato sahifasi
        if request.is_json or request.path in ("/ai/send", "/appointments/slots"):
            return jsonify(error=text), code
        try:
            return render_template("error.html", code=code, text=text), code
        except Exception:               # xato sahifasining o'zi ham xato bersa
            return f"{code}: {text}", code

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return respond(400, "Xavfsizlik tokeni eskirgan yoki noto'g'ri. Sahifani yangilab, qayta urinib ko'ring.")

    @app.errorhandler(400)
    def bad_request(e):
        return respond(400, "So'rov noto'g'ri yuborildi.")

    @app.errorhandler(403)
    def forbidden(e):
        return respond(403, "Bu sahifaga kirish huquqingiz yo'q.")

    @app.errorhandler(404)
    def not_found(e):
        return respond(404, "Kechirasiz, bunday sahifa topilmadi.")

    @app.errorhandler(405)
    def method_not_allowed(e):
        return respond(405, "Bu amal bu usulda bajarilmaydi.")

    @app.errorhandler(413)
    def too_big(e):
        return respond(413, "Fayl hajmi juda katta (4 MB gacha).")

    @app.errorhandler(429)
    def too_many(e):
        return respond(429, "So'rovlar juda ko'p. Birozdan keyin qayta urinib ko'ring.")

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()           # xato yuz bergan tranzaksiyani (va qulfni) bo'shatish
        return respond(500, "Serverda xatolik yuz berdi. Keyinroq urinib ko'ring.")


def _register_security_headers(app):
    from flask import request
    from flask_login import current_user

    @app.after_request
    def add_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(self)")
        if request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        # Tibbiy ma'lumotlar: tizimga kirgan foydalanuvchi sahifalari brauzer keshida saqlanmasin
        if request.endpoint != "static" and current_user.is_authenticated:
            resp.headers["Cache-Control"] = "no-store"
        return resp


def _register_auth_hooks():
    from flask import request, jsonify, flash, redirect, url_for
    from .extensions import login_manager

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.is_json or request.path == "/ai/send":
            return jsonify(error="Avval tizimga kiring."), 401
        flash(login_manager.login_message, login_manager.login_message_category)
        if request.method == "GET":                 # kirgandan keyin shu sahifaga qaytarish (faqat sayt ichidagi yo'l)
            return redirect(url_for(login_manager.login_view, next=request.full_path.rstrip("?")))
        return redirect(url_for(login_manager.login_view))
