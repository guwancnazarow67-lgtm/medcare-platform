"""Dorixona tanlash: kerakli dorilar mavjud bo'lgan dorixonalarni masofa va narx bo'yicha saralash va eng mosini tavsiya qilish.
Sof Python (database'siz) — tez va aniq test qilinadi."""
from dataclasses import dataclass


@dataclass(frozen=True)
class OfferLine:
    key: str
    name: str
    medicine_id: int
    price: int
    qty: int
    stock: int


@dataclass(frozen=True)
class PharmacyOffer:
    """Bitta dorixonaning savatcha bo'yicha taklifi."""
    pharmacy_id: int
    name: str
    distance_km: object          # float yoki None (koordinata noma'lum)
    lines: tuple                 # mavjud dorilar (OfferLine)
    missing: tuple               # mavjud bo'lmagan dorilar nomlari

    @property
    def total(self):
        return sum(l.price * l.qty for l in self.lines)


@dataclass
class RankedOption:
    offer: PharmacyOffer
    complete: bool               # barcha dorilar mavjudmi
    deliverable: bool            # yetkazib berish hududidami
    nearest: bool = False
    cheapest: bool = False
    recommended: bool = False
    score: object = None


def _norm(value, lo, hi):
    return 0.0 if hi <= lo else (value - lo) / (hi - lo)


def rank_options(offers, needed_count, max_km=None, w_distance=0.6, w_price=0.4):
    """Tartib: 1) barcha dori bor + hududda (masofa, narx bo'yicha), 2) qisman mavjud (kam yetishmaydigan oldin),
    3) yetkazib berish hududidan tashqarida. Tavsiya = masofa va narx bo'yicha eng yaxshi ball (faqat to'liq variantlar orasidan)."""
    options = []
    for o in offers:
        complete = not o.missing and len(o.lines) == needed_count and needed_count > 0
        deliverable = max_km is None or o.distance_km is None or o.distance_km <= max_km
        options.append(RankedOption(o, complete, deliverable))

    full = [x for x in options if x.complete and x.deliverable]
    if full:
        known = [x.offer.distance_km for x in full if x.offer.distance_km is not None]
        totals = [x.offer.total for x in full]
        d_lo, d_hi = (min(known), max(known)) if known else (0.0, 0.0)
        p_lo, p_hi = min(totals), max(totals)
        for x in full:
            d = x.offer.distance_km
            dn = 1.0 if d is None else _norm(d, d_lo, d_hi)
            x.score = w_distance * dn + w_price * _norm(x.offer.total, p_lo, p_hi)
        if known:
            nearest = min((x for x in full if x.offer.distance_km is not None), key=lambda x: (x.offer.distance_km, x.offer.total))
            nearest.nearest = True
        min(full, key=lambda x: (x.offer.total, x.offer.pharmacy_id)).cheapest = True
        min(full, key=lambda x: (x.score, x.offer.distance_km if x.offer.distance_km is not None else 1e9,
                                 x.offer.total, x.offer.pharmacy_id)).recommended = True

    def sort_key(x):
        group = 2 if not x.deliverable else (0 if x.complete else 1)
        dist = x.offer.distance_km if x.offer.distance_km is not None else 1e9
        if group == 0:
            return (0, dist, x.offer.total, x.offer.pharmacy_id)
        if group == 1:
            return (1, len(x.offer.missing), dist, x.offer.pharmacy_id)
        return (2, dist, x.offer.pharmacy_id)

    return sorted(options, key=sort_key)
