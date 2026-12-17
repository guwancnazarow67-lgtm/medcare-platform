"""Vaqt oraliqlari: qabul slotlarini hosil qilish va ustma-ust tushishni tekshirish."""
from datetime import datetime, date, timedelta

DEFAULT_STEP = 30     # standart qabul davomiyligi (daqiqa)
MIN_STEP = 5
MAX_STEP = 240


def clamp_step(minutes):
    """Qabul davomiyligini xavfsiz oraliqqa keltiradi (noto'g'ri qiymat cheksiz sikl yaratmasin)."""
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return DEFAULT_STEP
    if m <= 0:
        return DEFAULT_STEP
    return max(MIN_STEP, min(MAX_STEP, m))


def overlaps(a_start, a_end, b_start, b_end):
    """Ikki yarim ochiq oraliq [start, end) kesishsa True.
    10:00-10:30 va 10:30-11:00 kesishmaydi (chegarada tegib turadi), 10:00-10:30 va 10:15-10:45 kesishadi."""
    return a_start < b_end and b_start < a_end


def interval(day, start, minutes):
    """(boshlanish, tugash) datetime juftligi."""
    s = datetime.combine(day, start)
    return s, s + timedelta(minutes=minutes)


def generate_slots(day, windows, step_minutes, busy=(), now=None):
    """Bo'sh vaqtlar ro'yxati.

    windows - shifokorning shu kundagi ish oraliqlari [(time, time), ...]
    busy    - band oraliqlar [(datetime, datetime), ...]  (bekor qilinmagan qabullar)
    now     - berilsa, o'tib ketgan vaqtlar chiqarib tashlanadi
    """
    step = timedelta(minutes=clamp_step(step_minutes))
    result = set()
    for w_start, w_end in windows:
        cur = datetime.combine(day, w_start)
        end = datetime.combine(day, w_end)
        while cur + step <= end:
            slot_end = cur + step
            in_future = now is None or cur > now
            if in_future and not any(overlaps(cur, slot_end, b0, b1) for b0, b1 in busy):
                result.add(cur.time())
            cur = slot_end
    return sorted(result)


def find_overlapping_windows(windows):
    """Bir kundagi ish oraliqlari ichida ustma-ust tushganini topadi. Topilsa (a, b) juftligi, aks holda None."""
    ordered = sorted(windows, key=lambda w: (w[0], w[1]))
    for prev, nxt in zip(ordered, ordered[1:]):
        if overlaps(datetime.combine(date.min, prev[0]), datetime.combine(date.min, prev[1]),
                    datetime.combine(date.min, nxt[0]), datetime.combine(date.min, nxt[1])):
            return prev, nxt
    return None


def fits_in_windows(day, start, minutes, windows):
    """Qabul (start dan minutes daqiqa) ish oraliqlaridan birining ichiga to'liq sig'adimi?"""
    s, e = interval(day, start, minutes)
    for w_start, w_end in windows:
        if datetime.combine(day, w_start) <= s and e <= datetime.combine(day, w_end):
            return True
    return False
