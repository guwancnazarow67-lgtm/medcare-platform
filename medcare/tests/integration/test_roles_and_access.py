"""Rol asosidagi kirish nazorati: foydalanuvchi / shifokor / admin va ularning panellari."""

from app.extensions import db
from app.models import Appointment, DoctorSchedule
from tests.conftest import tomorrow
from datetime import time


def _create_appt(app, user_id, doctor_id, at=time(10, 0), status="pending", day=None):
    with app.app_context():
        a = Appointment(user_id=user_id, doctor_id=doctor_id, date=day or tomorrow(), time=at, duration_minutes=30,
                        kind="clinic", patient_name="Bemor", phone="+998901112233", status=status)
        db.session.add(a)
        db.session.commit()
        return a.id


def _get_endpoints(app, prefix):
    return [r for r in app.url_map.iter_rules() if r.endpoint.startswith(prefix) and "GET" in r.methods and not r.arguments]


def test_doctor_panel_requires_login(app, world):
    c = app.test_client()
    rules = _get_endpoints(app, "doctor_panel.")
    assert rules
    for rule in rules:
        r = c.get(rule.rule)
        assert r.status_code == 302 and "/login" in r.headers["Location"], rule.rule


def test_doctor_panel_forbidden_for_user_and_admin(app, world, patient_a, admin_client):
    for client in (patient_a, admin_client):
        for rule in _get_endpoints(app, "doctor_panel."):
            assert client.get(rule.rule).status_code == 403, rule.rule


def test_doctor_panel_pages_open_for_doctor(app, world, doctor_a):
    for rule in _get_endpoints(app, "doctor_panel."):
        assert doctor_a.get(rule.rule).status_code == 200, rule.rule


def test_doctor_panel_post_routes_protected(app, world, patient_a):
    assert patient_a.post("/doctor-panel/schedule", data={"weekday": 1, "start": "09:00", "end": "12:00"}).status_code == 403
    assert patient_a.post("/doctor-panel/schedule/slot", data={"slot_minutes": 20}).status_code == 403


def test_admin_requires_admin_role(app, world, patient_a, doctor_a, admin_client):
    admin_rules = _get_endpoints(app, "admin.")
    assert len(admin_rules) >= 10
    anon = app.test_client()
    for rule in admin_rules:
        if rule.endpoint == "admin.login":
            continue
        for client in (anon, patient_a, doctor_a):
            r = client.get(rule.rule)
            assert r.status_code == 302 and "/admin/login" in r.headers["Location"], rule.rule
        if "csv" not in rule.rule:
            assert admin_client.get(rule.rule).status_code == 200, rule.rule


def test_admin_post_routes_protected(app, world, patient_a):
    assert patient_a.post("/admin/users/1/toggle").status_code == 302
    assert patient_a.post("/admin/doctors/save", data={"first_name": "X", "last_name": "Y"}).status_code == 302
    with app.app_context():
        from app.models import Doctor
        assert Doctor.query.count() == 2                                # begona doktor qo'shilmadi


def test_doctor_sees_only_own_appointments(app, world, doctor_a):
    _create_appt(app, world["pat_a"], world["doc_a"], time(10, 0))
    _create_appt(app, world["pat_b"], world["doc_b"], time(11, 0))
    html = doctor_a.get("/doctor-panel/appointments").get_data(as_text=True)
    assert "10:00" in html and "11:00" not in html


def test_doctor_cannot_manage_other_doctors_appointment(app, world, doctor_a):
    foreign = _create_appt(app, world["pat_b"], world["doc_b"])
    assert doctor_a.post(f"/appointments/{foreign}/status", data={"status": "confirmed"}).status_code == 403
    assert doctor_a.post(f"/appointments/{foreign}/cancel").status_code == 403
    with app.app_context():
        assert db.session.get(Appointment, foreign).status == "pending"


def test_patient_cannot_touch_others_appointment(app, world, patient_b):
    appt = _create_appt(app, world["pat_a"], world["doc_a"])
    assert patient_b.post(f"/appointments/{appt}/cancel").status_code == 403
    assert patient_b.post(f"/appointments/{appt}/reschedule", data={"date": tomorrow().isoformat(), "time": "11:00"}).status_code == 403


def test_doctor_cannot_delete_other_doctors_schedule(app, world, doctor_a):
    with app.app_context():
        foreign_row = DoctorSchedule.query.filter_by(doctor_id=world["doc_b"]).first().id
    assert doctor_a.post(f"/doctor-panel/schedule/{foreign_row}/delete").status_code == 403
    with app.app_context():
        assert db.session.get(DoctorSchedule, foreign_row) is not None


def test_user_without_doctor_profile_gets_403(app, world):
    from tests.conftest import make_user, login_client
    with app.app_context():
        make_user("orphan_doc", "doctor")
        db.session.commit()
    c = login_client(app, "orphan_doc")
    assert c.get("/doctor-panel/").status_code == 403


def test_ai_and_orders_require_login(app, world):
    c = app.test_client()
    assert c.get("/ai/").status_code == 302
    assert c.get("/pharmacy/orders").status_code == 302
    r = c.post("/ai/send", json={"message": "salom"})
    assert r.status_code == 401 and r.get_json()["error"]


def test_admin_and_doctor_get_explanation_when_opening_booking_page(app, world, admin_client, doctor_a):
    r = admin_client.get("/appointments/", follow_redirects=True)
    assert r.status_code == 200 and "Admin hisobi bilan qabulga yozilib bo'lmaydi" in r.get_data(as_text=True)
    r = doctor_a.get("/appointments/", follow_redirects=True)
    assert r.status_code == 200 and "Shifokor hisobi bilan qabulga yozilib bo'lmaydi" in r.get_data(as_text=True)


def test_doctor_page_shows_disabled_booking_button_for_admin(app, world, admin_client, patient_a):
    assert "disabled" in admin_client.get(f"/doctors/{world['doc_a']}").get_data(as_text=True)
    html = patient_a.get(f"/doctors/{world['doc_a']}").get_data(as_text=True)
    assert "appointments/?doctor=" in html
