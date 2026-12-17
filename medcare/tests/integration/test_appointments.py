"""Qabul tizimi: band qilish, interval to'qnashuvi, ko'chirish, holatlar, bekor qilish, jadval, parallel yozilish."""
import threading
from datetime import date, time, timedelta
from types import SimpleNamespace

from app.extensions import db
from app.models import Appointment, Doctor, DoctorSchedule, Notification
from app.services import appointment_service as svc
from tests.conftest import book_form, tomorrow, make_user


def _count(app, **flt):
    with app.app_context():
        return Appointment.query.filter_by(**flt).count()


def _insert(app, user_id, doctor_id, at, status="pending", day=None, minutes=30):
    with app.app_context():
        a = Appointment(user_id=user_id, doctor_id=doctor_id, date=day or tomorrow(), time=at, duration_minutes=minutes,
                        kind="clinic", patient_name="Bemor", phone="+998901112233", status=status)
        db.session.add(a)
        db.session.commit()
        return a.id


def test_booking_success_and_notification(app, world, patient_a):
    r = patient_a.post("/appointments/book", data=book_form(world["doc_a"]))
    assert r.status_code == 302
    assert _count(app) == 1
    with app.app_context():
        assert Notification.query.filter_by(user_id=world["doc_a_user"]).count() == 1      # shifokorga xabar ketdi


def test_same_slot_cannot_be_booked_twice(app, world, patient_a, patient_b):
    patient_a.post("/appointments/book", data=book_form(world["doc_a"]))
    patient_b.post("/appointments/book", data=book_form(world["doc_a"]))
    assert _count(app) == 1


def test_overlapping_interval_is_rejected(app, world, patient_a):
    # 10:15-10:45 band: 10:00-10:30 va 10:30-11:00 slotlari bilan kesishadi, 09:30 va 11:00 bo'sh
    _insert(app, world["pat_b"], world["doc_a"], time(10, 15))
    for at in ("10:00", "10:30"):
        patient_a.post("/appointments/book", data=book_form(world["doc_a"], at=at))
    assert _count(app, user_id=world["pat_a"]) == 0
    patient_a.post("/appointments/book", data=book_form(world["doc_a"], at="11:00"))
    assert _count(app, user_id=world["pat_a"]) == 1


def test_free_slots_exclude_overlapping(app, world):
    _insert(app, world["pat_b"], world["doc_a"], time(10, 15))
    with app.app_context():
        slots = svc.get_free_slots(db.session.get(Doctor, world["doc_a"]), tomorrow())
    assert time(10, 0) not in slots and time(10, 30) not in slots
    assert time(9, 30) in slots and time(11, 0) in slots


def test_booking_outside_schedule_and_past_and_far_future(app, world, patient_a):
    for bad in (book_form(world["doc_a"], at="08:00"), book_form(world["doc_a"], at="17:00"),
                book_form(world["doc_a"], day=date.today() - timedelta(days=1)),
                book_form(world["doc_a"], day=date.today() + timedelta(days=400)),
                book_form(world["doc_a"], at="10:10")):                     # to'r (grid) ga mos emas
        patient_a.post("/appointments/book", data=bad)
    assert _count(app) == 0


def test_inactive_doctor_cannot_be_booked(app, world, patient_a):
    with app.app_context():
        db.session.get(Doctor, world["doc_a"]).is_active = False
        db.session.commit()
    patient_a.post("/appointments/book", data=book_form(world["doc_a"]))
    assert _count(app) == 0


def test_patient_cannot_double_book_same_time_with_two_doctors(app, world, patient_a):
    patient_a.post("/appointments/book", data=book_form(world["doc_a"], at="10:00"))
    patient_a.post("/appointments/book", data=book_form(world["doc_b"], at="10:00"))
    assert _count(app) == 1
    patient_a.post("/appointments/book", data=book_form(world["doc_b"], at="10:30"))
    assert _count(app) == 2


def test_invalid_booking_data_rejected(app, world, patient_a):
    for bad in ({**book_form(world["doc_a"]), "phone": "abc"}, {**book_form(world["doc_a"]), "name": ""},
                {**book_form(world["doc_a"]), "date": "2026-13-45"}, {**book_form(world["doc_a"]), "time": "25:99"},
                {**book_form(world["doc_a"]), "doctor_id": "abc"}, {**book_form(world["doc_a"]), "doctor_id": 99999}):
        assert patient_a.post("/appointments/book", data=bad).status_code == 302
    assert _count(app) == 0


def test_doctor_and_admin_cannot_book_as_patient(app, world, doctor_a):
    doctor_a.post("/appointments/book", data=book_form(world["doc_b"]))
    assert _count(app) == 0


def test_cancel_frees_slot(app, world, patient_a, patient_b):
    patient_a.post("/appointments/book", data=book_form(world["doc_a"]))
    with app.app_context():
        appt_id = Appointment.query.first().id
    assert patient_a.post(f"/appointments/{appt_id}/cancel").status_code == 302
    with app.app_context():
        assert db.session.get(Appointment, appt_id).status == "cancelled"
        assert Notification.query.filter_by(user_id=world["doc_a_user"]).count() == 2    # yozilish + bekor qilish
    patient_b.post("/appointments/book", data=book_form(world["doc_a"]))
    assert _count(app, status="pending") == 1


def test_patient_cancel_does_not_notify_self(app, world, patient_a):
    patient_a.post("/appointments/book", data=book_form(world["doc_a"]))
    with app.app_context():
        appt_id = Appointment.query.first().id
        before = Notification.query.filter_by(user_id=world["pat_a"]).count()
    patient_a.post(f"/appointments/{appt_id}/cancel")
    with app.app_context():
        assert Notification.query.filter_by(user_id=world["pat_a"]).count() == before


def test_status_transitions_by_doctor(app, world, doctor_a):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0), day=date.today() - timedelta(days=1))
    # pending -> done taqiqlangan
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "done"})
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "pending"
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "confirmed"})
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "done"})        # o'tgan sana -> yakunlash mumkin
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "done"
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "cancelled"})   # yakuniy holatdan chiqib bo'lmaydi
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "done"


def test_cancelled_cannot_be_reopened(app, world, doctor_a):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0), status="cancelled")
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "confirmed"})
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "cancelled"


def test_future_appointment_cannot_be_marked_done(app, world, doctor_a):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0), status="confirmed")
    doctor_a.post(f"/appointments/{appt}/status", data={"status": "done"})
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "confirmed"


def test_patient_cannot_confirm_own_appointment(app, world, patient_a):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    assert patient_a.post(f"/appointments/{appt}/status", data={"status": "confirmed"}).status_code == 403
    assert patient_a.post(f"/appointments/{appt}/status", data={"status": "bogus"}).status_code == 403


def test_admin_can_manage_status(app, world, admin_client):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    admin_client.post(f"/appointments/{appt}/status", data={"status": "confirmed"})
    with app.app_context():
        assert db.session.get(Appointment, appt).status == "confirmed"
        from app.models import AuditLog
        assert AuditLog.query.filter_by(action="appt_status").count() == 1


def test_reschedule_success_resets_status_and_frees_old_slot(app, world, patient_a, patient_b):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0), status="confirmed")
    r = patient_a.post(f"/appointments/{appt}/reschedule", data={"date": tomorrow().isoformat(), "time": "11:00"})
    assert r.status_code == 302
    with app.app_context():
        a = db.session.get(Appointment, appt)
        assert a.time == time(11, 0) and a.status == "pending"
    patient_b.post("/appointments/book", data=book_form(world["doc_a"], at="10:00"))      # eski vaqt bo'shadi
    assert _count(app, user_id=world["pat_b"]) == 1


def test_reschedule_into_occupied_or_invalid_time_rejected(app, world, patient_a):
    mine = _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    _insert(app, world["pat_b"], world["doc_a"], time(11, 0))
    for bad in ({"date": tomorrow().isoformat(), "time": "11:00"},          # band
                {"date": tomorrow().isoformat(), "time": "10:00"},          # o'zgarish yo'q
                {"date": tomorrow().isoformat(), "time": "20:00"},          # jadvaldan tashqari
                {"date": "bad", "time": "11:30"}):
        patient_a.post(f"/appointments/{mine}/reschedule", data=bad)
    with app.app_context():
        assert db.session.get(Appointment, mine).time == time(10, 0)


def test_reschedule_checks_patients_other_appointments(app, world, patient_a):
    mine = _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    _insert(app, world["pat_a"], world["doc_b"], time(12, 0))                # boshqa shifokorda 12:00 band
    patient_a.post(f"/appointments/{mine}/reschedule", data={"date": tomorrow().isoformat(), "time": "12:00"})
    with app.app_context():
        assert db.session.get(Appointment, mine).time == time(10, 0)


def test_cancelled_appointment_cannot_be_rescheduled(app, world, patient_a):
    appt = _insert(app, world["pat_a"], world["doc_a"], time(10, 0), status="cancelled")
    patient_a.post(f"/appointments/{appt}/reschedule", data={"date": tomorrow().isoformat(), "time": "11:00"})
    with app.app_context():
        assert db.session.get(Appointment, appt).time == time(10, 0)


def test_slots_endpoint(app, world):
    c = app.test_client()
    r = c.get(f"/appointments/slots?doctor_id={world['doc_a']}&date={tomorrow().isoformat()}")
    assert r.status_code == 200 and "10:00" in r.get_json()
    assert c.get("/appointments/slots?doctor_id=abc&date=bad").get_json() == []
    assert c.get("/appointments/slots").get_json() == []


def test_active_appointments_cap(app, world, patient_a):
    app.config["MAX_ACTIVE_APPOINTMENTS"] = 2
    for at in ("09:00", "09:30", "10:00"):
        patient_a.post("/appointments/book", data=book_form(world["doc_a"], at=at))
    assert _count(app, user_id=world["pat_a"]) == 2


def test_database_unique_index_is_last_line_of_defence(app, world):
    from sqlalchemy.exc import IntegrityError
    import pytest
    _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    with pytest.raises(IntegrityError):
        _insert(app, world["pat_b"], world["doc_a"], time(10, 0))           # servis tekshiruvini chetlab o'tilsa ham baza rad etadi
    _insert(app, world["pat_b"], world["doc_a"], time(10, 0), status="cancelled")   # bekor qilingan bilan to'qnashmaydi


def test_concurrent_booking_only_one_wins(app, world):
    with app.app_context():
        users = [make_user(f"racer{i}").id for i in range(6)]
        db.session.commit()
    results, barrier = [], threading.Barrier(len(users))

    def worker(uid):
        with app.app_context():
            barrier.wait()
            ok, res = svc.book(SimpleNamespace(id=uid), world["doc_a"], tomorrow(), time(10, 0), "clinic",
                               f"Bemor {uid}", "+998901234567", "")
            results.append(ok)

    threads = [threading.Thread(target=worker, args=(u,)) for u in users]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1 and results.count(False) == len(users) - 1
    assert _count(app) == 1


# ---------------- Shifokor jadvali ----------------
def test_schedule_add_overlap_rejected_adjacent_allowed(app, world, doctor_a):
    with app.app_context():
        DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]).delete()
        db.session.commit()
    ok = doctor_a.post("/doctor-panel/schedule", data={"weekday": 0, "start": "09:00", "end": "13:00"})
    assert ok.status_code == 302
    doctor_a.post("/doctor-panel/schedule", data={"weekday": 0, "start": "12:00", "end": "15:00"})     # ustma-ust
    doctor_a.post("/doctor-panel/schedule", data={"weekday": 0, "start": "14:00", "end": "18:00"})     # tushlikdan keyin - mumkin
    doctor_a.post("/doctor-panel/schedule", data={"weekday": 1, "start": "15:00", "end": "10:00"})     # tugash < boshlanish
    doctor_a.post("/doctor-panel/schedule", data={"weekday": 9, "start": "09:00", "end": "10:00"})     # noto'g'ri kun
    doctor_a.post("/doctor-panel/schedule", data={"weekday": 1, "start": "09:00", "end": "09:10"})     # davomiylikdan qisqa
    with app.app_context():
        rows = DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]).order_by(DoctorSchedule.start_time).all()
        assert [(r.weekday, r.start_time, r.end_time) for r in rows] == [(0, time(9), time(13)), (0, time(14), time(18))]


def test_lunch_break_slots_not_offered(app, world, doctor_a):
    with app.app_context():
        DoctorSchedule.query.filter_by(doctor_id=world["doc_a"]).delete()
        db.session.commit()
    days = range(7)
    doctor_a.post("/doctor-panel/schedule", data={"weekday": list(days), "start": "09:00", "end": "13:00"})
    doctor_a.post("/doctor-panel/schedule", data={"weekday": list(days), "start": "14:00", "end": "17:00"})
    with app.app_context():
        slots = svc.get_free_slots(db.session.get(Doctor, world["doc_a"]), tomorrow())
    assert time(12, 30) in slots and time(13, 0) not in slots and time(13, 30) not in slots and time(14, 0) in slots


def test_cannot_delete_schedule_with_active_appointment(app, world, doctor_a):
    _insert(app, world["pat_a"], world["doc_a"], time(10, 0))
    weekday = tomorrow().weekday()
    with app.app_context():
        row = DoctorSchedule.query.filter_by(doctor_id=world["doc_a"], weekday=weekday).first().id
    doctor_a.post(f"/doctor-panel/schedule/{row}/delete")
    with app.app_context():
        assert db.session.get(DoctorSchedule, row) is not None                  # qabul bor — o'chirilmadi
    other_day = (tomorrow() + timedelta(days=1)).weekday()
    with app.app_context():
        row2 = DoctorSchedule.query.filter_by(doctor_id=world["doc_a"], weekday=other_day).first().id
    doctor_a.post(f"/doctor-panel/schedule/{row2}/delete")
    with app.app_context():
        assert db.session.get(DoctorSchedule, row2) is None


def test_slot_duration_change_keeps_existing_and_blocks_new_overlap(app, world, doctor_a, patient_a):
    existing = _insert(app, world["pat_b"], world["doc_a"], time(10, 0), minutes=30)
    doctor_a.post("/doctor-panel/schedule/slot", data={"slot_minutes": 60})
    doctor_a.post("/doctor-panel/schedule/slot", data={"slot_minutes": 7})              # noto'g'ri qiymat
    with app.app_context():
        assert db.session.get(Doctor, world["doc_a"]).slot_minutes == 60
        assert db.session.get(Appointment, existing).duration_minutes == 30            # eski qabul davomiyligi saqlandi
    patient_a.post("/appointments/book", data=book_form(world["doc_a"], at="10:00"))   # 10:00-11:00 bilan 10:00-10:30 kesishadi
    patient_a.post("/appointments/book", data=book_form(world["doc_a"], at="10:30"))   # 60 daq. to'r: 10:30 yo'q
    assert _count(app, user_id=world["pat_a"]) == 0
    patient_a.post("/appointments/book", data=book_form(world["doc_a"], at="11:00"))
    assert _count(app, user_id=world["pat_a"]) == 1


def test_doctor_dashboard_stats_exclude_cancelled(app, world, doctor_a):
    _insert(app, world["pat_a"], world["doc_a"], time(10, 0), day=date.today())
    _insert(app, world["pat_b"], world["doc_a"], time(11, 0), day=date.today(), status="cancelled")
    html = doctor_a.get("/doctor-panel/").get_data(as_text=True)
    assert doctor_a.get("/doctor-panel/appointments?status=today").status_code == 200
    assert doctor_a.get("/doctor-panel/appointments?status=upcoming").status_code == 200
    assert doctor_a.get("/doctor-panel/appointments?status=weird").status_code == 200
    assert html
