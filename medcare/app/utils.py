"""Kichik yordamchi funksiyalar."""
import os
import uuid
import secrets
from datetime import datetime
from urllib.parse import urlsplit

from flask import current_app, request, redirect, url_for
from sqlalchemy import func

from .core.security_utils import safe_next, is_safe_redirect_path   # noqa: F401  (eski importlar ishlashi uchun)
from .extensions import db


def now_local():
    """Server mahalliy vaqti (qabul vaqtlari shu vaqt bo'yicha tekshiriladi). Testlarda almashtirish oson bo'lsin deb alohida."""
    return datetime.now()


def save_image(file, prefix):
    """Rasmni tekshirib saqlaydi (kengaytma + haqiqiy rasm imzosi). Fayl nomini qaytaradi."""
    if not file or not file.filename or "." not in file.filename:
        return None
    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in current_app.config["ALLOWED_IMAGES"]:
        return None
    head = file.stream.read(12)
    file.stream.seek(0)
    ok = (head.startswith(b"\x89PNG") or head[:3] == b"\xff\xd8\xff" or head[:6] in (b"GIF87a", b"GIF89a")
          or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"))
    if not ok:
        return None
    name = f"{prefix}_{uuid.uuid4().hex[:12]}.{ext}"        # foydalanuvchi bergan fayl nomi ishlatilmaydi
    file.save(os.path.join(current_app.config["UPLOAD_FOLDER"], name))
    return name


def make_login(prefix):
    """Takrorlanmaydigan login yaratadi: user_10025, doc_10026 ..."""
    from .models import User
    n = 10000 + (db.session.query(func.max(User.id)).scalar() or 0) + 1
    while User.query.filter_by(login=f"{prefix}_{n}").first():
        n += 1
    return f"{prefix}_{n}"


def gen_password():
    return secrets.token_urlsafe(7)


def to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def redirect_back(default_endpoint, **values):
    """Oldingi sahifaga qaytaradi, lekin FAQAT shu saytning o'z sahifasiga (referrer soxtalashtirilgan bo'lsa ham xavfsiz)."""
    ref = request.referrer
    if ref:
        parts = urlsplit(ref)
        if parts.netloc == request.host:
            path = parts.path + (("?" + parts.query) if parts.query else "")
            if is_safe_redirect_path(path):
                return redirect(path)
    return redirect(url_for(default_endpoint, **values))


def home_endpoint_for(user):
    """Rolga mos bosh sahifa endpointi: admin/shifokor/dorixona/kuryer — o'z paneli, bemor — bosh sahifa."""
    return {"admin": "admin.dashboard", "doctor": "doctor_panel.dashboard", "pharmacy": "pharmacy_panel.dashboard",
            "courier": "courier_panel.dashboard"}.get(getattr(user, "role", None), "main.index")
