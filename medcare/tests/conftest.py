"""Umumiy test sozlamalari. Har bir test ALOHIDA vaqtinchalik database (tmp_path) bilan ishlaydi —
haqiqiy instance/medcare.db ga umuman tegilmaydi."""
import itertools
import re
from datetime import date, time, timedelta

import pytest

from app import create_app
from app.extensions import db, limiter
from app.models import User, Specialty, Doctor, DoctorSchedule, Medicine, MedicineCategory, Pharmacy

PASSWORD = "Parol1234"
_phone_counter = itertools.count(1000000)


def make_app(tmp_path, **extra):
    overrides = {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
                 "UPLOAD_FOLDER": str(tmp_path / "uploads"), **extra}
    return create_app("testing", overrides=overrides)


def _dispose(application):
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def app(tmp_path):
    application = make_app(tmp_path)
    yield application
    _dispose(application)


@pytest.fixture()
def csrf_app(tmp_path):
    """CSRF himoyasi YOQILGAN ilova."""
    application = make_app(tmp_path, WTF_CSRF_ENABLED=True)
    yield application
    _dispose(application)


@pytest.fixture()
def limited_app(tmp_path):
    """Rate limiting YOQILGAN ilova."""
    application = make_app(tmp_path, RATELIMIT_ENABLED=True)
    limiter.reset()
    yield application
    limiter.reset()
    _dispose(application)


def make_user(login, role="user", password=PASSWORD):
    u = User(login=login, first_name="Test", last_name=login.capitalize(), phone=f"+99890{next(_phone_counter)}", role=role)
    u.set_password(password)
    db.session.add(u)
    db.session.flush()
    return u


@pytest.fixture()
def world(app):
    """Asosiy ma'lumotlar: admin, 2 bemor, 2 shifokor (har kuni 09:00-17:00), 2 dori (biri retseptli). ID'lar qaytariladi."""
    with app.app_context():
        spec = Specialty(name="Terapevt", icon="fa-stethoscope")
        db.session.add(spec)
        db.session.flush()
        admin = make_user("admin_t", "admin")
        pat_a, pat_b = make_user("patient_a"), make_user("patient_b")
        doc_a_user, doc_b_user = make_user("doctor_a", "doctor"), make_user("doctor_b", "doctor")
        docs = []
        for user, name in ((doc_a_user, "Ali"), (doc_b_user, "Vali")):
            d = Doctor(user_id=user.id, first_name=name, last_name="Tibbiy", specialty_id=spec.id, price=100000,
                       slot_minutes=30, is_active=True)
            db.session.add(d)
            db.session.flush()
            for wd in range(7):
                db.session.add(DoctorSchedule(doctor_id=d.id, weekday=wd, start_time=time(9), end_time=time(17)))
            docs.append(d)
        cat, ph = MedicineCategory(name="Og'riq qoldiruvchi"), Pharmacy(name="Dorixona 1")
        db.session.add_all([cat, ph])
        db.session.flush()
        med = Medicine(name="Paratsetamol", price=5000, stock=5, category_id=cat.id, pharmacy_id=ph.id, requires_prescription=False)
        med_rx = Medicine(name="Antibiotik", price=20000, stock=10, category_id=cat.id, pharmacy_id=ph.id, requires_prescription=True)
        db.session.add_all([med, med_rx])
        db.session.commit()
        return {"spec": spec.id, "admin": admin.id, "pat_a": pat_a.id, "pat_b": pat_b.id,
                "doc_a": docs[0].id, "doc_b": docs[1].id, "doc_a_user": doc_a_user.id,
                "med": med.id, "med_rx": med_rx.id}


def login_client(application, login, admin=False):
    c = application.test_client()
    r = c.post("/admin/login" if admin else "/login", data={"login": login, "password": PASSWORD})
    assert r.status_code == 302, f"{login} kira olmadi (status {r.status_code})"
    return c


@pytest.fixture()
def patient_a(app, world):
    return login_client(app, "patient_a")


@pytest.fixture()
def patient_b(app, world):
    return login_client(app, "patient_b")


@pytest.fixture()
def doctor_a(app, world):
    return login_client(app, "doctor_a")


@pytest.fixture()
def doctor_b(app, world):
    return login_client(app, "doctor_b")


@pytest.fixture()
def admin_client(app, world):
    return login_client(app, "admin_t", admin=True)


def tomorrow():
    return date.today() + timedelta(days=1)


def book_form(doctor_id, day=None, at="10:00", name="Test Bemor", phone="+998 90 123 45 67"):
    return {"doctor_id": doctor_id, "date": (day or tomorrow()).isoformat(), "time": at, "name": name,
            "phone": phone, "kind": "clinic", "note": ""}


def csrf_token(client, url="/login"):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
