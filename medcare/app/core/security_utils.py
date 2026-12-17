"""Xavfsizlik yordamchilari: xavfsiz redirect, parol siyosati, CSV, LIKE qidiruv."""
import re
from urllib.parse import urlsplit

# Telefon raqami (forms.py va qabul formasi bir xil qoidadan foydalanadi)
PHONE_PATTERN = r"^\+?\d[\d\s\-]{8,16}$"
PHONE_RE = re.compile(PHONE_PATTERN)

_WEAK_PASSWORDS = {
    "12345678", "123456789", "1234567890", "qwerty123", "password1", "password123", "11111111",
    "00000000", "qwertyuiop", "iloveyou1", "admin123", "admin1234", "parol123", "parol1234",
    "medcare123", "abc12345", "qwerty12", "12341234",
}


def is_safe_redirect_path(target):
    """Faqat sayt ichidagi yo'lga (/...) ruxsat beradi.
    Rad etiladi: //evil.com, /\\evil.com (brauzer \\ ni / deb o'qiydi), http://..., javascript:, boshqaruv belgilari."""
    if not target or not isinstance(target, str) or len(target) > 500:
        return False
    if any(ch in target for ch in ("\\", "\r", "\n", "\t", "\x00")):
        return False
    if not target.startswith("/") or target.startswith("//"):
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc


def safe_next(target):
    """Xavfsiz bo'lsa target'ni, aks holda None qaytaradi."""
    return target if is_safe_redirect_path(target) else None


def is_safe_link(url):
    """Reklama havolasi uchun: sayt ichidagi yo'l yoki http(s) manzil. javascript:, data: va boshqalar rad etiladi."""
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    if is_safe_redirect_path(url):
        return True
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc) and not any(c in url for c in ("\r", "\n", "\t", " "))


def password_error(password):
    """Parol talablariga mos kelmasa, o'zbekcha xato matni; mos kelsa None."""
    if not isinstance(password, str) or len(password) < 8:
        return "Parol kamida 8 belgidan iborat bo'lsin."
    if len(password) > 128:
        return "Parol 128 belgidan oshmasin."
    if not re.search(r"[A-Za-z\u0400-\u04FF]", password) or not re.search(r"\d", password):
        return "Parolda kamida bitta harf va bitta raqam bo'lsin."
    if password.lower() in _WEAK_PASSWORDS:
        return "Bu parol juda oddiy. Boshqa parol tanlang."
    return None


def csv_safe(value):
    """CSV injection himoyasi: Excel '=', '+', '-', '@' bilan boshlangan matnni formula deb bajarmasligi uchun."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def like_escape(text):
    """LIKE qidiruvda % va _ belgilarini oddiy belgi qiladi (ilike(..., escape='\\\\') bilan ishlating)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
