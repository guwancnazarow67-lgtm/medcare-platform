"""Shifokor ish jadvali: oraliq qo'shish/o'chirish, ustma-ust tushishni va jadvalga mos kelmay qoladigan qabullarni tekshirish."""
import logging
from datetime import datetime, date

from ..core.intervals import find_overlapping_windows, fits_in_windows
from ..core.status_rules import ACTIVE_APPOINTMENT
from ..extensions import db
from ..models import Appointment, DoctorSchedule
from ..utils import now_local

log = logging.getLogger("medcare.schedule")

DAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]
ALLOWED_SLOT_MINUTES = (10, 15, 20, 30, 45, 60)


def _rows_by_day(doctor_id):
    by_day = {}
    for row in DoctorSchedule.query.filter_by(doctor_id=doctor_id).all():
        by_day.setdefault(row.weekday, []).append(row)
    return by_day


def conflicting_appointments(doctor, new_windows_by_day):
    """Jadval o'zgargach, ish oralig'idan tashqarida qoladigan kelajakdagi faol qabullar.
    new_windows_by_day: {haftakuni: [(start, end), ...]} — faqat shu kunlar tekshiriladi."""
    today = now_local().date()
    rows = Appointment.query.filter(Appointment.doctor_id == doctor.id, Appointment.date >= today,
                                    Appointment.status.in_(ACTIVE_APPOINTMENT)).all()
    bad = []
    for a in rows:
        wd = a.date.weekday()
        if wd not in new_windows_by_day:
            continue
        if not fits_in_windows(a.date, a.time, a.effective_minutes, new_windows_by_day[wd]):
            bad.append(a)
    return bad


def _conflict_message(bad):
    first = bad[0]
    return (f"Bu o'zgarish {len(bad)} ta faol qabulga to'g'ri kelmay qoladi (masalan, {first.date:%d.%m.%Y} {first.time:%H:%M}). "
            "Avval ularni boshqa vaqtga ko'chiring yoki bekor qiling.")


def add_windows(doctor, weekdays, start, end):
    """Tanlangan hafta kunlariga ish oralig'ini qo'shadi (hammasi yoki hech biri). (ok, xabar)."""
    if not weekdays:
        return False, "Kamida bitta hafta kunini tanlang."
    if any(w not in range(7) for w in weekdays):
        return False, "Hafta kuni noto'g'ri."
    if start >= end:
        return False, "Ish boshlanish vaqti tugash vaqtidan oldin bo'lishi kerak."
    minutes = (datetime.combine(date.min, end) - datetime.combine(date.min, start)).seconds // 60
    if minutes < doctor.slot_step:
        return False, f"Ish oralig'i qabul davomiyligidan ({doctor.slot_step} daqiqa) qisqa bo'lmasligi kerak."
    existing = _rows_by_day(doctor.id)
    for wd in sorted(set(weekdays)):
        current = [(r.start_time, r.end_time) for r in existing.get(wd, [])]
        if find_overlapping_windows(current + [(start, end)]):
            return False, (f"{DAYS[wd]} kuni bu oraliq mavjud jadval bilan ustma-ust tushadi. "
                           "Avval mavjud oraliqni o'chiring.")
    for wd in sorted(set(weekdays)):
        db.session.add(DoctorSchedule(doctor_id=doctor.id, weekday=wd, start_time=start, end_time=end))
    db.session.commit()
    return True, "Ish jadvali saqlandi."


def delete_window(doctor, row):
    """Ish oralig'ini o'chiradi, agar shu sabab faol qabullar jadvaldan tashqarida qolmasa."""
    remaining = [(r.start_time, r.end_time) for r in _rows_by_day(doctor.id).get(row.weekday, []) if r.id != row.id]
    bad = conflicting_appointments(doctor, {row.weekday: remaining})
    if bad:
        return False, _conflict_message(bad)
    db.session.delete(row)
    db.session.commit()
    return True, "Ish oralig'i jadvaldan o'chirildi."


def set_slot_minutes(doctor, minutes):
    if minutes not in ALLOWED_SLOT_MINUTES:
        return False, "Qabul davomiyligi noto'g'ri."
    doctor.slot_minutes = minutes
    db.session.commit()      # mavjud qabullar o'z davomiyligini (duration_minutes) saqlab qoladi
    return True, "Qabul davomiyligi saqlandi."


def apply_admin_schedule(doctor, weekdays, start, end, orig_start, orig_end):
    """Admin formasi: tanlangan kunlar uchun bir xil vaqt. Doktor o'zi kiritgan kunma-kun / bir nechta oraliqli
    jadval, admin vaqtni O'ZGARTIRMASA, saqlanib qoladi (eski kod har safar hammasini qayta yozib yuborardi).
    Hech narsa commit qilinmaydi — chaqiruvchi qiladi. (ok, xabar)."""
    if start >= end:
        return False, "Ish boshlanish vaqti tugash vaqtidan oldin bo'lishi kerak."
    existing = _rows_by_day(doctor.id) if doctor.id else {}
    times_changed = (start, end) != (orig_start, orig_end)
    plan = {}
    for wd in range(7):
        if wd not in weekdays:
            plan[wd] = []
        elif existing.get(wd) and not times_changed:
            plan[wd] = [(r.start_time, r.end_time) for r in existing[wd]]
        else:
            plan[wd] = [(start, end)]
    if doctor.id:
        bad = conflicting_appointments(doctor, plan)
        if bad:
            return False, _conflict_message(bad)
    for wd in range(7):
        rows = existing.get(wd, [])
        if wd not in weekdays:
            for r in rows:
                db.session.delete(r)
        elif times_changed or not rows:
            for r in rows:
                db.session.delete(r)
            db.session.add(DoctorSchedule(doctor_id=doctor.id, weekday=wd, start_time=start, end_time=end))
    return True, "Jadval yangilandi."
