"""Sozlamalar: development / production / testing rejimlari alohida.

Rejim APP_ENV o'zgaruvchisi bilan tanlanadi (standart: development).
SECRET_KEY va API kalitlar faqat .env yoki muhit o'zgaruvchilaridan o'qiladi — kodga yozilmaydi."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent       # loyiha papkasi
load_dotenv(ROOT / ".env")

# Namunaviy/zaif qiymatlar HECH QACHON haqiqiy SECRET_KEY sifatida qabul qilinmaydi
_PLACEHOLDER_KEYS = {"", "bu-yerga-uzun-tasodifiy-matn-yozing", "faqat-sinov-uchun-almashtiring",
                     "changeme", "secret", "dev", "development", "test"}


def _env_bool(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _dev_secret_key():
    """Development uchun: .env'da kalit bo'lmasa, instance/.dev_secret_key faylida bir marta yaratilib saqlanadi
    (shunda server qayta ishga tushganda sessiyalar uzilmaydi). Bu fayl git'ga tushmaydi."""
    path = ROOT / "instance" / ".dev_secret_key"
    try:
        if path.exists():
            key = path.read_text(encoding="utf-8").strip()
            if len(key) >= 32:
                return key
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_hex(32)
        path.write_text(key, encoding="utf-8")
        return key
    except OSError:
        return secrets.token_hex(32)


class BaseConfig:
    BASE_DIR = str(ROOT)
    DEBUG = False
    TESTING = False
    SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()

    # --- Database ---
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or \
        "sqlite:///" + (ROOT / "instance" / "medcare.db").as_posix()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SEED_ON_START = True            # birinchi ishga tushishda admin va DEMO ma'lumotlar
    UPGRADE_DB_ON_START = True      # mavjud database'ga yangi ustun/indekslarni xavfsiz qo'shish

    # --- Fayl yuklash ---
    UPLOAD_FOLDER = str(ROOT / "app" / "static" / "uploads")
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024          # 4 MB gacha fayl
    ALLOWED_IMAGES = {"png", "jpg", "jpeg", "webp", "gif"}

    # --- AI yordamchi ---
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    AI_MODEL = os.environ.get("AI_MODEL", "claude-sonnet-5-5")
    AI_TIMEOUT_CONNECT = 5          # soniya
    AI_TIMEOUT_READ = 25            # soniya
    AI_HISTORY_MESSAGES = 10
    AI_RETENTION_DAYS = _env_int("AI_RETENTION_DAYS", 0)   # 0 = suhbatlar avtomatik o'chirilmaydi

    # --- Biznes qoidalari ---
    ITEMS_PER_PAGE = 9
    BOOKING_HORIZON_DAYS = _env_int("BOOKING_HORIZON_DAYS", 90)       # necha kun oldinga yozilish mumkin
    MAX_ACTIVE_APPOINTMENTS = _env_int("MAX_ACTIVE_APPOINTMENTS", 10)  # bemorning faol qabullari chegarasi
    REVIEW_REQUIRES_COMPLETED_VISIT = _env_bool("REVIEW_REQUIRES_COMPLETED_VISIT", True)
    MAX_QTY_PER_ITEM = 20           # bitta dorining savatdagi maksimal soni

    # --- Sessiya va cookie xavfsizligi ---
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=_env_int("SESSION_HOURS", 8))
    WTF_CSRF_TIME_LIMIT = 60 * 60 * 8

    # --- Dorixona yetkazib berish ---
    PHARMACY_RESPONSE_MINUTES = _env_int("PHARMACY_RESPONSE_MINUTES", 10)   # dorixona yangi buyurtmaga shuncha daqiqada javob berishi kerak
    MAX_DELIVERY_KM = _env_float("MAX_DELIVERY_KM", 15.0)                  # shundan uzoqqa yetkazib berilmaydi
    DELIVERY_BASE_FEE = _env_int("DELIVERY_BASE_FEE", 5000)                # so'm
    DELIVERY_FEE_PER_KM = _env_int("DELIVERY_FEE_PER_KM", 1500)
    DELIVERY_FEE_MAX = _env_int("DELIVERY_FEE_MAX", 30000)
    DISPATCH_MAX_OPTIONS = 8                                               # ro'yxatda ko'rsatiladigan dorixonalar soni
    MAX_ADDRESSES_PER_USER = 10
    GEO_DEFAULT_LAT = _env_float("GEO_DEFAULT_LAT", 41.311081)             # xarita boshlang'ich markazi (Toshkent)
    GEO_DEFAULT_LNG = _env_float("GEO_DEFAULT_LNG", 69.240562)
    GEO_COUNTRY_CODES = os.environ.get("GEO_COUNTRY_CODES", "uz")           # manzil qidirishni shu davlat bilan cheklash
    GEO_NOMINATIM_URL = os.environ.get("GEO_NOMINATIM_URL", "https://nominatim.openstreetmap.org")   # geocoding (brauzerdan chaqiriladi)

    # --- Smart navbat va fon vazifalari ---
    SCHEDULER_ENABLED = _env_bool("SCHEDULER_ENABLED", True)               # ilova ichidagi fon oqimi (production'da alohida worker tavsiya etiladi)
    SCHEDULER_INTERVAL_SECONDS = _env_int("SCHEDULER_INTERVAL_SECONDS", 15)
    QUEUE_T1_MINUTES = _env_int("QUEUE_T1_MINUTES", 30)                    # 1-so'rov: qabuldan 30 daqiqa oldin
    QUEUE_T2_MINUTES = _env_int("QUEUE_T2_MINUTES", 20)                    # 2-so'rov: qabuldan 20 daqiqa oldin
    QUEUE_T2_RESPONSE_MINUTES = _env_int("QUEUE_T2_RESPONSE_MINUTES", 5)   # 2-so'rovga javob muddati
    QUEUE_OFFER_SECONDS = _env_int("QUEUE_OFFER_SECONDS", 120)             # navbat taklifiga javob muddati (2 daqiqa)
    QUEUE_MAX_CANDIDATES = _env_int("QUEUE_MAX_CANDIDATES", 5)             # bitta bo'shagan vaqt uchun nechta bemorga taklif qilinadi
    QUEUE_MIN_LEAD_MINUTES = _env_int("QUEUE_MIN_LEAD_MINUTES", 3)         # bo'shagan vaqtgacha kamida shuncha daqiqa bo'lsa taklif qilinadi
    NOTIFY_WEBHOOK_URL = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip() # ixtiyoriy: SMS/Telegram botga ulash uchun (README)

    # --- Rate limiting (Flask-Limiter) ---
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    # --- Logging ---
    LOG_TO_FILE = True
    LOG_DIR = str(ROOT / "instance" / "logs")
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
    TRUST_PROXY = _env_bool("TRUST_PROXY", False)    # nginx/proxy orqasida ishlatilsa True qiling

    @classmethod
    def finalize(cls, config):
        """app.config to'liq yig'ilgandan keyin chaqiriladi: kalit tekshiruvi va database parametrlari."""
        if str(config["SQLALCHEMY_DATABASE_URI"]).startswith("sqlite"):
            # SQLite: bir vaqtda yozishda "database is locked" bo'lmasligi uchun kutish vaqti
            config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"timeout": 20}})
        else:
            config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"pool_pre_ping": True})


class DevelopmentConfig(BaseConfig):
    DEBUG = _env_bool("FLASK_DEBUG", True)

    @classmethod
    def finalize(cls, config):
        super().finalize(config)
        key = str(config.get("SECRET_KEY") or "")
        if key.lower() in _PLACEHOLDER_KEYS or len(key) < 16:
            config["SECRET_KEY"] = _dev_secret_key()


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", True)   # faqat HTTPS orqali
    REMEMBER_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", True)

    @classmethod
    def finalize(cls, config):
        super().finalize(config)
        key = str(config.get("SECRET_KEY") or "")
        if key.lower() in _PLACEHOLDER_KEYS or len(key) < 32:
            raise RuntimeError(
                "Production rejimida SECRET_KEY majburiy (kamida 32 belgi). .env faylida SECRET_KEY ni to'ldiring. "
                "Kalit yaratish: python -c \"import secrets; print(secrets.token_hex(32))\"")


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "test-secret-key-faqat-testlar-uchun-0123456789abcdef"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    SEED_ON_START = False
    SCHEDULER_ENABLED = False       # testlarda fon oqimi yo'q: tick() to'g'ridan-to'g'ri, vaqt bilan chaqiriladi
    NOTIFY_WEBHOOK_URL = ""
    LOG_TO_FILE = False
    ANTHROPIC_API_KEY = ""          # testlar hech qachon haqiqiy API'ga murojaat qilmasin


_CONFIGS = {"development": DevelopmentConfig, "production": ProductionConfig, "testing": TestingConfig}


def get_config(name=None):
    name = (name or os.environ.get("APP_ENV") or "development").strip().lower()
    if name not in _CONFIGS:
        raise ValueError(f"Noma'lum APP_ENV: {name!r}. Mumkin: {', '.join(_CONFIGS)}")
    return _CONFIGS[name]


# Eski kod bilan moslik uchun
Config = DevelopmentConfig
