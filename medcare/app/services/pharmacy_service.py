"""Dorixona: savat, eng yaqin dorixonani topish, buyurtma berish, holatlarni boshqarish.

OMBOR (stock) xavfsizligi: zaxira ATOMIK kamayadi:
    UPDATE medicines SET stock = stock - :qty WHERE id = :id AND stock >= :qty
rowcount == 1 bo'lsa muvaffaqiyatli. Barcha qadamlar bitta tranzaksiyada. Buyurtma rad etilsa/bekor qilinsa, holat o'zgarishi
ham ATOMIK (UPDATE ... WHERE status = <eski>) — shuning uchun zaxira aynan bir marta qaytariladi.
Retseptli dorilar hech qachon savatga/buyurtmaga kirmaydi (har bir bosqichda qayta tekshiriladi)."""
import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from flask import current_app
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from ..core.dispatch import OfferLine, PharmacyOffer, rank_options
from ..core.geo import delivery_fee, format_distance, haversine_km, parse_coord, valid_coords
from ..core.search import drug_key
from ..core.security_utils import PHONE_RE
from ..core.status_rules import (ORDER_ACTIVE, ORDER_RELEASES_STOCK, ORDER_TRANSITIONS, PATIENT_CANCELLABLE_ORDER,
                                 can_transition, order_actor_may_set)
from ..extensions import db
from ..models import (Courier, DeliveryAddress, Medicine, Order, OrderItem, Pharmacy, PharmacyAccount, ORDER_STATUS,
                      approved_pharmacy_filter)
from ..utils import now_local
from .audit_service import audit
from .notification_service import notify

log = logging.getLogger("medcare.pharmacy")


class OrderError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato matni."""


# =====================================================================================================
#  Savat
# =====================================================================================================
@dataclass(frozen=True)
class CartLine:
    key: str            # dori nomi kaliti (turli dorixonalardagi bir xil dori)
    name: str
    qty: int


def parse_cart(raw_cart, max_qty):
    """Session'dagi savatni tozalaydi: {'12': 3} -> {12: 3}. Noto'g'ri/manfiy qiymatlar tashlab yuboriladi."""
    result = {}
    if not isinstance(raw_cart, dict):
        return result
    for key, value in raw_cart.items():
        try:
            med_id, qty = int(key), int(value)
        except (TypeError, ValueError):
            continue
        if med_id > 0 and qty > 0:
            result[med_id] = min(qty, max_qty)
    return result


def cart_lines(raw_cart, max_qty=20):
    """Savat -> nom kaliti bo'yicha jamlangan qatorlar (retseptli va mavjud bo'lmagan dorilar chiqarib tashlanadi)."""
    parsed = parse_cart(raw_cart, max_qty)
    if not parsed:
        return []
    merged = {}
    for m in Medicine.query.filter(Medicine.id.in_(list(parsed))).all():
        if m.requires_prescription:
            continue
        key = m.name_key or drug_key(m.name)
        entry = merged.setdefault(key, [m.name, 0])
        entry[1] = min(entry[1] + parsed[m.id], max_qty)
    return sorted((CartLine(k, n, q) for k, (n, q) in merged.items()), key=lambda l: l.name)


# =====================================================================================================
#  Eng yaqin va eng mos dorixonani topish
# =====================================================================================================
def find_options(lines, lat=None, lng=None, exclude_ids=()):
    """Savatdagi dorilar mavjud bo'lgan dorixonalar: [(RankedOption, Pharmacy), ...]. Tartib: to'liq mavjud + eng yaqin birinchi."""
    cfg = current_app.config
    if not lines:
        return []
    keys = [l.key for l in lines]
    meds = (Medicine.query.join(Pharmacy, Medicine.pharmacy_id == Pharmacy.id)
            .filter(approved_pharmacy_filter(), Medicine.name_key.in_(keys), Medicine.requires_prescription.is_not(True),
                    Medicine.stock > 0).all())
    by_pharmacy = {}
    for m in meds:
        if m.pharmacy_id in exclude_ids:
            continue
        by_pharmacy.setdefault(m.pharmacy_id, {}).setdefault(m.name_key, []).append(m)
    if not by_pharmacy:
        return []
    pharmacies = {p.id: p for p in Pharmacy.query.filter(Pharmacy.id.in_(list(by_pharmacy))).all()}
    have_user_pos = valid_coords(lat, lng)
    offers = []
    for pid, ph in pharmacies.items():
        ok_lines, missing = [], []
        for l in lines:
            enough = [m for m in by_pharmacy[pid].get(l.key, []) if (m.stock or 0) >= l.qty]
            if not enough:
                missing.append(l.name)
                continue
            m = min(enough, key=lambda x: (x.price or 0, x.id))
            ok_lines.append(OfferLine(l.key, m.name, m.id, m.price or 0, l.qty, m.stock or 0))
        dist = haversine_km(lat, lng, ph.lat, ph.lng) if have_user_pos and ph.has_coords else None
        offers.append(PharmacyOffer(pid, ph.name, dist, tuple(ok_lines), tuple(missing)))
    ranked = rank_options(offers, len(lines), cfg["MAX_DELIVERY_KM"] if have_user_pos else None)
    top = ranked[:cfg["DISPATCH_MAX_OPTIONS"]]
    best = next((r for r in ranked if r.recommended), None)
    if best is not None and best not in top:
        top.append(best)                                    # tavsiya etilgani ro'yxatdan tushib qolmasin
    return [(r, pharmacies[r.offer.pharmacy_id]) for r in top]


def option_to_dict(opt, pharmacy):
    cfg = current_app.config
    o = opt.offer
    fee = delivery_fee(o.distance_km, cfg["DELIVERY_BASE_FEE"], cfg["DELIVERY_FEE_PER_KM"], cfg["DELIVERY_FEE_MAX"])
    return {
        "pharmacy_id": pharmacy.id, "name": pharmacy.name, "address": pharmacy.address, "phone": pharmacy.phone,
        "work_hours": pharmacy.work_hours, "lat": pharmacy.lat, "lng": pharmacy.lng,
        "distance_km": round(o.distance_km, 2) if o.distance_km is not None else None,
        "distance_text": format_distance(o.distance_km),
        "complete": opt.complete, "deliverable": opt.deliverable,
        "recommended": opt.recommended, "nearest": opt.nearest, "cheapest": opt.cheapest,
        "subtotal": o.total, "delivery_fee": fee, "total": o.total + fee,
        "lines": [{"medicine_id": l.medicine_id, "name": l.name, "qty": l.qty, "price": l.price, "sum": l.price * l.qty} for l in o.lines],
        "missing": list(o.missing),
    }


# =====================================================================================================
#  Manzil
# =====================================================================================================
def _raw(data, key):
    value = data.get(key)
    return "" if value is None else str(value).strip()


def clean_address(data):
    """Forma ma'lumotlaridan manzilni tozalaydi. (dict, xato). Koordinatalar ixtiyoriy (GPS ruxsati berilmasa, qo'lda manzil ishlaydi)."""
    def clip(key, n):
        return " ".join(_raw(data, key).split())[:n]

    base = clip("address", 200)
    if len(base) < 5:
        return None, "Yetkazib berish manzilini kiriting (kamida 5 belgi)."
    street, house, apartment, extra = clip("street", 120), clip("house", 30), clip("apartment", 30), clip("extra", 80)
    lat, lng = parse_coord(data.get("lat")), parse_coord(data.get("lng"))
    if _raw(data, "lat") or _raw(data, "lng"):
        if not valid_coords(lat, lng):
            return None, "Xaritadagi joylashuv noto'g'ri. Pinni qaytadan joylashtiring yoki manzilni qo'lda kiriting."
    else:
        lat = lng = None
    parts = [base]
    if house and house not in base:
        parts.append(f"uy {house}")
    if apartment:
        parts.append(f"xonadon {apartment}")
    if extra:
        parts.append(extra)
    return {"text": base, "full": ", ".join(parts)[:255], "street": street, "house": house, "apartment": apartment,
            "extra": extra, "lat": lat, "lng": lng}, None


def _save_address(user, addr):
    """Manzilni foydalanuvchining saqlangan manzillariga qo'shadi (bir xil matn bo'lsa yangilaydi). Chegara: MAX_ADDRESSES_PER_USER."""
    row = DeliveryAddress.query.filter_by(user_id=user.id, address=addr["text"]).first()
    if row is None:
        limit = current_app.config["MAX_ADDRESSES_PER_USER"]
        existing = DeliveryAddress.query.filter_by(user_id=user.id).order_by(DeliveryAddress.id).all()
        if len(existing) >= limit:
            for old in existing:
                if not old.is_default:
                    db.session.delete(old)                  # eng eskisini almashtiradi
                    break
        row = DeliveryAddress(user_id=user.id, address=addr["text"], is_default=not existing)
        db.session.add(row)
    row.street, row.house, row.apartment, row.extra = addr["street"], addr["house"], addr["apartment"], addr["extra"]
    row.lat, row.lng = addr["lat"], addr["lng"]
    db.session.flush()
    return row


# =====================================================================================================
#  Buyurtma berish
# =====================================================================================================
def _money(value):
    return f"{int(value or 0):,}".replace(",", " ") + " so'm"


def _why_unavailable(pharmacy_id, line):
    m = Medicine.query.filter(Medicine.pharmacy_id == pharmacy_id, Medicine.name_key == line.key).first()
    if m is not None and m.requires_prescription:
        return f"«{line.name}» faqat shifokor retsepti bilan beriladi."
    return f"«{line.name}» bu dorixonada yetarli emas."


def place_order(user, pharmacy_id, lines, address, phone, now=None, previous_order_id=None):
    """Buyurtmani TANLANGAN dorixonaga yuboradi. (True, order) yoki (False, xato matni)."""
    now = now or now_local()
    cfg = current_app.config
    if not lines:
        return False, "Savatcha bo'sh."
    phone = " ".join((phone or "").split())[:30]
    if not PHONE_RE.match(phone):
        return False, "Telefon raqamini to'g'ri kiriting. Masalan: +998 90 123 45 67"
    addr, err = clean_address(address or {})
    if err:
        return False, err
    pharmacy = db.session.get(Pharmacy, pharmacy_id) if pharmacy_id else None
    if pharmacy is None or not pharmacy.is_approved:
        return False, "Bu dorixona hozir buyurtma qabul qilmaydi."
    distance = None
    if addr["lat"] is not None and pharmacy.has_coords:
        distance = haversine_km(addr["lat"], addr["lng"], pharmacy.lat, pharmacy.lng)
        if distance > cfg["MAX_DELIVERY_KM"]:
            return False, (f"Bu dorixona {format_distance(distance)} masofada — yetkazib berish hududidan tashqarida "
                           f"({cfg['MAX_DELIVERY_KM']:g} km gacha). Boshqa dorixonani tanlang.")
    try:
        order = Order(user_id=user.id, status="new", total=0, pharmacy_id=pharmacy.id, phone=phone,
                      delivery_address=addr["full"], delivery_lat=addr["lat"], delivery_lng=addr["lng"],
                      response_deadline=now + timedelta(minutes=cfg["PHARMACY_RESPONSE_MINUTES"]),
                      previous_order_id=previous_order_id, created_at=now)   # yangi buyurtmalarda vaqt server mahalliy vaqti
        total = 0
        for line in sorted(lines, key=lambda l: l.key):           # bir xil tartibda qulflash -> o'zaro kutib qolish xavfi kam
            candidates = (Medicine.query.filter(Medicine.pharmacy_id == pharmacy.id, Medicine.name_key == line.key,
                                                Medicine.requires_prescription.is_not(True))
                          .order_by(Medicine.price, Medicine.id).all())
            for m in candidates:
                res = db.session.execute(
                    update(Medicine).where(Medicine.id == m.id, Medicine.stock >= line.qty)
                    .values(stock=Medicine.stock - line.qty).execution_options(synchronize_session=False))
                if res.rowcount == 1:                              # ATOMIK: yetarli bo'lsa kamaydi
                    price = db.session.execute(select(Medicine.price).where(Medicine.id == m.id)).scalar_one() or 0
                    order.items.append(OrderItem(medicine_id=m.id, quantity=line.qty, price=price))   # narx server tomonda database'dan
                    total += price * line.qty
                    break
            else:
                raise OrderError(_why_unavailable(pharmacy.id, line))
        order.total = total
        order.delivery_fee = delivery_fee(distance, cfg["DELIVERY_BASE_FEE"], cfg["DELIVERY_FEE_PER_KM"], cfg["DELIVERY_FEE_MAX"])
        order.address_id = _save_address(user, addr).id
        db.session.add(order)
        db.session.flush()
        for acc in PharmacyAccount.query.filter_by(pharmacy_id=pharmacy.id, is_active=True).all():
            notify(acc.user_id, f"Yangi buyurtma №{order.id}: {_money(order.total)}. Iltimos, {cfg['PHARMACY_RESPONSE_MINUTES']} daqiqa ichida javob bering.",
                   kind="order_new", ref_id=order.id, link="/pharmacy-panel/orders?status=new", event_key=f"order_new:{order.id}:{acc.user_id}")
        notify(user.id, f"Buyurtmangiz №{order.id} «{pharmacy.name}» dorixonasiga yuborildi. Dorixona {cfg['PHARMACY_RESPONSE_MINUTES']} daqiqa ichida javob beradi.",
               kind="order_sent", ref_id=order.id, link=f"/pharmacy/orders/{order.id}")
        db.session.commit()
        return True, order
    except OrderError as e:
        db.session.rollback()                                      # hozirgacha kamaytirilgan zaxira ham qaytadi
        return False, str(e)
    except (OperationalError, IntegrityError):
        db.session.rollback()
        log.exception("Buyurtma berishda database xatosi (user_id=%s)", user.id)
        return False, "Tizim band. Bir necha soniyadan keyin qayta urinib ko'ring."
    except Exception:
        db.session.rollback()
        log.exception("Buyurtma berishda kutilmagan xato (user_id=%s)", user.id)
        raise

from flask import request


def checkout(user, raw_cart, max_qty, form_data=None):
    """Savatdagi dorilar bo'yicha buyurtmani rasmiylashtiradi: (ok, order_yoki_xabar)."""
    data = form_data if form_data is not None else request.form
    lines = cart_lines(raw_cart, max_qty)
    if not lines:
        return False, "Savatchangiz bo'sh yoki undagi dorilar mavjud emas."

    pharmacy_id = None
    if data:
        raw_pid = data.get("pharmacy_id")
        if raw_pid not in (None, ""):
            try:
                pharmacy_id = int(raw_pid)
            except (TypeError, ValueError):
                pharmacy_id = None

    address = {
        "address": (data.get("address", "") if data else "") or getattr(user, "address", "") or "",
        "street": data.get("street", "") if data else "",
        "house": data.get("house", "") if data else "",
        "apartment": data.get("apartment", "") if data else "",
        "extra": data.get("extra", "") if data else "",
        "lat": data.get("lat") if data else None,
        "lng": data.get("lng") if data else None,
    }
    phone = (data.get("phone", "") if data else "") or getattr(user, "phone", "") or ""

    return place_order(user, pharmacy_id, lines, address, phone)

# =====================================================================================================
#  Rad etilgan buyurtma o'rniga boshqa dorixona
# =====================================================================================================
def _chain_pharmacy_ids(order):
    ids, cur, guard = set(), order, 0
    while cur is not None and guard < 20:
        if cur.pharmacy_id:
            ids.add(cur.pharmacy_id)
        cur = db.session.get(Order, cur.previous_order_id) if cur.previous_order_id else None
        guard += 1
    return ids


def order_lines(order):
    merged = {}
    for it in order.items:
        if it.medicine is None:
            continue
        key = it.medicine.name_key or drug_key(it.medicine.name)
        entry = merged.setdefault(key, [it.medicine.name, 0])
        entry[1] += it.quantity or 0
    return sorted((CartLine(k, n, q) for k, (n, q) in merged.items() if q > 0), key=lambda l: l.name)


def alternatives(order, user):
    """Rad etilgan (yoki javobsiz) buyurtma uchun boshqa dorixonalar (oldin tanlanganlar chiqarib tashlanadi). (variantlar, xato)."""
    if order.user_id != user.id:
        return None, "Bu buyurtma sizga tegishli emas."
    if order.status != "rejected":
        return None, "Faqat rad etilgan buyurtma uchun boshqa dorixona tanlash mumkin."
    return find_options(order_lines(order), order.delivery_lat, order.delivery_lng, exclude_ids=_chain_pharmacy_ids(order)), None


def reorder(order, pharmacy_id, user, now=None):
    """Rad etilgan buyurtma o'rniga tanlangan dorixonaga yangi buyurtma. (ok, order|xabar)."""
    options, err = alternatives(order, user)
    if err:
        return False, err
    if Order.query.filter_by(previous_order_id=order.id).first():
        return False, "Bu buyurtma uchun yangi dorixona allaqachon tanlangan."
    if pharmacy_id not in {ph.id for _, ph in options}:
        return False, "Bu dorixona tanlangan dorilarni yetkaza olmaydi."
    address = {"address": order.delivery_address, "lat": order.delivery_lat, "lng": order.delivery_lng}
    return place_order(user, pharmacy_id, order_lines(order), address, order.phone, now=now, previous_order_id=order.id)


# =====================================================================================================
#  Buyurtma holatlari
# =====================================================================================================
def _order_actor(user, order):
    """Foydalanuvchi shu buyurtmaga nisbatan kim: admin / pharmacy (aynan shu dorixona) / courier (tayinlangan) / patient / None."""
    if user is None:
        return "system"
    if user.role == "admin":
        return "admin"
    acc = user.pharmacy_account if user.role == "pharmacy" else None
    if acc is not None and acc.is_active and order.pharmacy_id and acc.pharmacy_id == order.pharmacy_id:
        return "pharmacy"
    courier = user.courier_profile if user.role == "courier" else None
    if courier is not None and courier.is_active and order.courier_id == courier.id:
        return "courier"
    if order.user_id == user.id:
        return "patient"
    return None


def order_actor(user, order):
    return _order_actor(user, order)


_USER_TEXT = {
    "accepted": "Dorixona buyurtmangizni qabul qildi.",
    "processing": "Buyurtmangiz tayyorlanmoqda.",
    "ready": "Buyurtmangiz tayyor.",
    "courier_assigned": "Buyurtmangiz kuryerga topshirildi.",
    "delivering": "Buyurtmangiz yetkazilmoqda.",
    "delivered": "Buyurtmangiz yetkazib berildi. Rahmat!",
}


def transition_order(order_id, new_status, actor, reason=None, courier_id=None, now=None):
    """Buyurtma holatini qat'iy qoidalar bilan o'zgartiradi. (ok, xabar).
    actor=None — tizim (masalan, dorixona javob bermadi). Rad etish/bekor qilishda zaxira aynan bir marta qaytariladi."""
    now = now or now_local()
    order = db.session.get(Order, order_id)
    if order is None:
        return False, "Buyurtma topilmadi."
    if new_status not in ORDER_STATUS:
        return False, "Noto'g'ri holat."
    kind = _order_actor(actor, order)
    allowed = (new_status == "rejected") if kind == "system" else (kind is not None and order_actor_may_set(kind, new_status))
    if not allowed:
        return False, "Sizda bu amalni bajarish huquqi yo'q."
    old = order.status
    if not can_transition(ORDER_TRANSITIONS, old, new_status):
        return False, f"«{ORDER_STATUS.get(old, old)}» holatidagi buyurtmani «{ORDER_STATUS[new_status]}» holatiga o'tkazib bo'lmaydi."
    if kind == "patient" and old not in PATIENT_CANCELLABLE_ORDER:
        return False, "Tayyorlash boshlangach buyurtmani bekor qilib bo'lmaydi. Dorixona bilan bog'laning."
    reason = " ".join((reason or "").split())[:255] or None
    if new_status in ORDER_RELEASES_STOCK and kind in ("pharmacy", "admin") and (reason is None or len(reason) < 3):
        return False, "Sababni yozing (kamida 3 belgi)."
    extra = {}
    courier = None
    if new_status == "courier_assigned":
        courier = db.session.get(Courier, courier_id) if courier_id else None
        if courier is None or not courier.is_active or courier.pharmacy_id not in (None, order.pharmacy_id):
            return False, "Kuryerni tanlang (faol va shu dorixonaga tegishli)."
        extra["courier_id"] = courier.id
    if new_status == "accepted":
        extra["accepted_at"] = now
    elif new_status == "ready":
        extra["ready_at"] = now
    elif new_status == "delivered":
        extra["delivered_at"] = now
    elif new_status in ORDER_RELEASES_STOCK:
        extra["reject_reason"] = reason or ("Bemor bekor qildi." if kind == "patient" else None)
    try:
        # ATOMIK: holat hali ham `old` bo'lsa o'zgaradi. Parallel so'rovlardan faqat bittasi o'tadi.
        res = db.session.execute(update(Order).where(Order.id == order.id, Order.status == old)
                                 .values(status=new_status, **extra).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            db.session.rollback()
            return False, "Buyurtma holati boshqa tomonidan o'zgartirildi. Sahifani yangilang."
        if new_status in ORDER_RELEASES_STOCK:
            for med_id, qty in db.session.execute(select(OrderItem.medicine_id, OrderItem.quantity)
                                                  .where(OrderItem.order_id == order.id)).all():
                if med_id:
                    db.session.execute(update(Medicine).where(Medicine.id == med_id).values(stock=Medicine.stock + (qty or 0))
                                       .execution_options(synchronize_session=False))
        _notify_transition(order, new_status, kind, reason, courier)
        if kind in ("admin", "pharmacy", "courier"):
            audit("order_status", f"order:{order.id}", f"{old} -> {new_status}" + (f" ({reason})" if reason else ""), actor=actor)
        db.session.commit()
        return True, "Buyurtma bekor qilindi, dorilar omborga qaytarildi." if new_status in ORDER_RELEASES_STOCK else "Buyurtma holati yangilandi."
    except Exception:
        db.session.rollback()
        log.exception("Buyurtma holatini o'zgartirishda xato (order_id=%s, %s -> %s)", order_id, old, new_status)
        raise


def _notify_transition(order, new_status, kind, reason, courier):
    link = f"/pharmacy/orders/{order.id}"
    ph_name = order.pharmacy.name if order.pharmacy else "Dorixona"
    if new_status in _USER_TEXT:
        notify(order.user_id, f"№{order.id}: {_USER_TEXT[new_status]}", kind=f"order_{new_status}", ref_id=order.id, link=link)
    if new_status == "courier_assigned" and courier is not None:
        notify(courier.user_id, f"Sizga yangi buyurtma biriktirildi: №{order.id}.", kind="order_courier", ref_id=order.id, link="/courier/")
    if new_status == "rejected":
        why = f" Sabab: {reason}." if reason else ""
        notify(order.user_id, f"«{ph_name}» buyurtma №{order.id} ni rad etdi.{why} Boshqa dorixonani tanlashingiz mumkin.",
               kind="order_rejected", ref_id=order.id, link=f"/pharmacy/orders/{order.id}/alternatives")
    elif new_status == "cancelled":
        if kind == "patient" and order.pharmacy_id:
            for acc in PharmacyAccount.query.filter_by(pharmacy_id=order.pharmacy_id, is_active=True).all():
                notify(acc.user_id, f"Bemor buyurtma №{order.id} ni bekor qildi.", kind="order_cancelled", ref_id=order.id,
                       link="/pharmacy-panel/orders?status=history")
        else:
            why = f" Sabab: {reason}." if reason else ""
            notify(order.user_id, f"Buyurtmangiz №{order.id} bekor qilindi.{why}", kind="order_cancelled", ref_id=order.id, link=link)


def cancel_order(order_id, actor):
    """Buyurtmani bekor qiladi (zaxira qaytadi). Eski nom bilan moslik uchun."""
    return transition_order(order_id, "cancelled", actor)


def set_order_status(order_id, new_status, actor, reason=None, courier_id=None):
    """Admin: buyurtma holatini qoidalar bo'yicha o'zgartiradi. Eski nom bilan moslik uchun."""
    return transition_order(order_id, new_status, actor, reason=reason, courier_id=courier_id)


def expire_unanswered_orders(now=None):
    """Dorixona belgilangan muddatda javob bermagan buyurtmalarni rad etadi (zaxira qaytadi) va bemorga boshqa dorixona taklif qiladi."""
    now = now or now_local()
    ids = [i for (i,) in db.session.query(Order.id).filter(Order.status == "new", Order.pharmacy_id.is_not(None),
                                                            Order.response_deadline <= now).all()]
    count = 0
    for oid in ids:
        ok, _ = transition_order(oid, "rejected", None, reason="Dorixona belgilangan muddatda javob bermadi", now=now)
        count += 1 if ok else 0
    return count


# =====================================================================================================
#  Statistika (dorixona kabineti)
# =====================================================================================================
def pharmacy_stats(pharmacy_id, day):
    """Kunlik va oylik statistika: yetkazilgan buyurtmalar soni va tushum; yangi buyurtmalar."""
    day_start = datetime.combine(day, time.min)
    month_start = day_start.replace(day=1)

    def agg(since, until=None):
        q = db.session.query(func.count(Order.id), func.coalesce(func.sum(Order.total), 0)).filter(
            Order.pharmacy_id == pharmacy_id, Order.status == "delivered", Order.delivered_at >= since)
        if until is not None:
            q = q.filter(Order.delivered_at < until)
        n, revenue = q.one()
        return {"orders": int(n or 0), "revenue": int(revenue or 0)}

    base = Order.query.filter(Order.pharmacy_id == pharmacy_id)
    return {
        "today": agg(day_start, day_start + timedelta(days=1)),
        "month": agg(month_start),
        "new": base.filter(Order.status == "new").count(),
        "active": base.filter(Order.status.in_([s for s in ORDER_ACTIVE if s != "new"])).count(),
        "rejected_today": base.filter(Order.status == "rejected", Order.created_at >= day_start).count(),
    }


def pharmacy_daily_series(pharmacy_id, day, days=14):
    """Oxirgi `days` kun bo'yicha yetkazilgan buyurtmalar: [(sana, soni, tushum)]."""
    start = datetime.combine(day - timedelta(days=days - 1), time.min)
    rows = (db.session.query(func.date(Order.delivered_at), func.count(Order.id), func.coalesce(func.sum(Order.total), 0))
            .filter(Order.pharmacy_id == pharmacy_id, Order.status == "delivered", Order.delivered_at >= start)
            .group_by(func.date(Order.delivered_at)).all())
    by_day = {str(d): (int(n), int(rev)) for d, n, rev in rows}
    out = []
    for i in range(days):
        d = (day - timedelta(days=days - 1 - i))
        n, rev = by_day.get(d.isoformat(), (0, 0))
        out.append((d, n, rev))
    return out
