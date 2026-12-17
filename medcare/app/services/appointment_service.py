"""Qabulga yozilish mantiqi: bo'sh vaqtlar, band qilish, ko'chirish, holat o'zgartirish.

BIR VAQTDA BIR NECHTA FOYDALANUVCHI yozilganda to'g'ri ishlashi uchun (poyga holati - race condition):
  1) book() va reschedule() avval SHIFOKOR qatorini qulflaydi (_lock_doctor) — shu shifokor uchun bir vaqtda
     faqat bitta yozuvchi tranzaksiya ishlaydi (SQLite'da yozuv qulfi, PostgreSQL/MySQL'da qator qulfi);
  2) qulfdan KEYIN bo'sh vaqt interval bo'yicha tekshiriladi (boshlanish va tugash vaqti hisobga olinadi);
  3) oxirgi himoya sifatida database'da qisman UNIQUE indeks bor (uq_appt_active_slot);
  4) holat o'zgartirish atomik: UPDATE ... WHERE status = <eski holat>.
"""
import logging
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError

from ..core.intervals import clamp_step, generate_slots, interval, overlaps
from ..core.status_rules import (ACTIVE_APPOINTMENT, APPOINTMENT_TRANSITIONS, can_transition, actor_may_set)
from ..extensions import db
from ..models import Appointment, Doctor, APPT_STATUS
from ..utils import now_local
from .audit_service import audit
from .notification_service import notify

log = logging.getLogger("medcare.appointments")


class BookingError(Exception):
    """Foydalanuvchiga ko'rsatiladigan (o'zbekcha) xato matni."""


def parse_date(s):
    try:
        return datetime.strptime(s or "", "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_time(s):
    try:
        return datetime.strptime(s or "", "%H:%M").time()
    except ValueError:
        return None


# ---------------- Yordamchilar ----------------
def _windows(doctor, day):
    return [(s.start_time, s.end_time) for s in doctor.schedules if s.weekday == day.weekday()]


def _busy(doctor_id, day, exclude_id=None, default_minutes=30):
    """Shifokorning shu kundagi band oraliqlari (bekor qilinmagan qabullar). Entity emas, ustunlar o'qiladi (eskirgan keshdan himoya)."""
    q = db.session.query(Appointment.time, Appointment.duration_minutes).filter(
        Appointment.doctor_id == doctor_id, Appointment.date == day, Appointment.status != "cancelled")
    if exclude_id:
        q = q.filter(Appointment.id != exclude_id)
    return [interval(day, t, clamp_step(dur or default_minutes)) for t, dur in q.all()]


def _lock_doctor(doctor_id):
    """Shifokor qatorini qulflaydi: ma'nosiz (no-op) UPDATE — tranzaksiyadagi BIRINCHI yozuv bo'lishi kerak.
    Qulf commit/rollback bilan bo'shaydi. Shuning uchun har bir xato yo'lida rollback qilinadi."""
    res = db.session.execute(
        update(Doctor).where(Doctor.id == doctor_id).values(is_active=Doctor.is_active)
        .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        raise BookingError("Shifokor topilmadi.")


def _check_slot(doctor, day, t, exclude_id=None):
    """Vaqt shifokor jadvaliga mosligi, kelajakdaligi va bandligini tekshiradi. Xato bo'lsa BookingError."""
    now = now_local()
    horizon = current_app.config["BOOKING_HORIZON_DAYS"]
    if not doctor.is_active:
        raise BookingError("Shifokor hozir qabul qilmayapti.")
    if day < now.date():
        raise BookingError("O'tib ketgan sanaga yozilib bo'lmaydi.")
    if day > now.date() + timedelta(days=horizon):
        raise BookingError(f"Faqat {horizon} kun oldinga yozilish mumkin.")
    step = doctor.slot_step
    if t not in generate_slots(day, _windows(doctor, day), step, now=now):
        raise BookingError("Bu vaqt shifokorning ish jadvaliga mos emas yoki o'tib ketgan.")
    start, end = interval(day, t, step)
    if any(overlaps(start, end, b0, b1) for b0, b1 in _busy(doctor.id, day, exclude_id, step)):
        raise BookingError("Bu vaqt band (boshqa qabul bilan ustma-ust tushadi). Boshqa vaqtni tanlang.")


def _check_patient_conflicts(user_id, day, t, minutes, exclude_id=None):
    """Bemorning boshqa shifokordagi faol qabullari bilan vaqt to'qnashmasligini tekshiradi."""
    start, end = interval(day, t, minutes)
    q = db.session.query(Appointment.time, Appointment.duration_minutes).filter(
        Appointment.user_id == user_id, Appointment.date == day, Appointment.status.in_(ACTIVE_APPOINTMENT))
    if exclude_id:
        q = q.filter(Appointment.id != exclude_id)
    for other_t, other_dur in q.all():
        o0, o1 = interval(day, other_t, clamp_step(other_dur or 30))
        if overlaps(start, end, o0, o1):
            raise BookingError("Sizda shu vaqtda boshqa qabul bor. Boshqa vaqtni tanlang.")


def _check_active_cap(user_id):
    limit = current_app.config["MAX_ACTIVE_APPOINTMENTS"]
    count = Appointment.query.filter(Appointment.user_id == user_id, Appointment.status.in_(ACTIVE_APPOINTMENT),
                                     Appointment.date >= now_local().date()).count()
    if count >= limit:
        raise BookingError(f"Faol qabullar soni {limit} tadan oshmasligi kerak. Avval ba'zilarini bekor qiling.")


def actor_role(user, appt):
    """Foydalanuvchi shu qabulga nisbatan kim: 'admin' / 'doctor' (aynan shu qabulning shifokori) / 'patient' / None."""
    if user.role == "admin":
        return "admin"
    profile = user.doctor_profile if user.role == "doctor" else None
    if profile is not None and profile.id == appt.doctor_id:
        return "doctor"
    if appt.user_id == user.id and user.role == "user":
        return "patient"
    return None


# ---------------- Bo'sh vaqtlar ----------------
def get_free_slots(doctor, day, exclude_id=None):
    """Shifokorning shu kundagi bo'sh vaqtlari (jadval - band oraliqlar - o'tib ketgan vaqt)."""
    now = now_local()
    if not day or day < now.date() or not doctor.is_active:
        return []
    if day > now.date() + timedelta(days=current_app.config["BOOKING_HORIZON_DAYS"]):
        return []
    step = doctor.slot_step
    return generate_slots(day, _windows(doctor, day), step, busy=_busy(doctor.id, day, exclude_id, step), now=now)


# ---------------- Band qilish ----------------
def book(user, doctor_id, day, t, kind, name, phone, note):
    """Qabulni band qiladi. (True, appointment) yoki (False, xato matni) qaytaradi."""
    try:
        _lock_doctor(doctor_id)                                         # 1) qulf (tranzaksiyadagi birinchi yozuv)
        doctor = db.session.get(Doctor, doctor_id, populate_existing=True)   # 2) qulfdan keyin yangi holatni o'qish
        if doctor is None:
            raise BookingError("Shifokor topilmadi.")
        _check_slot(doctor, day, t)                                     # 3) interval bo'yicha tekshiruv
        step = doctor.slot_step
        _check_patient_conflicts(user.id, day, t, step)
        _check_active_cap(user.id)
        appt = Appointment(user_id=user.id, doctor_id=doctor.id, date=day, time=t, duration_minutes=step,
                           kind="online" if kind == "online" else "clinic",
                           patient_name=name, phone=phone, note=(note or "")[:500])
        db.session.add(appt)
        notify(doctor.user_id, f"Yangi qabul: {name}, {day:%d.%m.%Y} {t:%H:%M}")
        db.session.flush()                      # unique indeks buzilsa, shu yerda IntegrityError chiqadi
        db.session.commit()
        return True, appt
    except BookingError as e:
        db.session.rollback()
        return False, str(e)
    except IntegrityError:
        db.session.rollback()
        log.warning("Qabul: database darajasidagi unique indeks ishladi (doctor_id=%s, %s %s)", doctor_id, day, t)
        return False, "Bu vaqt hozirgina band qilindi. Boshqa vaqtni tanlang."
    except OperationalError:
        db.session.rollback()
        log.exception("Qabul: database band yoki mavjud emas (doctor_id=%s)", doctor_id)
        return False, "Tizim band. Bir necha soniyadan keyin qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Qabulga yozishda kutilmagan xato (doctor_id=%s)", doctor_id)
        raise


# ---------------- Ko'chirish ----------------
def reschedule(appt_id, actor, day, t):
    """Qabulni boshqa vaqtga ko'chiradi. Eski vaqt bo'shaydi; yangi vaqt shifokor jadvali, boshqa qabullar va
    bemorning boshqa qabullari bilan tekshiriladi. (True, appt) yoki (False, xato)."""
    first = db.session.get(Appointment, appt_id)
    if first is None:
        return False, "Qabul topilmadi."
    role = actor_role(actor, first)
    if role is None:
        return False, "Bu qabulni o'zgartirishga ruxsatingiz yo'q."
    try:
        _lock_doctor(first.doctor_id)
        appt = db.session.get(Appointment, appt_id, populate_existing=True)
        if appt.status not in ACTIVE_APPOINTMENT:
            raise BookingError("Faqat kutilayotgan yoki tasdiqlangan qabulning vaqtini o'zgartirish mumkin.")
        now = now_local()
        if role == "patient" and appt.starts_at <= now:
            raise BookingError("Boshlangan yoki o'tib ketgan qabulni ko'chirib bo'lmaydi.")
        if (appt.date, appt.time) == (day, t):
            raise BookingError("Yangi vaqt avvalgisi bilan bir xil.")
        doctor = db.session.get(Doctor, appt.doctor_id, populate_existing=True)
        _check_slot(doctor, day, t, exclude_id=appt.id)                 # o'zining eski vaqti band hisoblanmaydi
        step = doctor.slot_step
        _check_patient_conflicts(appt.user_id, day, t, step, exclude_id=appt.id)
        old = (appt.date, appt.time)
        if appt.original_time is None:
            appt.original_time = appt.time
        appt.date, appt.time, appt.duration_minutes = day, t, step
        appt.arrival_status = "unknown"         # yangi vaqt uchun 30/20 daqiqalik so'rovlar qaytadan yuboriladi
        if role == "patient":
            appt.status = "pending"             # bemor o'zgartirsa, shifokor qayta tasdiqlaydi
            notify(doctor.user_id, f"Bemor {appt.patient_name} qabul vaqtini o'zgartirdi: "
                                   f"{old[0]:%d.%m.%Y} {old[1]:%H:%M} → {day:%d.%m.%Y} {t:%H:%M}")
        else:
            notify(appt.user_id, f"Qabulingiz ({doctor.full_name}) boshqa vaqtga ko'chirildi: {day:%d.%m.%Y} {t:%H:%M}")
            if role == "admin":
                audit("appt_reschedule", f"appt:{appt.id}", f"{old[0]} {old[1]:%H:%M} -> {day} {t:%H:%M}")
        db.session.flush()
        db.session.commit()
        return True, appt
    except BookingError as e:
        db.session.rollback()
        return False, str(e)
    except IntegrityError:
        db.session.rollback()
        return False, "Bu vaqt hozirgina band qilindi. Boshqa vaqtni tanlang."
    except OperationalError:
        db.session.rollback()
        log.exception("Ko'chirish: database xatosi (appt_id=%s)", appt_id)
        return False, "Tizim band. Bir necha soniyadan keyin qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Qabulni ko'chirishda kutilmagan xato (appt_id=%s)", appt_id)
        raise


# ---------------- Holat o'zgartirish ----------------
def _status_timestamps(new_status):
    """Holatga mos vaqt belgilari (UTC)."""
    from ..models import utcnow
    if new_status == "in_progress":
        return {"started_at": utcnow()}
    if new_status == "done":
        return {"finished_at": utcnow()}
    return {}


def _after_cancel(appt_id):
    """Bekor qilingan qabul vaqti uchun smart navbat jarayonini boshlaydi. Hech qachon xato ko'tarmaydi."""
    try:
        from . import queue_service
        queue_service.on_appointment_cancelled(appt_id)
    except Exception:
        db.session.rollback()
        log.exception("Navbat jarayonini boshlashda xato (appt_id=%s)", appt_id)


def mark_arrived(appt_id, actor):
    """Shifokor: "bemor klinikaga keldi" belgisi. (ok, xabar)."""
    from ..models import utcnow
    appt = db.session.get(Appointment, appt_id)
    if appt is None:
        return False, "Qabul topilmadi."
    if actor_role(actor, appt) not in ("doctor", "admin"):
        return False, "Sizda bu amalni bajarish huquqi yo'q."
    if appt.status not in ("pending", "confirmed"):
        return False, "Faqat faol qabulda bemor kelganini belgilash mumkin."
    if appt.checked_in_at is None:
        appt.checked_in_at = utcnow()
        appt.arrival_status = "confirmed"
        db.session.commit()
    return True, "Bemor keldi deb belgilandi."

def change_status(appt_id, new_status, actor):
    """Holatni qat'iy qoidalar bilan o'zgartiradi. (True, appt) yoki (False, xato matni)."""
    appt = db.session.get(Appointment, appt_id)
    if appt is None:
        return False, "Qabul topilmadi."
    role = actor_role(actor, appt)
    if role is None or not actor_may_set(role, new_status):
        return False, "Sizda bu amalni bajarish huquqi yo'q."
    old = appt.status
    if not can_transition(APPOINTMENT_TRANSITIONS, old, new_status):
        return False, (f"«{APPT_STATUS.get(old, (old,))[0]}» holatidagi qabulni "
                       f"«{APPT_STATUS.get(new_status, (new_status,))[0]}» holatiga o'tkazib bo'lmaydi.")
    now = now_local()
    if new_status == "in_progress":
        if appt.date != now.date():
            return False, "Faqat bugungi qabulni boshlash mumkin."
        if Appointment.query.filter(Appointment.doctor_id == appt.doctor_id, Appointment.status == "in_progress").count():
            return False, "Avval davom etayotgan qabulni yakunlang."
    if new_status == "done" and old != "in_progress" and appt.starts_at > now:
        return False, "Hali boshlanmagan qabulni yakunlab bo'lmaydi."
    if new_status == "cancelled" and role == "patient" and appt.starts_at <= now:
        return False, "Boshlangan yoki o'tib ketgan qabulni bekor qilib bo'lmaydi."
    try:
        # Atomik: faqat holat hali ham 'old' bo'lsa o'zgaradi (ikki kishi bir vaqtda bosganda biri o'tadi)
        res = db.session.execute(
            update(Appointment).where(Appointment.id == appt.id, Appointment.status == old)
            .values(status=new_status, **_status_timestamps(new_status)).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            db.session.rollback()
            return False, "Qabul holati boshqa tomonidan o'zgartirildi. Sahifani yangilang."
        label = {"confirmed": "tasdiqlandi", "cancelled": "bekor qilindi", "done": "yakunlandi",
                 "in_progress": "boshlandi"}[new_status]
        when = f"{appt.date:%d.%m.%Y} {appt.time:%H:%M}"
        if role == "patient":      # bemor bekor qilsa — shifokorga xabar (o'ziga emas)
            notify(appt.doctor.user_id, f"Bemor {appt.patient_name} {when} dagi qabulni bekor qildi.")
        else:
            notify(appt.user_id, f"Sizning {when} dagi qabulingiz ({appt.doctor.full_name}) {label}.")
        if role == "admin":
            audit("appt_status", f"appt:{appt.id}", f"{old} -> {new_status}")
        db.session.commit()
        if new_status == "cancelled":
            _after_cancel(appt.id)                  # bo'shagan vaqt bo'yicha navbat taklifi (xato bo'lsa ham bekor qilish buzilmaydi)
        return True, appt
    except Exception:
        db.session.rollback()
        log.exception("Qabul holatini o'zgartirishda xato (appt_id=%s, %s -> %s)", appt_id, old, new_status)
        raise
