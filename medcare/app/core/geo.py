"""GPS yordamchilari: koordinata tekshiruvi, masofa (Haversine) va yetkazib berish narxi. Sof Python."""
import math

EARTH_RADIUS_KM = 6371.0088


def parse_coord(value):
    """Matn/son -> float. Vergul ham qabul qilinadi ('41,311'). Noto'g'ri qiymat (nan, inf, matn) -> None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(str(value).strip().replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def valid_coords(lat, lng):
    """Haqiqiy koordinata: -90..90, -180..180. (0, 0) ("Null Island") odatda xato qiymat — rad etiladi."""
    if lat is None or lng is None:
        return False
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return False
    return not (lat == 0 and lng == 0)


def haversine_km(lat1, lng1, lat2, lng2):
    """Ikki nuqta orasidagi masofa (km), yer sirti bo'ylab."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def delivery_fee(distance_km, base, per_km, max_fee, round_to=500):
    """Yetkazib berish narxi: base + per_km * masofa, max_fee dan oshmaydi, round_to ga yuqoriga yaxlitlanadi.
    Masofa noma'lum bo'lsa (dorixona koordinatasi yo'q) — base narx."""
    if distance_km is None:
        return int(min(base, max_fee))
    fee = min(base + per_km * max(distance_km, 0.0), max_fee)
    fee = math.ceil(fee / round_to) * round_to
    return int(min(fee, max_fee))


def format_distance(km):
    if km is None:
        return "—"
    if km < 1:
        return f"{max(10, int(round(km * 100) * 10))} m"
    return f"{km:.1f} km"
