"""Dorixona hisoblari: dorixona ro'yxatdan o'tkazish/tasdiqlash, xodimlar va kuryerlar.

Xavfsizlik: dorixona akkaunti (role='pharmacy') pharmacy_accounts jadvali orqali FAQAT BITTA dorixonaga bog'lanadi; barcha
dorixona kabineti so'rovlari shu bog'lanish bo'yicha cheklanadi. Mavjud rollar (user/doctor/admin) o'zgarmaydi."""
import logging

from ..core.geo import parse_coord, valid_coords
from ..core.security_utils import PHONE_RE, password_error
from ..extensions import db
from ..models import Courier, Pharmacy, PharmacyAccount, PHARMACY_STATUS, User
from ..utils import gen_password, make_login
from .audit_service import audit
from .notification_service import notify, notify_admins

log = logging.getLogger("medcare.pharmacy_accounts")


class AccountError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato matni."""


def _clean(value, n):
    return " ".join(str(value or "").split())[:n]


def _raw(data, key):
    value = data.get(key)
    return "" if value is None else str(value).strip()


def _new_user(first, last, phone, role, prefix, password=None):
    first, last, phone = _clean(first, 60), _clean(last, 60), _clean(phone, 30)
    if not first or not last:
        raise AccountError("Ism va familiyani kiriting.")
    if not PHONE_RE.match(phone):
        raise AccountError("Telefon raqamini to'g'ri kiriting. Masalan: +998 90 123 45 67")
    if User.query.filter_by(phone=phone).first():
        raise AccountError("Bu telefon raqami boshqa hisobda mavjud.")
    if password is not None:
        err = password_error(password)
        if err:
            raise AccountError(err)
    pw = password or gen_password()
    user = User(login=make_login(prefix), first_name=first, last_name=last, phone=phone, role=role)
    user.set_password(pw)
    db.session.add(user)
    db.session.flush()
    return user, pw


def clean_pharmacy_data(data):
    name, address = _clean(data.get("name"), 120), _clean(data.get("address"), 255)
    phone, hours = _clean(data.get("phone"), 30), _clean(data.get("work_hours"), 80) or "08:00 - 22:00"
    if len(name) < 3:
        raise AccountError("Dorixona nomini kiriting (kamida 3 belgi).")
    if len(address) < 5:
        raise AccountError("Dorixona manzilini kiriting.")
    if phone and not PHONE_RE.match(phone):
        raise AccountError("Dorixona telefon raqamini to'g'ri kiriting.")
    lat, lng = parse_coord(data.get("lat")), parse_coord(data.get("lng"))
    if _raw(data, "lat") or _raw(data, "lng"):
        if not valid_coords(lat, lng):
            raise AccountError("Dorixona joylashuvi (GPS) noto'g'ri. Xaritada qaytadan belgilang.")
    else:
        lat = lng = None
    return {"name": name, "address": address, "phone": phone, "work_hours": hours, "lat": lat, "lng": lng}


def register_pharmacy(data, owner, password=None, status="pending"):
    """Yangi dorixona va uning EGA akkauntini yaratadi. (pharmacy, user, parol). Commit chaqiruvchida.
    password berilmasa avtomatik yaratiladi (admin yaratganda). Ommaviy ro'yxatdan o'tishda status='pending' — admin tasdiqlaydi."""
    clean = clean_pharmacy_data(data)
    user, pw = _new_user(owner.get("first_name"), owner.get("last_name"), owner.get("phone"), "pharmacy", "ph", password)
    pharmacy = Pharmacy(status=status, **clean)
    db.session.add(pharmacy)
    db.session.flush()
    db.session.add(PharmacyAccount(user_id=user.id, pharmacy_id=pharmacy.id, member_role="owner", is_active=True))
    db.session.flush()
    audit("pharmacy_register", f"pharmacy:{pharmacy.id}", f"{pharmacy.name} ({status})", actor=user)
    if status == "pending":
        notify_admins(f"Yangi dorixona tasdiqlash kutmoqda: «{pharmacy.name}».")
    return pharmacy, user, pw


def add_staff(pharmacy, first, last, phone):
    """Dorixona xodimi akkaunti. (user, parol)."""
    user, pw = _new_user(first, last, phone, "pharmacy", "ph")
    db.session.add(PharmacyAccount(user_id=user.id, pharmacy_id=pharmacy.id, member_role="staff", is_active=True))
    db.session.flush()
    audit("pharmacy_staff_add", f"pharmacy:{pharmacy.id}", f"user:{user.id}")
    return user, pw


def create_courier(first, last, phone, pharmacy_id=None, vehicle=""):
    """Kuryer akkaunti (role='courier'). pharmacy_id bo'sh bo'lsa platforma kuryeri. (courier, parol)."""
    if pharmacy_id is not None and db.session.get(Pharmacy, pharmacy_id) is None:
        raise AccountError("Dorixona topilmadi.")
    user, pw = _new_user(first, last, phone, "courier", "cr")
    courier = Courier(user_id=user.id, pharmacy_id=pharmacy_id, phone=_clean(phone, 30), vehicle=_clean(vehicle, 40), is_active=True)
    db.session.add(courier)
    db.session.flush()
    audit("courier_add", f"courier:{courier.id}", f"pharmacy:{pharmacy_id}")
    return courier, pw


def set_pharmacy_status(pharmacy, status, actor):
    """Admin: dorixonani tasdiqlaydi / rad etadi / to'xtatadi. (ok, xabar). Commit chaqiruvchida."""
    if status not in PHARMACY_STATUS:
        return False, "Noto'g'ri holat."
    old = pharmacy.status or "approved"
    if old == status:
        return False, "Dorixona allaqachon shu holatda."
    pharmacy.status = status
    audit("pharmacy_status", f"pharmacy:{pharmacy.id}", f"{old} -> {status}", actor=actor)
    texts = {"approved": "Dorixonangiz tasdiqlandi. Endi buyurtmalar qabul qila olasiz.",
             "rejected": "Dorixonangiz arizasi rad etildi. Batafsil ma'lumot uchun administratorga murojaat qiling.",
             "suspended": "Dorixonangiz vaqtincha to'xtatildi."}
    if status in texts:
        for acc in PharmacyAccount.query.filter_by(pharmacy_id=pharmacy.id, is_active=True).all():
            notify(acc.user_id, texts[status], kind="pharmacy_status", link="/pharmacy-panel/")
    return True, f"Dorixona holati: {PHARMACY_STATUS[status]}."
