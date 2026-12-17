"""Kengaytmalar bu yerda yaratiladi (aylanma import bo'lmasligi uchun alohida fayl)."""
import sqlite3

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()                       # barcha POST so'rovlar CSRF bilan himoyalanadi
limiter = Limiter(key_func=get_remote_address)   # brute-force va spamdan himoya
migrate = Migrate()                        # kelajakdagi o'zgarishlar uchun (flask db ...)

login_manager.login_view = "auth.login"
login_manager.login_message = "Bu sahifani ko'rish uchun avval tizimga kiring."
login_manager.login_message_category = "warning"


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    """SQLite uchun: foreign key'larni majburiy qilish va band bo'lganda kutish."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=20000")
        cur.close()


# ---- Rate limit kalitlari ----
def user_or_ip_key():
    """Tizimga kirgan bo'lsa foydalanuvchi bo'yicha, aks holda IP bo'yicha cheklaydi."""
    from flask_login import current_user
    return f"user:{current_user.get_id()}" if current_user.is_authenticated else get_remote_address()


def login_attempt_key():
    """Login urinishlari: (kiritilgan login + IP) juftligi bo'yicha — bitta akkauntga hujum sekinlashadi."""
    from flask import request
    return f"{(request.form.get('login') or '').strip().lower()[:60]}|{get_remote_address()}"


def failed_attempt(response):
    """Faqat MUVAFFAQIYATSIZ urinishlar hisobga olinadi (xato forma qayta ko'rsatilganda 200, muvaffaqiyatda 302 redirect)."""
    return response.status_code == 200
