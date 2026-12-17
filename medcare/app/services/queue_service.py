"""Smart navbat: kelishni tasdiqlash so'rovlari (30/20 daqiqa) va navbatni oldinga surish takliflari.

TARTIB VA XAVFSIZLIK
  * Barcha o'zgartirishlar SHIFOKOR qatori qulfi ostida (appointment_service._lock_doctor) bajariladi -> bir shifokor uchun
    parallel javoblar/skanerlar ketma-ket ishlaydi, poyga holati (race condition) bo'lmaydi.
  * Bir shifokorda bir vaqtda faqat BITTA faol jarayon va BITTA 'pending' taklif (jarayonlar navbatda kutadi); database ham buni
    kafolatlaydi (uq_queue_one_pending_per_doctor).
  * Bir bemorga bir jarayonda bitta taklif (uq_queue_offer_once); so'rovlar (appointment_id, stage, vaqt) bo'yicha unikal;
    xabarlar event_key bo'yicha unikal -> takroriy yuborish yo'q.
  * Bemorning roziligisiz uning navbati OLDINGA surilmaydi. Taklif qabul qilingan paytda hamma shartlar qayta tekshiriladi.
  * Barcha vaqtlar (sent_at, expires_at) server MAHALLIY vaqti bilan; hammasi database'da saqlanadi -> server qayta ishga tushsa ham
    scheduler holatni database'dan tiklaydi (recover_processes).

Siyosat (o'zgartirish mumkin): bemor "YO'Q" desa — qabuli bekor qilinadi va bo'shagan vaqt keyingilarga taklif qilinadi;
"NAVBATNI O'TKAZISH" yoki javobsizlik — vaqt keyingilarga taklif qilinadi; kimdir rozi bo'lsa, o'tkazgan bemor uning vaqtiga o'tadi
(hech kimning qabuli yo'qolmaydi); hech kim rozi bo'lmasa, dastlabki jadval saqlanadi."""
import logging
import math
from datetime import datetime, time

from flask import current_app
from sqlalchemy.exc import IntegrityError, OperationalError

from ..core import queue as qcore
from ..core.intervals import clamp_step
from ..extensions import db
from ..models import (Appointment, AppointmentConfirmation, Doctor, QueueOffer, QueueProcess, User)
from ..utils import now_local
from .appointment_service import _lock_doctor, _windows, BookingError
from .audit_service import audit
from .notification_service import notify

log = logging.getLogger("medcare.queue")
TEMP_TIME = time(23, 59, 59)                  # almashtirish paytida unikal indeks buzilmasligi uchun vaqtinchalik vaqt
ACTIVE = qcore.ACTIVE
CONFIRM_CHOICES = {"t30": ("yes", "no"), "t20": ("yes", "skip")}


def _cfg(name):
    return current_app.config[name]


def _slots(doctor_id, day):
    rows = (db.session.query(Appointment.id, Appointment.date, Appointment.time, Appointment.duration_minutes,
                             Appointment.status, Appointment.is_urgent)
            .filter(Appointment.doctor_id == doctor_id, Appointment.date == day, Appointment.status != "cancelled").all())
    return [qcore.Slot(i, datetime.combine(d, t), clamp_step(m or 30), st, bool(u)) for i, d, t, m, st, u in rows]


# =====================================================================================================
#  Matnlar
# =====================================================================================================
def _minutes_left(start, now):
    return max(1, math.ceil((start - now).total_seconds() / 60))


def confirmation_text(stage, doctor_name, start, now):
    n = _minutes_left(start, now)
    if stage == "t30":
        return f"Sizning shifokor qabulingizga {n} daqiqa qoldi ({doctor_name}, {start:%H:%M}). Qabulga kelasizmi?"
    return f"Sizning qabulingizga {n} daqiqa qoldi ({doctor_name}, {start:%H:%M}). Iltimos, kelishingizni tasdiqlang."


def offer_text(doctor_name, new_start, old_time, seconds):
    return (f"Sizning navbatingizni oldinga surish imkoniyati mavjud ({doctor_name}): {new_start:%H:%M} da qabulga "
            f"(hozirgi vaqtingiz {old_time:%H:%M}). Ertaroq qabulga kira olasizmi? Javob berish uchun {max(1, seconds // 60)} daqiqa vaqt bor.")


# =====================================================================================================
#  Jarayonlar va takliflar
# =====================================================================================================
def _finish(proc, status, result, now):
    proc.status, proc.result, proc.finished_at = status, result[:60], now
    for o in QueueOffer.query.filter(QueueOffer.process_id == proc.id, QueueOffer.status.in_(("queued", "pending"))).all():
        o.status, o.responded_at = "cancelled", now
    db.session.flush()


def _create_process(doctor_id, day, slot_time, minutes, origin_id, reason, swap, now):
    """Bo'shagan vaqt uchun jarayon yaratadi (nomzodlar topilsa). Qulf ostida chaqirilishi shart."""
    slot_start = datetime.combine(day, slot_time)
    if day != now.date() or not qcore.can_offer(slot_start, now, _cfg("QUEUE_MIN_LEAD_MINUTES")):
        return None                                        # vaqt juda yaqin yoki o'tib ketgan
    if QueueProcess.query.filter_by(origin_appointment_id=origin_id, slot_time=slot_time, swap=bool(swap)).first():
        return None                                        # IDEMPOTENT: shu vaqt uchun jarayon allaqachon bor
    candidates = qcore.eligible_candidates(_slots(doctor_id, day), slot_start, origin_id, now, _cfg("QUEUE_MAX_CANDIDATES"))
    if not candidates:
        return None
    proc = QueueProcess(doctor_id=doctor_id, date=day, slot_time=slot_time, slot_minutes=minutes, origin_appointment_id=origin_id,
                        reason=reason, swap=bool(swap), status="waiting")
    db.session.add(proc)
    db.session.flush()
    for i, c in enumerate(candidates):
        db.session.add(QueueOffer(process_id=proc.id, doctor_id=doctor_id, target_appointment_id=c.id,
                                  target_time=c.start.time(), sequence=i, status="queued"))
    db.session.flush()
    audit("queue_process", f"process:{proc.id}", f"{reason} {slot_time:%H:%M}, nomzodlar: {len(candidates)}")
    _activate(doctor_id, day, now)
    return proc


def _activate(doctor_id, day, now):
    """Shifokor uchun faol jarayon va uning 'pending' taklifi borligini ta'minlaydi (ketma-ket boshqarish)."""
    active = (QueueProcess.query.filter_by(doctor_id=doctor_id, date=day, status="active").order_by(QueueProcess.id).first())
    if active is not None:
        if not QueueOffer.query.filter_by(process_id=active.id, status="pending").first():
            _send_next_offer(active, now)                  # tiklash: pending taklif yo'q (masalan, qayta ishga tushgandan keyin)
        return
    waiting = (QueueProcess.query.filter_by(doctor_id=doctor_id, date=day, status="waiting").order_by(QueueProcess.id).first())
    if waiting is not None:
        waiting.status = "active"
        db.session.flush()
        _send_next_offer(waiting, now)


def _send_next_offer(proc, now):
    """Jarayondagi keyingi nomzodga taklif yuboradi; nomzod qolmasa jarayonni tugatib, navbatdagi jarayonni boshlaydi."""
    slot_start = datetime.combine(proc.date, proc.slot_time)
    seconds = _cfg("QUEUE_OFFER_SECONDS")
    while True:
        offer = (QueueOffer.query.filter_by(process_id=proc.id, status="queued").order_by(QueueOffer.sequence).first())
        if offer is None:
            _finish(proc, "exhausted", "nomzodlar tugadi", now)
            _activate(proc.doctor_id, proc.date, now)
            return None
        if not qcore.can_offer(slot_start, now, _cfg("QUEUE_MIN_LEAD_MINUTES")):
            offer.status = "cancelled"                     # vaqt juda yaqin: qolganlariga ham taklif qilinmaydi
            continue
        target = db.session.get(Appointment, offer.target_appointment_id, populate_existing=True)
        if (target is None or target.status not in ACTIVE or target.is_urgent or target.date != proc.date
                or target.time != offer.target_time or target.arrival_status == "declined"):
            offer.status = "failed"                        # nomzod o'zgargan/bekor qilingan
            continue
        offer.status, offer.sent_at = "pending", now
        offer.expires_at = qcore.offer_expiry(now, seconds, slot_start)
        db.session.flush()
        doctor = db.session.get(Doctor, proc.doctor_id)
        notify(target.user_id, offer_text(doctor.full_name, slot_start, target.time, seconds), kind="queue_offer",
               ref_id=offer.id, link="/notifications", event_key=f"offer:{offer.id}")
        return offer


def release_slot(appt_id, reason, swap, now=None):
    """Qabul vaqtini keyingi bemorlarga taklif qilish jarayonini boshlaydi. Jarayon ID si yoki None. Hech qachon xato ko'tarmaydi."""
    now = now or now_local()
    try:
        first = db.session.get(Appointment, appt_id)
        if first is None or first.is_urgent:
            return None
        _lock_doctor(first.doctor_id)
        appt = db.session.get(Appointment, appt_id, populate_existing=True)
        if swap and (appt.status not in ACTIVE or appt.checked_in_at is not None):
            db.session.rollback()
            return None                                    # allaqachon keldi/boshlandi/bekor qilindi
        proc = _create_process(appt.doctor_id, appt.date, appt.time, appt.effective_minutes, appt.id, reason, swap, now)
        db.session.commit()
        return proc.id if proc else None
    except (BookingError, IntegrityError, OperationalError):
        db.session.rollback()
        log.warning("Navbat jarayonini boshlab bo'lmadi (appt_id=%s, reason=%s)", appt_id, reason, exc_info=True)
        return None
    except Exception:
        db.session.rollback()
        log.exception("Navbat jarayonida kutilmagan xato (appt_id=%s)", appt_id)
        return None


def _invalidate(appt_id, now):
    """Bekor qilingan qabulga tegishli takliflar va jarayonlarni to'xtatadi. Qulf ostida."""
    touched = set()
    for o in QueueOffer.query.filter(QueueOffer.target_appointment_id == appt_id, QueueOffer.status.in_(("queued", "pending"))).all():
        o.status, o.responded_at = "cancelled", now
        touched.add((o.doctor_id, o.process.date))
    for proc in QueueProcess.query.filter(QueueProcess.origin_appointment_id == appt_id, QueueProcess.swap.is_(True),
                                          QueueProcess.status.in_(("waiting", "active"))).all():
        _finish(proc, "done", "origin_cancelled", now)
        touched.add((proc.doctor_id, proc.date))
    db.session.flush()
    for doctor_id, day in touched:
        _activate(doctor_id, day, now)


def on_appointment_cancelled(appt_id, now=None):
    """Hook: qabul bekor qilindi. Eski takliflar yaroqsiz bo'ladi; bugungi bo'shagan vaqt keyingilarga taklif qilinadi."""
    now = now or now_local()
    first = db.session.get(Appointment, appt_id)
    if first is None or first.status != "cancelled":
        return None
    try:
        _lock_doctor(first.doctor_id)
        appt = db.session.get(Appointment, appt_id, populate_existing=True)
        _invalidate(appt.id, now)
        proc = None
        if appt.status == "cancelled" and appt.date == now.date() and not appt.is_urgent:
            proc = _create_process(appt.doctor_id, appt.date, appt.time, appt.effective_minutes, appt.id, "cancelled", False, now)
        db.session.commit()
        return proc.id if proc else None
    except Exception:
        db.session.rollback()
        log.exception("Bekor qilingan qabul uchun navbat jarayoni xatosi (appt_id=%s)", appt_id)
        return None


def _apply_moves(moves):
    """Rejadagi ko'chirishlarni bajaradi. Almashtirish (swap)da unikal indeks (shifokor, sana, vaqt) buzilmasligi uchun 3 bosqich."""
    appts = {a_id: db.session.get(Appointment, a_id, populate_existing=True) for a_id, _ in moves}
    for a in appts.values():
        if a.original_time is None:
            a.original_time = a.time                       # birinchi marta surilishdan oldingi asl vaqt saqlanadi
    if len(moves) == 2:
        (target_id, target_start), (origin_id, origin_start) = moves
        appts[origin_id].time = TEMP_TIME
        db.session.flush()
        appts[target_id].time = target_start.time()
        db.session.flush()
        appts[origin_id].time = origin_start.time()
        db.session.flush()
    else:
        a_id, start = moves[0]
        appts[a_id].time = start.time()
        db.session.flush()
    return appts


def respond_offer(offer_id, user_id, accept, now=None):
    """Bemor taklifga javob beradi. (ok, xabar). Muddat, egalik va barcha shartlar QULF ostida qayta tekshiriladi."""
    now = now or now_local()
    first = db.session.get(QueueOffer, offer_id)
    if first is None:
        return False, "Taklif topilmadi."
    target0 = db.session.get(Appointment, first.target_appointment_id)
    if target0 is None or target0.user_id != user_id:
        return False, "Bu taklif sizga tegishli emas."
    try:
        _lock_doctor(first.doctor_id)
        offer = db.session.get(QueueOffer, offer_id, populate_existing=True)
        proc = db.session.get(QueueProcess, offer.process_id, populate_existing=True)
        if offer.status != "pending":
            db.session.rollback()
            return False, "Taklif muddati tugagan yoki unga allaqachon javob berilgan."
        if offer.expires_at is not None and offer.expires_at <= now:
            offer.status, offer.responded_at = "expired", now
            db.session.flush()
            _send_next_offer(proc, now)
            db.session.commit()
            return False, "Taklif muddati tugadi. Siz o'z navbatingizda qolasiz."
        if not accept:
            offer.status, offer.responded_at = "declined", now
            db.session.flush()
            _send_next_offer(proc, now)
            db.session.commit()
            return True, "Rahmat. Siz o'z navbatingizda qolasiz."

        slot_start = datetime.combine(proc.date, proc.slot_time)
        doctor = db.session.get(Doctor, proc.doctor_id, populate_existing=True)
        target = db.session.get(Appointment, offer.target_appointment_id, populate_existing=True)
        plan = None
        origin_ok = True
        if proc.swap:                                      # origin ulgurib kelgan/tasdiqlagan bo'lsa, uni kechiktirib bo'lmaydi
            origin_now = db.session.get(Appointment, proc.origin_appointment_id, populate_existing=True)
            origin_ok = (origin_now is not None and origin_now.checked_in_at is None and origin_now.arrival_status != "confirmed")
        if origin_ok and target.time == offer.target_time and target.date == proc.date and slot_start > now:
            plan = qcore.plan_accept(_slots(proc.doctor_id, proc.date), proc.origin_appointment_id, offer.target_appointment_id,
                                     slot_start, _windows(doctor, proc.date), bool(proc.swap))
        if plan is None or not plan.ok:
            offer.status, offer.responded_at = "failed", now
            db.session.flush()
            _send_next_offer(proc, now)
            db.session.commit()
            return False, "Afsuski, taklif endi amal qilmaydi (jadval o'zgargan). Siz o'z navbatingizda qolasiz."

        old_time = target.time
        appts = _apply_moves(plan.moves)
        target.arrival_status = "confirmed"                # bemor ertaroq kelishga rozi bo'ldi
        offer.status, offer.responded_at = "accepted", now
        _finish(proc, "done", "accepted", now)
        notify(target.user_id, f"Navbatingiz oldinga surildi: yangi qabul vaqti {slot_start:%H:%M} ({doctor.full_name}).",
               kind="queue_moved", ref_id=target.id, link="/appointments/", event_key=f"moved:{target.id}:{slot_start:%H%M}")
        if proc.swap and proc.origin_appointment_id in appts:
            origin = appts[proc.origin_appointment_id]
            origin.arrival_status = "unknown"              # yangi (kechroq) vaqt uchun so'rovlar qaytadan yuboriladi
            notify(origin.user_id, f"Navbatingiz kelishni tasdiqlamaganingiz sababli {origin.time:%H:%M} ga surildi ({doctor.full_name}).",
                   kind="queue_moved", ref_id=origin.id, link="/appointments/", event_key=f"moved:{origin.id}:{origin.time:%H%M}")
        notify(doctor.user_id, f"Navbat o'zgardi: {target.patient_name} {old_time:%H:%M} dan {slot_start:%H:%M} ga o'tdi.",
               kind="queue_change", ref_id=target.id, link="/doctor-panel/queue", event_key=f"doctor_moved:{offer.id}")
        audit("queue_accept", f"appt:{target.id}", f"{old_time:%H:%M} -> {slot_start:%H:%M}, jarayon {proc.id}", actor=target.user)
        if plan.freed:                                     # cascade: bemorning eski vaqti bo'shadi -> keyingilarga taklif
            freed_start, freed_minutes = plan.freed
            _create_process(proc.doctor_id, proc.date, freed_start.time(), freed_minutes, target.id, "shift", False, now)
        db.session.commit()
        return True, f"Navbatingiz oldinga surildi: yangi vaqt {slot_start:%H:%M}."
    except (IntegrityError, OperationalError):
        db.session.rollback()
        log.exception("Taklifga javobni saqlashda database xatosi (offer_id=%s)", offer_id)
        return False, "Tizim band. Bir necha soniyadan keyin qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Taklifga javobda kutilmagan xato (offer_id=%s)", offer_id)
        raise


def expire_offers(now=None):
    """Muddati tugagan takliflarni 'expired' qiladi va keyingi bemorga o'tadi. Qayta ishlangan takliflar soni."""
    now = now or now_local()
    ids = [i for (i,) in db.session.query(QueueOffer.id).filter(QueueOffer.status == "pending", QueueOffer.expires_at <= now).all()]
    done = 0
    for offer_id in ids:
        try:
            first = db.session.get(QueueOffer, offer_id)
            _lock_doctor(first.doctor_id)
            offer = db.session.get(QueueOffer, offer_id, populate_existing=True)
            if offer.status != "pending" or offer.expires_at > now:
                db.session.rollback()
                continue
            proc = db.session.get(QueueProcess, offer.process_id, populate_existing=True)
            offer.status = "expired"
            db.session.flush()
            target = db.session.get(Appointment, offer.target_appointment_id)
            if target is not None:
                notify(target.user_id, "Navbat taklifi muddati tugadi. Navbatingiz o'zgarmadi.", kind="queue_expired",
                       ref_id=offer.id, event_key=f"offer_expired:{offer.id}")
            _send_next_offer(proc, now)
            db.session.commit()
            done += 1
        except Exception:
            db.session.rollback()
            log.exception("Taklif muddatini yopishda xato (offer_id=%s)", offer_id)
    return done


# =====================================================================================================
#  Kelishni tasdiqlash so'rovlari (30 / 20 daqiqa)
# =====================================================================================================
def _maybe_prompt(appt_id, now):
    """Qabul uchun hozir yuborilishi kerak bo'lgan so'rovni (t30/t20) yaratadi. IDEMPOTENT."""
    appt = db.session.get(Appointment, appt_id, populate_existing=True)
    if appt is None or appt.is_urgent:
        return False
    confs = AppointmentConfirmation.query.filter_by(appointment_id=appt.id, for_time=appt.time).all()
    t30 = next((c for c in confs if c.stage == "t30"), None)
    stage = qcore.next_prompt(
        now, appt.starts_at, appt.status, appt.arrival_status == "confirmed" or appt.checked_in_at is not None,
        has_t30=t30 is not None, has_t20=any(c.stage == "t20" for c in confs), t30_response=t30.response if t30 else None,
        t1=_cfg("QUEUE_T1_MINUTES"), t2=_cfg("QUEUE_T2_MINUTES"))
    if stage is None:
        return False
    expires = qcore.confirmation_deadline(now, _cfg("QUEUE_T2_RESPONSE_MINUTES")) if stage == "t20" else None
    conf = AppointmentConfirmation(appointment_id=appt.id, stage=stage, for_time=appt.time, sent_at=now, expires_at=expires)
    db.session.add(conf)
    try:
        db.session.flush()
    except IntegrityError:                                 # boshqa jarayon allaqachon yaratgan
        db.session.rollback()
        return False
    doctor = db.session.get(Doctor, appt.doctor_id)
    notify(appt.user_id, confirmation_text(stage, doctor.full_name, appt.starts_at, now), kind=f"confirm_{stage}", ref_id=conf.id,
           link="/notifications", event_key=f"confirm:{appt.id}:{stage}:{appt.time:%H%M}")
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True


def scan_confirmations(now=None):
    """Bugungi faol qabullar uchun 30/20 daqiqalik so'rovlarni yuboradi. Yuborilgan so'rovlar soni."""
    now = now or now_local()
    ids = [i for (i,) in db.session.query(Appointment.id)
           .filter(Appointment.date == now.date(), Appointment.status.in_(ACTIVE), Appointment.is_urgent.is_not(True)).all()]
    sent = 0
    for appt_id in ids:
        try:
            if _maybe_prompt(appt_id, now):
                sent += 1
        except Exception:
            db.session.rollback()
            log.exception("Kelish so'rovini yuborishda xato (appt_id=%s)", appt_id)
    return sent


def respond_confirmation(conf_id, user_id, choice, now=None):
    """Bemor 'kelasizmi?' so'roviga javob beradi. choice: t30 -> yes/no; t20 -> yes/skip. (ok, xabar)."""
    now = now or now_local()
    conf0 = db.session.get(AppointmentConfirmation, conf_id)
    if conf0 is None:
        return False, "So'rov topilmadi."
    appt0 = db.session.get(Appointment, conf0.appointment_id)
    if appt0 is None or appt0.user_id != user_id:
        return False, "Bu so'rov sizga tegishli emas."
    if choice not in CONFIRM_CHOICES.get(conf0.stage, ()):
        return False, "Noto'g'ri javob."
    try:
        _lock_doctor(appt0.doctor_id)
        conf = db.session.get(AppointmentConfirmation, conf_id, populate_existing=True)
        appt = db.session.get(Appointment, conf.appointment_id, populate_existing=True)
        if conf.response is not None:
            db.session.rollback()
            return False, "Siz bu so'rovga allaqachon javob bergansiz."
        if appt.status not in ACTIVE or appt.time != conf.for_time or appt.starts_at <= now:
            db.session.rollback()
            return False, "Bu so'rov endi amal qilmaydi."
        if conf.expires_at is not None and conf.expires_at <= now:
            db.session.rollback()
            return False, "Javob berish muddati tugagan."
        conf.response, conf.responded_at = choice, now
        if choice == "yes":
            appt.arrival_status = "confirmed"
            db.session.commit()
            return True, "Rahmat! Navbatingiz saqlandi."
        appt.arrival_status = "declined" if choice == "no" else "skipped"
        db.session.commit()
    except (IntegrityError, OperationalError):
        db.session.rollback()
        log.exception("Tasdiqlash javobini saqlashda xato (conf_id=%s)", conf_id)
        return False, "Tizim band. Bir necha soniyadan keyin qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Tasdiqlash javobida kutilmagan xato (conf_id=%s)", conf_id)
        raise

    # qulfdan tashqarida (har biri o'z tranzaksiyasida)
    if choice == "no":
        from .appointment_service import change_status
        user = db.session.get(User, user_id)
        ok, msg = change_status(appt0.id, "cancelled", user)      # bekor qiladi va bo'shagan vaqtni keyingilarga taklif qiladi
        return ok, ("Qabulingiz bekor qilindi. Vaqtingiz boshqa bemorlarga taklif qilinadi." if ok else msg)
    release_slot(appt0.id, "skip", swap=True, now=now)
    return True, ("Navbatingiz o'tkazildi: kimdir ertaroq kirsa, siz uning vaqtiga o'tasiz; hech kim kirmasa, o'z vaqtingizda qolasiz.")


def expire_confirmations(now=None):
    """Javobsiz qolgan 20 daqiqalik so'rovlarni yopadi ('no_response') va navbat taklifini boshlaydi. Qayta ishlanganlar soni."""
    now = now or now_local()
    ids = [i for (i,) in db.session.query(AppointmentConfirmation.id).filter(
        AppointmentConfirmation.stage == "t20", AppointmentConfirmation.response.is_(None),
        AppointmentConfirmation.expires_at <= now).all()]
    done = 0
    for conf_id in ids:
        try:
            conf0 = db.session.get(AppointmentConfirmation, conf_id)
            appt0 = db.session.get(Appointment, conf0.appointment_id)
            _lock_doctor(appt0.doctor_id)
            conf = db.session.get(AppointmentConfirmation, conf_id, populate_existing=True)
            appt = db.session.get(Appointment, conf.appointment_id, populate_existing=True)
            if conf.response is not None:
                db.session.rollback()
                continue
            conf.response, conf.responded_at = "no_response", now
            released = appt.status in ACTIVE and appt.time == conf.for_time and appt.arrival_status in (None, "unknown")
            if released:
                appt.arrival_status = "no_response"
            db.session.commit()
            if released:
                release_slot(appt.id, "no_response", swap=True, now=now)
            done += 1
        except Exception:
            db.session.rollback()
            log.exception("Javobsiz so'rovni yopishda xato (conf_id=%s)", conf_id)
    return done


def recover_processes(now=None):
    """Server qayta ishga tushgandan keyin ham jarayonlar to'xtab qolmasligi uchun: eskirganlarini yopadi, faollariga taklif yuboradi."""
    now = now or now_local()
    pairs = db.session.query(QueueProcess.doctor_id, QueueProcess.date).filter(QueueProcess.status.in_(("waiting", "active"))).distinct().all()
    count = 0
    for doctor_id, day in pairs:
        try:
            _lock_doctor(doctor_id)
            for proc in QueueProcess.query.filter(QueueProcess.doctor_id == doctor_id, QueueProcess.date == day,
                                                  QueueProcess.status.in_(("waiting", "active"))).all():
                if datetime.combine(proc.date, proc.slot_time) <= now or proc.date != now.date():
                    _finish(proc, "exhausted", "vaqt o'tdi", now)
            _activate(doctor_id, day, now)
            db.session.commit()
            count += 1
        except Exception:
            db.session.rollback()
            log.exception("Navbat jarayonlarini tiklashda xato (doctor_id=%s)", doctor_id)
    return count


# =====================================================================================================
#  Interfeys uchun
# =====================================================================================================
def pending_prompts(user_id, now=None):
    """Bemor hozir javob berishi kerak bo'lgan so'rovlar va takliflar (JSON uchun)."""
    now = now or now_local()
    items = []
    rows = (db.session.query(AppointmentConfirmation, Appointment).join(Appointment, Appointment.id == AppointmentConfirmation.appointment_id)
            .filter(Appointment.user_id == user_id, AppointmentConfirmation.response.is_(None), Appointment.status.in_(ACTIVE),
                    Appointment.date == now.date()).all())
    for conf, appt in rows:
        if conf.for_time != appt.time or appt.starts_at <= now or (conf.expires_at is not None and conf.expires_at <= now):
            continue
        labels = {"yes": "HA, BORAMAN", "no": "YO'Q, BORA OLMAYMAN", "skip": "NAVBATNI O'TKAZISH"}
        items.append({
            "type": "confirmation", "id": conf.id, "stage": conf.stage,
            "text": confirmation_text(conf.stage, appt.doctor.full_name, appt.starts_at, now),
            "seconds_left": int((conf.expires_at - now).total_seconds()) if conf.expires_at else None,
            "actions": [{"value": v, "label": labels[v]} for v in CONFIRM_CHOICES[conf.stage]]})
    offers = (db.session.query(QueueOffer, QueueProcess, Appointment)
              .join(QueueProcess, QueueProcess.id == QueueOffer.process_id)
              .join(Appointment, Appointment.id == QueueOffer.target_appointment_id)
              .filter(Appointment.user_id == user_id, QueueOffer.status == "pending", QueueOffer.expires_at > now).all())
    for offer, proc, appt in offers:
        slot_start = datetime.combine(proc.date, proc.slot_time)
        items.append({
            "type": "offer", "id": offer.id, "stage": "offer",
            "text": offer_text(appt.doctor.full_name, slot_start, appt.time, _cfg("QUEUE_OFFER_SECONDS")),
            "seconds_left": int((offer.expires_at - now).total_seconds()),
            "actions": [{"value": "yes", "label": "HA, ROZIMAN"}, {"value": "no", "label": "YO'Q, O'Z NAVBATIMDA QOLAMAN"}]})
    return items


def doctor_snapshot(doctor_id, day):
    """Shifokor paneli uchun: bugungi navbat jadvali, takliflar va jarayonlar."""
    appts = (Appointment.query.filter(Appointment.doctor_id == doctor_id, Appointment.date == day, Appointment.status != "cancelled")
             .order_by(Appointment.time).all())
    latest_conf = {}
    if appts:
        for c in (AppointmentConfirmation.query.filter(AppointmentConfirmation.appointment_id.in_([a.id for a in appts]))
                  .order_by(AppointmentConfirmation.id).all()):
            latest_conf[c.appointment_id] = c
    pending = {o.target_appointment_id: o for o in QueueOffer.query.filter_by(doctor_id=doctor_id, status="pending").all()}
    processes = (QueueProcess.query.filter_by(doctor_id=doctor_id, date=day).order_by(QueueProcess.id.desc()).limit(20).all())
    return {"appointments": appts, "confirmations": latest_conf, "pending_offers": pending, "processes": processes}
