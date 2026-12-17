"""Admin paneli: shifokor CRUD, jadvalni saqlab qolish, o'chirish cheklovlari, mutaxassislik/reklama, CSV, audit."""
from datetime import time

from app.extensions import db
from app.models import (Advertisement, Appointment, AuditLog, Doctor, DoctorSchedule, Specialty, User)
from tests.conftest import tomorrow


def _doctor_form(world, doctor_id=None, **over):
    data = {"first_name": "Yangi", "last_name": "Shifokor", "specialty_id": world["spec"], "clinic_id": "",
            "experience": 5, "price": 150000, "bio": "Tajribali", "is_active": "on",
            "days": [0, 1, 2, 3, 4], "start": "09:00", "end": "17:00", "orig_start": "09:00", "orig_end": "17:00"}
    if doctor_id:
        data["id"] = doctor_id
    data.update(over)
    return data


def _appt(app, world, doctor_id):
    with app.app_context():
        db.session.add(Appointment(user_id=world["pat_a"], doctor_id=doctor_id, date=tomorrow(), time=time(10, 0), duration_minutes=30,
                                   patient_name="=cmd|' /C calc'!A0", phone="+998901112233", kind="clinic", status="pending"))
        db.session.commit()


def test_admin_creates_doctor_with_account_and_schedule(app, world, admin_client):
    r = admin_client.post("/admin/doctors/save", data=_doctor_form(world))
    assert r.status_code == 302
    with app.app_context():
        d = Doctor.query.filter_by(first_name="Yangi").one()
        assert d.user_id is not None and db.session.get(User, d.user_id).role == "doctor"
        assert sorted(s.weekday for s in d.schedules) == [0, 1, 2, 3, 4]


def test_admin_edit_does_not_wipe_custom_schedule(app, world, admin_client):
    """Eski xato: admin shifokorni tahrirlasa, shifokor o'zi kiritgan kunma-kun jadval o'chib ketardi."""
    with app.app_context():
        DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]).delete()
        db.session.add_all([DoctorSchedule(doctor_id=world["doc_a"], weekday=0, start_time=time(9), end_time=time(12)),
                            DoctorSchedule(doctor_id=world["doc_a"], weekday=1, start_time=time(14), end_time=time(18))])
        db.session.commit()
    form = _doctor_form(world, doctor_id=world["doc_a"], first_name="Ali-yangi", days=[0, 1], start="09:00", end="12:00",
                        orig_start="09:00", orig_end="12:00")                  # vaqt O'ZGARMAGAN
    admin_client.post("/admin/doctors/save", data=form)
    with app.app_context():
        rows = sorted((s.weekday, s.start_time, s.end_time) for s in DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]))
        assert rows == [(0, time(9), time(12)), (1, time(14), time(18))]
        assert db.session.get(Doctor, world["doc_a"]).first_name == "Ali-yangi"


def test_admin_changing_times_or_days_updates_schedule(app, world, admin_client):
    form = _doctor_form(world, doctor_id=world["doc_a"], days=[0, 1], start="10:00", end="14:00",
                        orig_start="09:00", orig_end="17:00")
    admin_client.post("/admin/doctors/save", data=form)
    with app.app_context():
        rows = sorted((s.weekday, s.start_time, s.end_time) for s in DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]))
        assert rows == [(0, time(10), time(14)), (1, time(10), time(14))]


def test_admin_schedule_change_blocked_when_it_orphans_appointments(app, world, admin_client):
    _appt(app, world, world["doc_a"])
    weekday = tomorrow().weekday()
    other = [d for d in range(7) if d != weekday]
    admin_client.post("/admin/doctors/save", data=_doctor_form(world, doctor_id=world["doc_a"], days=other, first_name="O'zgargan"))
    with app.app_context():
        assert DoctorSchedule.query.filter_by(doctor_id=world["doc_a"], weekday=weekday).count() == 1   # jadval buzilmadi
        assert db.session.get(Doctor, world["doc_a"]).first_name == "Ali"                                 # hech narsa saqlanmadi


def test_admin_doctor_validation(app, world, admin_client):
    for bad in (_doctor_form(world, first_name=""), _doctor_form(world, start="18:00", end="09:00"),
                _doctor_form(world, start="xx"), _doctor_form(world, days=[9]), _doctor_form(world, specialty_id=99999)):
        assert admin_client.post("/admin/doctors/save", data=bad).status_code == 302
    with app.app_context():
        assert Doctor.query.count() == 2
    assert admin_client.post("/admin/doctors/save", data=_doctor_form(world, doctor_id=99999)).status_code == 404


def test_doctor_with_appointments_cannot_be_deleted(app, world, admin_client):
    _appt(app, world, world["doc_a"])
    admin_client.post(f"/admin/doctors/{world['doc_a']}/delete")
    with app.app_context():
        assert db.session.get(Doctor, world["doc_a"]) is not None
        assert Appointment.query.count() == 1


def test_doctor_without_appointments_can_be_deleted(app, world, admin_client):
    admin_client.post(f"/admin/doctors/{world['doc_b']}/delete")
    with app.app_context():
        assert db.session.get(Doctor, world["doc_b"]) is None
        assert AuditLog.query.filter_by(action="doctor_delete").count() == 1


def test_deactivating_doctor_warns_but_keeps_appointments(app, world, admin_client):
    _appt(app, world, world["doc_a"])
    admin_client.post(f"/admin/doctors/{world['doc_a']}/toggle")
    with app.app_context():
        assert db.session.get(Doctor, world["doc_a"]).is_active is False
        assert Appointment.query.filter_by(status="pending").count() == 1


def test_specialties_crud_and_guard(app, world, admin_client):
    admin_client.post("/admin/specialties/save", data={"name": "Urolog", "icon": "fa-kidneys"})
    admin_client.post("/admin/specialties/save", data={"name": "urolog", "icon": "fa-x-y"})         # takror (katta-kichik harf farqsiz)
    admin_client.post("/admin/specialties/save", data={"name": "Xato", "icon": "<script>"})         # noto'g'ri ikonka
    admin_client.post("/admin/specialties/save", data={"name": "", "icon": ""})
    with app.app_context():
        assert sorted(s.name for s in Specialty.query.all()) == ["Terapevt", "Urolog"]
    admin_client.post(f"/admin/specialties/{world['spec']}/delete")                                  # shifokorlar bor
    with app.app_context():
        assert db.session.get(Specialty, world["spec"]) is not None
        uro = Specialty.query.filter_by(name="Urolog").one().id
    admin_client.post(f"/admin/specialties/{uro}/delete")
    with app.app_context():
        assert db.session.get(Specialty, uro) is None


def test_ads_reject_dangerous_links(app, world, admin_client):
    for link in ("javascript:alert(1)", "data:text/html,x", "//evil.com", "ftp://x.com"):
        admin_client.post("/admin/ads/save", data={"title": "Reklama", "text": "t", "link": link})
    with app.app_context():
        assert Advertisement.query.count() == 0
    admin_client.post("/admin/ads/save", data={"title": "Yaxshi", "text": "t", "link": "/doctors"})
    admin_client.post("/admin/ads/save", data={"title": "Tashqi", "text": "t", "link": "https://example.com/x"})
    with app.app_context():
        assert Advertisement.query.count() == 2


def test_ad_with_stored_dangerous_link_is_neutralized_on_homepage(app, world):
    with app.app_context():
        db.session.add(Advertisement(title="Eski xavfli", text="t", link="javascript:alert(1)", is_active=True))
        db.session.commit()
    html = app.test_client().get("/").get_data(as_text=True)
    assert "javascript:alert" not in html


def test_csv_export_is_injection_safe_and_audited(app, world, admin_client):
    _appt(app, world, world["doc_a"])
    r = admin_client.get("/admin/export/appointments.csv")
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "'=cmd" in body and ",=cmd" not in body
    assert "+998901112233" in body                                       # telefon raqami buzilmaydi
    with app.app_context():
        assert AuditLog.query.filter_by(action="export_csv").count() == 1


def test_admin_actions_are_audited(app, world, admin_client):
    with app.app_context():
        uid = User.query.filter_by(login="patient_b").one().id
    admin_client.post(f"/admin/users/{uid}/toggle")
    with app.app_context():
        entry = AuditLog.query.filter_by(action="user_block").one()
        assert entry.actor_login == "admin_t" and entry.target == f"user:{uid}"
        assert "parol" not in (entry.detail or "").lower()
    assert "user_block" in admin_client.get("/admin/audit").get_data(as_text=True)


def test_admin_cannot_block_admin(app, world, admin_client):
    with app.app_context():
        aid = User.query.filter_by(login="admin_t").one().id
    admin_client.post(f"/admin/users/{aid}/toggle")
    with app.app_context():
        assert db.session.get(User, aid).is_blocked in (False, None)


def test_admin_search_escapes_wildcards(app, world, admin_client):
    html = admin_client.get("/admin/users?q=%25").get_data(as_text=True)
    assert "patient_a" not in html
