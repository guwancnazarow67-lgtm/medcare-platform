"""Rollarga qarab sahifalarni himoyalash."""
from functools import wraps
from flask import abort
from flask_login import current_user, login_required


def roles_required(*roles):
    """Faqat ko'rsatilgan rollar kira oladi, boshqalarga 403 xatosi."""
    def deco(f):
        @wraps(f)
        @login_required
        def wrapper(*a, **k):
            if current_user.role not in roles:
                abort(403)
            return f(*a, **k)
        return wrapper
    return deco


admin_required = roles_required("admin")
staff_required = roles_required("admin", "doctor")
