"""Smart navbat: sof mantiq (database'siz).

Bu modul "nima qilish kerak"ni hal qiladi (kim taklif oladi, kim qaysi vaqtga o'tadi, so'rov qachon yuboriladi),
services/queue_service.py esa uni database tranzaksiyalari va qulflar bilan bajaradi."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from .intervals import overlaps

ACTIVE = ("pending", "confirmed")          # hali boshlanmagan faol qabullar


@dataclass(frozen=True)
class Slot:
    id: int
    start: datetime
    minutes: int
    status: str
    is_urgent: bool = False

    @property
    def end(self):
        return self.start + timedelta(minutes=self.minutes)


def _fits(start, minutes, windows):
    """Qabul [start, start+minutes) shifokorning ish oraliqlaridan birining ichiga sig'adimi? windows: [(time, time)]."""
    end = start + timedelta(minutes=minutes)
    for w0, w1 in windows:
        if datetime.combine(start.date(), w0) <= start and end <= datetime.combine(start.date(), w1):
            return True
    return False


def _busy(slots, ignore):
    return [(s.start, s.end) for s in slots if s.status != "cancelled" and s.id not in ignore]


# ---------------- Navbat taklifi ----------------
def can_offer(slot_start, now, lead_minutes):
    """Bo'shagan vaqtga kamida lead_minutes qolgan bo'lsa taklif qilish mantiqli (bemor yetib borishi uchun)."""
    return slot_start - now >= timedelta(minutes=lead_minutes)


def offer_expiry(now, seconds, slot_start):
    """Taklif muddati: `seconds` soniya, lekin bo'shagan vaqt boshlanishidan keyinga cho'zilmaydi."""
    return min(now + timedelta(seconds=seconds), slot_start)


def eligible_candidates(slots, slot_start, origin_id, now, max_n, exclude_ids=()):
    """Bo'shagan vaqtga ertaroq o'ta oladigan bemorlar: shu kundagi, KEYINROQ, hali boshlanmagan, shoshilinch bo'lmagan qabullar (vaqt tartibida)."""
    found = [s for s in slots
             if s.id != origin_id and s.id not in exclude_ids and s.status in ACTIVE and not s.is_urgent
             and s.start.date() == slot_start.date() and s.start > slot_start and s.start > now]
    found.sort(key=lambda s: (s.start, s.id))
    return found[:max_n]


@dataclass(frozen=True)
class MovePlan:
    ok: bool
    reason: str = ""
    moves: tuple = ()           # ((appointment_id, yangi_boshlanish), ...)
    freed: object = None        # (boshlanish, davomiylik) — keyingi taklif uchun bo'shagan vaqt (cascade)


def plan_accept(slots, origin_id, target_id, slot_start, windows, swap):
    """Bemor (target) taklifni qabul qilganda o'zgarishlar rejasi.

    swap=False: origin bekor qilingan (slotlarda yo'q) yoki boshqa vaqtga ko'chgan; target bo'shagan vaqtga o'tadi,
                uning eski vaqti bo'shaydi (freed).
    swap=True : origin javob bermagan/o'tkazgan; target bo'shagan vaqtga, origin esa target'ning eski vaqtiga o'tadi
                (hech kimning qabuli yo'qolmaydi). Hamma holatda oraliqlar ustma-ust tushmasligi va ish vaqtiga sig'ishi tekshiriladi."""
    by_id = {s.id: s for s in slots}
    target, origin = by_id.get(target_id), by_id.get(origin_id)
    if target is None or target.status not in ACTIVE or target.is_urgent:
        return MovePlan(False, "target_inactive")
    if target.start <= slot_start:
        return MovePlan(False, "target_not_later")
    if swap:
        if origin is None or origin.status not in ACTIVE or origin.start != slot_start:
            return MovePlan(False, "origin_changed")
    elif origin is not None and origin.start == slot_start:
        return MovePlan(False, "origin_not_released")      # origin hali ham shu vaqtni egallab turibdi

    ignore = {target_id} | ({origin_id} if swap else set())
    others = _busy(slots, ignore)
    t_end = slot_start + timedelta(minutes=target.minutes)
    if any(overlaps(slot_start, t_end, b0, b1) for b0, b1 in others):
        return MovePlan(False, "slot_occupied")
    if not _fits(slot_start, target.minutes, windows):
        return MovePlan(False, "outside_schedule")
    moves = [(target_id, slot_start)]
    freed = (target.start, target.minutes)
    if swap:
        o_start, o_end = target.start, target.start + timedelta(minutes=origin.minutes)
        if any(overlaps(o_start, o_end, b0, b1) for b0, b1 in others + [(slot_start, t_end)]):
            return MovePlan(False, "swap_conflict")
        if not _fits(o_start, origin.minutes, windows):
            return MovePlan(False, "outside_schedule")
        moves.append((origin_id, o_start))
        freed = None
    return MovePlan(True, "", tuple(moves), freed)


# ---------------- Shoshilinch bemor ----------------
@dataclass(frozen=True)
class UrgentPlan:
    ok: bool
    reason: str = ""
    start: object = None
    shifts: tuple = ()          # ((appointment_id, yangi_boshlanish), ...) — kechikadigan oddiy bemorlar


def round_up_5(dt):
    dt = dt.replace(second=0, microsecond=0) + (timedelta(minutes=1) if (dt.second or dt.microsecond) else timedelta(0))
    return dt + timedelta(minutes=(-dt.minute) % 5)


def plan_urgent_front(slots, now, minutes, windows):
    """Shoshilinch bemorni NAVBATSIZ kiritish: hozirgi (davom etayotgan) qabuldan keyin darhol. Undan keyingi oddiy bemorlar
    zarur bo'lgan miqdorda (zanjir bo'yicha) kechiktiriladi. Ish vaqtiga sig'masa — rad etiladi (hech kim surilmaydi)."""
    in_progress_end = max([s.end for s in slots if s.status == "in_progress" and s.end > now], default=now)
    start = round_up_5(max(now, in_progress_end))
    if not _fits(start, minutes, windows):
        return UrgentPlan(False, "outside_schedule")
    cursor = start + timedelta(minutes=minutes)
    shifts = []
    movable = sorted((s for s in slots if s.status in ACTIVE and s.end > start), key=lambda s: (s.start, s.id))
    for s in movable:
        if s.start >= cursor:
            break                                    # zanjir uzildi: boshqalarga tegilmaydi
        if s.is_urgent:
            return UrgentPlan(False, "urgent_conflict")
        if not _fits(cursor, s.minutes, windows):
            return UrgentPlan(False, "no_room")
        shifts.append((s.id, cursor))
        cursor = cursor + timedelta(minutes=s.minutes)
    return UrgentPlan(True, "", start, tuple(shifts))


# ---------------- Bildirishnoma oynalari ----------------
def next_prompt(now, start, status, confirmed, has_t30, has_t20, t30_response=None, t1=30, t2=20):
    """Hozir qaysi so'rov yuborilishi kerak: 't30' | 't20' | None.

    Server uzoq o'chib qolgan bo'lsa ham eskirgan so'rov yuborilmaydi: 30 daqiqalik so'rov faqat (t2, t1] oralig'ida,
    20 daqiqalik so'rov faqat (0, t2] oralig'ida yuboriladi; qabul vaqti o'tib ketgan bo'lsa — hech narsa."""
    if status not in ACTIVE or confirmed:
        return None
    left = (start - now).total_seconds() / 60
    if left <= 0 or has_t20:
        return None
    if not has_t30 and t2 < left <= t1:
        return "t30"
    if left <= t2 and (not has_t30 or t30_response is None):
        return "t20"
    return None


def confirmation_deadline(sent_at, minutes):
    return sent_at + timedelta(minutes=minutes)
