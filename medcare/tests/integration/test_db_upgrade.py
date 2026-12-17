"""Mavjud (eski sxemali) database'ni yangilash: ma'lumot yo'qolmasligi, takroriy sharhlar zaxiralanishi."""
import sqlite3

import pytest
from sqlalchemy import inspect

from app.extensions import db
from tests.conftest import make_app, _dispose

pytestmark = pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 35, 0), reason="SQLite DROP COLUMN uchun 3.35+ kerak")


def _make_legacy_db(tmp_path):
    """Yangi database yaratib, undan yangi ustun/indekslarni olib tashlab, eski loyiha database'ini taqlid qiladi."""
    app = make_app(tmp_path)
    with app.app_context():
        raw = db.engine.raw_connection()
        cur = raw.cursor()
        for stmt in ("DROP INDEX uq_review_user_doctor", "DROP INDEX uq_appt_active_slot", "DROP INDEX ix_appt_doctor_date",
                     "ALTER TABLE appointments DROP COLUMN duration_minutes", "ALTER TABLE ai_messages DROP COLUMN source"):
            cur.execute(stmt)
        cur.execute("INSERT INTO users(id, login, first_name, last_name, password_hash, role) VALUES (1, 'u1', 'A', 'B', 'x', 'user'), (2, 'doc', 'D', 'D', 'x', 'doctor')")
        cur.execute("INSERT INTO doctors(id, user_id, first_name, last_name, slot_minutes, is_active) VALUES (1, 2, 'D', 'D', 45, 1)")
        cur.execute("INSERT INTO appointments(user_id, doctor_id, date, time, status) VALUES (1, 1, '2030-01-07', '10:00:00', 'pending')")
        cur.execute("INSERT INTO reviews(user_id, doctor_id, rating, text) VALUES (1, 1, 5, 'eski'), (1, 1, 4, 'yangi')")
        raw.commit()
        raw.close()
    _dispose(app)


def test_upgrade_preserves_data_and_adds_schema(tmp_path):
    _make_legacy_db(tmp_path)
    app = make_app(tmp_path)                     # ishga tushishda upgrade_schema avtomatik bajariladi
    try:
        with app.app_context():
            insp = inspect(db.engine)
            assert "duration_minutes" in {c["name"] for c in insp.get_columns("appointments")}
            assert "source" in {c["name"] for c in insp.get_columns("ai_messages")}
            assert {"uq_appt_active_slot", "ix_appt_doctor_date"} <= {i["name"] for i in insp.get_indexes("appointments")}
            assert "uq_review_user_doctor" in {i["name"] for i in insp.get_indexes("reviews")}
            raw = db.engine.raw_connection()
            cur = raw.cursor()
            assert cur.execute("SELECT duration_minutes FROM appointments").fetchall() == [(45,)]      # eski qabulga davomiylik yozildi
            assert cur.execute("SELECT text FROM reviews").fetchall() == [("yangi",)]                   # eng oxirgisi qoldi
            assert cur.execute("SELECT text FROM reviews_dup_backup").fetchall() == [("eski",)]         # takrori yo'qolmadi, zaxirada
            assert cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2                         # boshqa ma'lumotlar saqlandi
            raw.close()
    finally:
        _dispose(app)


def test_upgrade_is_idempotent(tmp_path):
    _make_legacy_db(tmp_path)
    for _ in range(3):
        app = make_app(tmp_path)
        _dispose(app)
    app = make_app(tmp_path)
    try:
        with app.app_context():
            raw = db.engine.raw_connection()
            assert raw.cursor().execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
            assert raw.cursor().execute("SELECT COUNT(*) FROM reviews_dup_backup").fetchone()[0] == 1
            raw.close()
    finally:
        _dispose(app)
