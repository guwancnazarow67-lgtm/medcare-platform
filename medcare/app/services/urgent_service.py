"""Shoshilinch bemorlar: shifokor bemorni ro'yxatdan o'tkazadi, sababni va ustuvorlikni kiritadi, navbatga joylashtiradi.

Oddiy bemorlarning navbati SABABSIZ buzilmaydi:
  * 'next_free' (standart) — eng yaqin BO'SH vaqtga qo'yiladi, hech kim surilmaydi;
  * 'front' (navbatsiz) — hozirgi qabuldan keyin darhol; undan keyingi oddiy bemorlar zarur miqdorda kechiktiriladi,
    ularga xabar boradi, hammasi audit jurnaliga yoziladi. Ish vaqtiga sig'masa — rad etiladi (hech kim surilmaydi)."""
import logging
from datetime import datetime

from sqlalchemy.exc import IntegrityError, OperationalError

from ..core import queue as qcore
from ..core.intervals import clamp_step, generate_slots
from ..core.security_utils import PHONE_RE
from ..extensions import db
from ..models import Appointment, Doctor, User, utcnow
from ..utils import gen_password, make_login, now_local
from .appointment_service import BookingError, _check_patient_conflicts, _lock_doctor, _windows
from .audit_service import audit
from .notification_service import notify
from .queue_service import _slots

log = logging.getLogger("medcare.urgent")
REASONS = {"outside_schedule": "Hozirgi vaqt shifokorning ish vaqtiga sig'maydi.",
           "no_room": "Kunning qolgan qismida kechiktirilgan bemorlarga joy yetmaydi. Hech kim surilmadi.",
           "urgent_conflict": "Boshqa shoshilinch bemor bilan vaqt to'qnashadi."}


def _find_or_create_patient(name, phone):
    user = User.query.filter_by(phone=phone).first()
    if user is not None:
        if user.role != "user":
            raise BookingError("Bu telefon raqami bemor bo'lmagan hisobga tegishli.")
        return user
    parts = name.split(" ", 1)
    user = User(login=make_login("user"), first_name=parts[0][:60], last_name=(parts[1] if len(parts) > 1 else "-")[:60],
                phone=phone, role="user")
    user.set_password(gen_password())              # bemor keyinroq "parolni tiklash" uchun administratorga murojaat qiladi
    db.session.add(user)
    db.session.flush()
    return user


def register_urgent(doctor, actor, name, phone, reason, priority=1, mode="next_free", minutes=None, now=None):
    """Shoshilinch bemorni qo'shadi. (True, appointment) yoki (False, xato)."""
    now = now or now_local()
    name, phone = " ".join((name or "").split())[:100], " ".join((phone or "").split())[:30]
    reason = " ".join((reason or "").split())[:255]
    if not name or not PHONE_RE.match(phone):
        return False, "Bemor ismi va telefon raqamini to'g'ri kiriting."
    if len(reason) < 3:
        return False, "Shoshilinchlik sababini yozing."
    if priority not in (1, 2, 3) or mode not in ("next_free", "front"):
        return False, "Ustuvorlik yoki joylashtirish usuli noto'g'ri."
    day = now.date()
    try:
        _lock_doctor(doctor.id)
        doc = db.session.get(Doctor, doctor.id, populate_existing=True)
        step = clamp_step(minutes or doc.slot_step)
        slots, windows = _slots(doc.id, day), _windows(doc, day)
        shifts = ()
        if mode == "next_free":
            free = generate_slots(day, windows, step, busy=[(s.start, s.end) for s in slots], now=now)
            if not free:
                raise BookingError("Bugun bo'sh vaqt qolmagan. «Navbatsiz kiritish» usulini tanlang.")
            start = datetime.combine(day, free[0])
        else:
            plan = qcore.plan_urgent_front(slots, now, step, windows)
            if not plan.ok:
                raise BookingError(REASONS.get(plan.reason, "Joylashtirib bo'lmadi."))
            start, shifts = plan.start, plan.shifts
        patient = _find_or_create_patient(name, phone)
        _check_patient_conflicts(patient.id, day, start.time(), step)

        for appt_id, new_start in reversed(shifts):         # oxirgidan boshlab surish: unikal indeks buzilmaydi
            a = db.session.get(Appointment, appt_id, populate_existing=True)
            old = a.time
            if a.original_time is None:
                a.original_time = old
            a.time, a.arrival_status = new_start.time(), "unknown"
            db.session.flush()
            notify(a.user_id, f"Shifokor shoshilinch bemorni qabul qilayotgani sababli navbatingiz {old:%H:%M} dan "
                              f"{new_start:%H:%M} ga kechiktirildi ({doc.full_name}). Noqulaylik uchun uzr so'raymiz.",
                   kind="queue_shifted", ref_id=a.id, link="/appointments/", event_key=f"shift:{a.id}:{new_start:%H%M}")
            audit("urgent_shift", f"appt:{a.id}", f"{old:%H:%M} -> {new_start:%H:%M}", actor=actor)

        appt = Appointment(user_id=patient.id, doctor_id=doc.id, date=day, time=start.time(), duration_minutes=step, kind="clinic",
                           patient_name=name, phone=phone, note=("SHOSHILINCH: " + reason)[:500], status="confirmed",
                           arrival_status="confirmed", is_urgent=True, urgent_reason=reason, priority=priority,
                           checked_in_at=utcnow())
        db.session.add(appt)
        db.session.flush()
        audit("urgent_add", f"appt:{appt.id}", f"{mode}, ustuvorlik {priority}, {start:%H:%M}, surilganlar: {len(shifts)}, sabab: {reason[:80]}",
              actor=actor)
        db.session.commit()
        return True, appt
    except BookingError as e:
        db.session.rollback()
        return False, str(e)
    except (IntegrityError, OperationalError):
        db.session.rollback()
        log.exception("Shoshilinch bemorni qo'shishda database xatosi (doctor_id=%s)", doctor.id)
        return False, "Tizim band yoki vaqt hozirgina band qilindi. Qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Shoshilinch bemorni qo'shishda kutilmagan xato (doctor_id=%s)", doctor.id)
        raise
