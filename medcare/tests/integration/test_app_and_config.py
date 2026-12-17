"""Ilova ishga tushishi, konfiguratsiya, database yaratilishi, xavfsizlik sarlavhalari."""
import pytest
from sqlalchemy import inspect

from app import create_app
from app.extensions import db


def test_app_initializes_and_creates_tables(app):
    with app.app_context():
        tables = set(inspect(db.engine).get_table_names())
    for name in ("users", "doctors", "appointments", "reviews", "orders", "order_items", "medicines",
                 "ai_conversations", "ai_messages", "audit_logs"):
        assert name in tables, f"{name} jadvali yaratilmadi"


def test_database_has_new_indexes(app):
    with app.app_context():
        idx = {i["name"] for i in inspect(db.engine).get_indexes("appointments")}
        idx_rev = {i["name"] for i in inspect(db.engine).get_indexes("reviews")}
    assert "uq_appt_active_slot" in idx
    assert "uq_review_user_doctor" in idx_rev


def test_production_requires_secret_key(tmp_path):
    base = {"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SEED_ON_START": False, "LOG_TO_FILE": False,
            "UPLOAD_FOLDER": str(tmp_path / "up")}
    for bad in ("", "bu-yerga-uzun-tasodifiy-matn-yozing", "short"):
        with pytest.raises(RuntimeError):
            create_app("production", overrides={**base, "SECRET_KEY": bad})


def test_production_accepts_strong_key_and_disables_debug(tmp_path):
    application = create_app("production", overrides={
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SEED_ON_START": False, "LOG_TO_FILE": False,
        "UPLOAD_FOLDER": str(tmp_path / "up"), "SECRET_KEY": "x" * 40})
    assert application.config["DEBUG"] is False
    assert application.config["SESSION_COOKIE_SECURE"] is True


def test_development_never_uses_placeholder_key(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "ROOT", tmp_path)          # .dev_secret_key haqiqiy loyiha papkasiga yozilmasin
    application = create_app("development", overrides={
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SEED_ON_START": False, "LOG_TO_FILE": False,
        "UPLOAD_FOLDER": str(tmp_path / "up"), "SECRET_KEY": "bu-yerga-uzun-tasodifiy-matn-yozing"})
    key = application.config["SECRET_KEY"]
    assert key != "bu-yerga-uzun-tasodifiy-matn-yozing" and len(key) >= 32


def test_unknown_env_rejected():
    with pytest.raises(ValueError):
        create_app("staging-xyz")


def test_security_headers_present(app, world):
    r = app.test_client().get("/")
    assert r.status_code == 200
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "Referrer-Policy" in r.headers


def test_logged_in_pages_not_cached(patient_a):
    r = patient_a.get("/profile")
    assert r.status_code == 200
    assert r.headers.get("Cache-Control") == "no-store"


def test_404_and_405_pages(app, world):
    c = app.test_client()
    assert c.get("/bunday-sahifa-yoq").status_code == 404
    assert c.get("/logout").status_code == 405        # logout GET orqali ishlamaydi


def test_json_endpoints_return_json_errors(patient_a):
    r = patient_a.post("/ai/send", json={"message": ""})
    assert r.status_code == 400 and "error" in r.get_json()
