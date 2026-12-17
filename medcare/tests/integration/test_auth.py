"""Ro'yxatdan o'tish, kirish, chiqish, bloklash, xavfsiz redirect, CSRF, rate limit."""
import re

from app.extensions import db
from app.models import User
from tests.conftest import PASSWORD, csrf_token


def _register(client, **over):
    data = {"first_name": "Ali", "last_name": "Valiyev", "phone": "+998 90 555 11 22",
            "password": "Salomat2026", "confirm": "Salomat2026", **over}
    return client.post("/register", data=data)


def test_register_success_and_login_created(app, world):
    c = app.test_client()
    r = _register(c)
    assert r.status_code == 302
    with app.app_context():
        u = User.query.filter_by(phone="+998 90 555 11 22").first()
        assert u is not None and u.role == "user" and u.password_hash != "Salomat2026"


def test_register_rejects_weak_password_and_duplicates(app, world):
    c = app.test_client()
    assert _register(c, password="12345678", confirm="12345678").status_code == 200
    assert _register(c, password="onlyletters", confirm="onlyletters").status_code == 200
    assert _register(c, confirm="boshqa1234").status_code == 200        # parollar mos emas
    with app.app_context():
        assert User.query.filter_by(phone="+998 90 555 11 22").first() is None
    assert _register(c).status_code == 302
    assert _register(app.test_client()).status_code == 200              # shu telefon qayta ro'yxatdan o'tmaydi


def test_login_wrong_password_and_unknown_user(app, world):
    c = app.test_client()
    assert c.post("/login", data={"login": "patient_a", "password": "xato-parol1"}).status_code == 200
    assert c.post("/login", data={"login": "yoq_odam", "password": PASSWORD}).status_code == 200
    assert c.get("/profile").status_code == 302                          # kira olmadi


def test_admin_cannot_login_through_user_form(app, world):
    r = app.test_client().post("/login", data={"login": "admin_t", "password": PASSWORD})
    assert r.status_code == 200


def test_logout_requires_post(patient_a):
    assert patient_a.get("/logout").status_code == 405
    assert patient_a.get("/profile").status_code == 200                  # GET chiqarmadi
    assert patient_a.post("/logout").status_code == 302
    assert patient_a.get("/profile").status_code == 302                  # endi kirmagan


def test_logout_button_is_post_form(patient_a):
    html = patient_a.get("/").get_data(as_text=True)
    assert re.search(r'<form[^>]+method="post"[^>]+action="/logout"', html)


def test_blocked_user_cannot_login_and_is_kicked_out(app, world, patient_a, admin_client):
    assert patient_a.get("/profile").status_code == 200
    with app.app_context():
        uid = User.query.filter_by(login="patient_a").first().id
    assert admin_client.post(f"/admin/users/{uid}/toggle").status_code == 302
    assert patient_a.get("/profile").status_code == 302                  # mavjud sessiya ham to'xtadi
    r = app.test_client().post("/login", data={"login": "patient_a", "password": PASSWORD})
    assert r.status_code == 200


def test_open_redirect_is_blocked(app, world):
    for evil in ("//evil.com", "/\\evil.com", "https://evil.com", "javascript:alert(1)"):
        c = app.test_client()
        r = c.post("/login?next=" + evil, data={"login": "patient_a", "password": PASSWORD})
        assert r.status_code == 302
        assert "evil.com" not in r.headers["Location"] and not r.headers["Location"].startswith("//")


def test_safe_next_is_followed(app, world):
    r = app.test_client().post("/login?next=/pharmacy/orders", data={"login": "patient_a", "password": PASSWORD})
    assert r.headers["Location"].endswith("/pharmacy/orders")


def test_change_password_policy(app, world, patient_a):
    r = patient_a.post("/profile/password", data={"old": PASSWORD, "new": "12345678", "confirm": "12345678"}, follow_redirects=True)
    assert "oddiy" in r.get_data(as_text=True) or "harf" in r.get_data(as_text=True)
    patient_a.post("/profile/password", data={"old": PASSWORD, "new": "Yangi2026x", "confirm": "Yangi2026x"})
    c = app.test_client()
    assert c.post("/login", data={"login": "patient_a", "password": "Yangi2026x"}).status_code == 302


def test_csrf_blocks_post_without_token(csrf_app):
    c = csrf_app.test_client()
    assert c.post("/login", data={"login": "x", "password": "y"}).status_code == 400
    assert c.post("/register", data={}).status_code == 400


def test_csrf_logout_needs_token(csrf_app):
    with csrf_app.app_context():
        from tests.conftest import make_user
        make_user("csrf_user")
        db.session.commit()
    c = csrf_app.test_client()
    tok = csrf_token(c, "/login")
    r = c.post("/login", data={"login": "csrf_user", "password": PASSWORD, "csrf_token": tok})
    assert r.status_code == 302
    assert c.post("/logout").status_code == 400                           # tokensiz chiqish rad etiladi
    tok = csrf_token(c, "/")
    assert c.post("/logout", data={"csrf_token": tok}).status_code == 302


def test_login_rate_limit_blocks_bruteforce(limited_app):
    with limited_app.app_context():
        from tests.conftest import make_user
        make_user("victim")
        db.session.commit()
    c = limited_app.test_client()
    codes = [c.post("/login", data={"login": "victim", "password": "noto-g'ri1"}).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and 429 in codes[5:]
    # to'g'ri parol ham blok davomida o'tmaydi
    assert c.post("/login", data={"login": "victim", "password": PASSWORD}).status_code == 429


def test_admin_login_rate_limited_and_audited(limited_app):
    with limited_app.app_context():
        from tests.conftest import make_user
        make_user("boss", "admin")
        db.session.commit()
    c = limited_app.test_client()
    codes = [c.post("/admin/login", data={"login": "boss", "password": "xato-parol1"}).status_code for _ in range(6)]
    assert 429 in codes
    with limited_app.app_context():
        from app.models import AuditLog
        assert AuditLog.query.filter_by(action="admin_login_failed").count() >= 5
