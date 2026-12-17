"""Database modellari (17 ta jadval + sevimlilar jadvali)."""
from datetime import datetime, date, timedelta, timezone
from flask_login import UserMixin
from sqlalchemy import Index, CheckConstraint, event, or_, text
from werkzeug.security import generate_password_hash, check_password_hash
from .core.geo import valid_coords
from .core.intervals import clamp_step
from .core.search import drug_key
from .extensions import db, login_manager


def utcnow():
    """UTC vaqt (database'da naive saqlanadi). datetime.utcnow() Python 3.12'da eskirgan, shuning uchun shu ishlatiladi."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

# Foydalanuvchi <-> Shifokor (sevimlilar) ko'p-ko'pga bog'lanish jadvali
favorites_table = db.Table(
    "favorites",
    db.Column("user_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column("doctor_id", db.Integer, db.ForeignKey("doctors.id"), primary_key=True),
)


class User(UserMixin, db.Model):
    """1) users — role: user / doctor / admin / pharmacy (dorixona xodimi) / courier (kuryer)"""
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(40), unique=True, nullable=False, index=True)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    phone = db.Column(db.String(30), index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), default="user", nullable=False)
    is_blocked = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    favorites = db.relationship("Doctor", secondary=favorites_table, backref="fans")

    @property
    def is_active(self):          # Flask-Login: bloklangan foydalanuvchi kira olmaydi
        return not self.is_blocked

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def set_password(self, raw):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw):
        return check_password_hash(self.password_hash, raw)


@login_manager.user_loader
def load_user(user_id):
    """Bloklangan foydalanuvchi (hatto allaqachon tizimda bo'lsa ham) darhol chiqarib yuboriladi."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    user = db.session.get(User, uid)
    return None if user is None or user.is_blocked else user


class Specialty(db.Model):
    """2) specialties"""
    __tablename__ = "specialties"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False)
    icon = db.Column(db.String(40), default="fa-stethoscope")   # Font Awesome klassi
    doctors = db.relationship("Doctor", backref="specialty")


class Clinic(db.Model):
    """4) clinics"""
    __tablename__ = "clinics"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30))
    address = db.Column(db.String(255))
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    work_hours = db.Column(db.String(80), default="08:00 - 20:00")
    image = db.Column(db.String(200))
    description = db.Column(db.Text)
    status = db.Column(db.String(12), default="approved", index=True)     # approved / suspended (admin tasdiqlaydi)
    doctors = db.relationship("Doctor", backref="clinic")


class Doctor(db.Model):
    """3) doctors"""
    __tablename__ = "doctors"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))       # shifokor kabineti (ixtiyoriy)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    specialty_id = db.Column(db.Integer, db.ForeignKey("specialties.id"))
    clinic_id = db.Column(db.Integer, db.ForeignKey("clinics.id"))
    experience_years = db.Column(db.Integer, default=0)
    price = db.Column(db.Integer, default=0)
    photo = db.Column(db.String(200))
    bio = db.Column(db.Text)
    slot_minutes = db.Column(db.Integer, default=30)
    is_active = db.Column(db.Boolean, default=True)
    user = db.relationship("User", backref=db.backref("doctor_profile", uselist=False))
    schedules = db.relationship("DoctorSchedule", backref="doctor", cascade="all, delete-orphan")
    reviews = db.relationship("Review", backref="doctor", cascade="all, delete-orphan")
    # Qabullar kaskad bilan o'chirilmaydi: shifokorni o'chirish bemorlar tarixini yo'qotmasligi kerak
    appointments = db.relationship("Appointment", backref="doctor")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def initials(self):
        return (self.first_name[:1] + self.last_name[:1]).upper()

    @property
    def rating(self):
        vals = [r.rating for r in self.reviews]
        return round(sum(vals) / len(vals), 1) if vals else 0

    @property
    def slot_step(self):
        """Qabul davomiyligi (daqiqa), xavfsiz oraliqda."""
        return clamp_step(self.slot_minutes)

    @property
    def work_hours(self):
        if not self.schedules:
            return "Jadval belgilanmagan"
        spans = {(x.start_time, x.end_time) for x in self.schedules}
        if len(spans) == 1:
            start, end = next(iter(spans))
        else:                                   # turli kunlar/oraliqlar: umumiy chegara ko'rsatiladi
            start, end = min(x.start_time for x in self.schedules), max(x.end_time for x in self.schedules)
        return f"{start:%H:%M} - {end:%H:%M}"


class DoctorSchedule(db.Model):
    """6) doctor_schedules — haftaning har bir kuni uchun ish vaqti (0=Dushanba)"""
    __tablename__ = "doctor_schedules"
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id"), nullable=False)
    weekday = db.Column(db.Integer, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)


APPT_STATUS = {
    "pending": ("Kutilmoqda", "warning"),
    "confirmed": ("Tasdiqlangan", "success"),
    "in_progress": ("Qabul davom etmoqda", "primary"),
    "cancelled": ("Bekor qilingan", "danger"),
    "done": ("Yakunlangan", "secondary"),
}
# Bemorning kelishi haqidagi javobi (smart navbat)
ARRIVAL_STATUS = {
    "unknown": "Javob kutilmoqda", "confirmed": "Keladi", "declined": "Kela olmaydi",
    "no_response": "Javob bermadi", "skipped": "Navbatni o'tkazdi",
}


class Appointment(db.Model):
    """5) appointments"""
    __tablename__ = "appointments"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id"), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    time = db.Column(db.Time, nullable=False)
    kind = db.Column(db.String(20), default="clinic")          # clinic / online
    patient_name = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    note = db.Column(db.String(500))
    status = db.Column(db.String(12), default="pending", index=True)
    duration_minutes = db.Column(db.Integer)                   # qabul davomiyligi (bo'sh bo'lsa shifokorning standart davomiyligi)
    created_at = db.Column(db.DateTime, default=utcnow)
    # --- smart navbat va shoshilinch bemorlar ---
    arrival_status = db.Column(db.String(16), default="unknown")   # bemor kelishini tasdiqlaganmi (ARRIVAL_STATUS)
    is_urgent = db.Column(db.Boolean, default=False)           # shoshilinch bemor (shifokor kiritgan)
    urgent_reason = db.Column(db.String(255))
    priority = db.Column(db.Integer, default=0)                # shoshilinch bemor ustuvorligi: 1 (yuqori) ... 3 (kritik)
    checked_in_at = db.Column(db.DateTime)                     # "bemor klinikaga keldi"
    started_at = db.Column(db.DateTime)                        # qabul boshlandi
    finished_at = db.Column(db.DateTime)                       # qabul yakunlandi
    original_time = db.Column(db.Time)                         # navbat tizimi birinchi marta ko'chirishdan oldingi asl vaqt
    user = db.relationship("User", backref="appointments")

    __table_args__ = (
        Index("ix_appt_doctor_date", "doctor_id", "date"),
        Index("ix_appt_date_status", "date", "status"),             # scheduler: bugungi faol qabullarni tez topish
        # Database darajasidagi oxirgi himoya: bir shifokorning bir vaqtiga bitta FAOL qabul (bekor qilinganlar hisobga olinmaydi)
        Index("uq_appt_active_slot", "doctor_id", "date", "time", unique=True,
              sqlite_where=text("status <> 'cancelled'"), postgresql_where=text("status <> 'cancelled'")),
    )

    @property
    def status_label(self):
        return APPT_STATUS.get(self.status, (self.status, "secondary"))[0]

    @property
    def status_color(self):
        return APPT_STATUS.get(self.status, (self.status, "secondary"))[1]

    @property
    def effective_minutes(self):
        """Qabul davomiyligi: saqlangan qiymat, bo'lmasa shifokorning joriy davomiyligi."""
        return clamp_step(self.duration_minutes or (self.doctor.slot_minutes if self.doctor else None))

    @property
    def starts_at(self):
        return datetime.combine(self.date, self.time)

    @property
    def ends_at(self):
        return self.starts_at + timedelta(minutes=self.effective_minutes)

    @property
    def kind_label(self):
        return "Onlayn konsultatsiya" if self.kind == "online" else "Klinikada qabul"

    @property
    def arrival_label(self):
        return ARRIVAL_STATUS.get(self.arrival_status or "unknown", ARRIVAL_STATUS["unknown"])


class Pharmacy(db.Model):
    """7) pharmacies"""
    __tablename__ = "pharmacies"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(255))
    phone = db.Column(db.String(30))
    work_hours = db.Column(db.String(80), default="08:00 - 22:00")
    lat = db.Column(db.Float)                                   # GPS koordinatalari (xarita va eng yaqin dorixonani topish uchun)
    lng = db.Column(db.Float)
    status = db.Column(db.String(12), default="approved", index=True)   # pending / approved / rejected / suspended
    created_at = db.Column(db.DateTime, default=utcnow)
    medicines = db.relationship("Medicine", backref="pharmacy")

    @property
    def has_coords(self):
        return valid_coords(self.lat, self.lng)

    @property
    def is_approved(self):
        return self.status in (None, "approved")

    @property
    def status_label(self):
        return PHARMACY_STATUS.get(self.status or "approved", self.status)


PHARMACY_STATUS = {"pending": "Tasdiqlanmagan", "approved": "Tasdiqlangan", "rejected": "Rad etilgan", "suspended": "To'xtatilgan"}


def approved_pharmacy_filter():
    """SQL sharti: faqat tasdiqlangan dorixonalar (eski yozuvlarda status bo'sh bo'lsa ham tasdiqlangan hisoblanadi)."""
    return or_(Pharmacy.status == "approved", Pharmacy.status.is_(None))


def approved_clinic_filter():
    """SQL sharti: faqat tasdiqlangan klinikalar (status bo'sh bo'lsa ham tasdiqlangan hisoblanadi)."""
    return or_(Clinic.status == "approved", Clinic.status.is_(None))


class MedicineCategory(db.Model):
    """9) medicine_categories"""
    __tablename__ = "medicine_categories"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    medicines = db.relationship("Medicine", backref="category")


class Medicine(db.Model):
    """8) medicines"""
    __tablename__ = "medicines"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("medicine_categories.id"))
    pharmacy_id = db.Column(db.Integer, db.ForeignKey("pharmacies.id"))
    price = db.Column(db.Integer, default=0)
    stock = db.Column(db.Integer, default=0)
    image = db.Column(db.String(200))
    description = db.Column(db.Text)
    requires_prescription = db.Column(db.Boolean, default=False)   # retseptli dori
    name_key = db.Column(db.String(160), index=True)            # nom kaliti: turli dorixonalardagi bir xil dorini topish uchun


@event.listens_for(Medicine, "before_insert")
@event.listens_for(Medicine, "before_update")
def _set_medicine_name_key(_mapper, _connection, target):
    target.name_key = drug_key(target.name)


ORDER_STATUS = {
    "new": "Yangi", "accepted": "Qabul qilindi", "processing": "Tayyorlanmoqda", "ready": "Tayyor",
    "courier_assigned": "Kuryerga topshirildi", "delivering": "Yetkazilmoqda", "delivered": "Yetkazib berildi",
    "rejected": "Rad etildi", "cancelled": "Bekor qilingan",
    "done": "Yakunlangan (eski)",                 # v2 davridagi buyurtmalar
}
ORDER_COLORS = {"new": "primary", "accepted": "info", "processing": "info", "ready": "info", "courier_assigned": "warning",
                "delivering": "warning", "delivered": "success", "rejected": "danger", "cancelled": "secondary", "done": "success"}


class Order(db.Model):
    """10) orders"""
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    total = db.Column(db.Integer, default=0)                    # dorilar summasi (yetkazib berish narxisiz)
    status = db.Column(db.String(20), default="new")            # ORDER_STATUS
    created_at = db.Column(db.DateTime, default=utcnow)
    # --- dorixonaga yetkazib berish ---
    pharmacy_id = db.Column(db.Integer, db.ForeignKey("pharmacies.id"))
    address_id = db.Column(db.Integer, db.ForeignKey("delivery_addresses.id"))
    delivery_address = db.Column(db.String(255))               # buyurtma paytidagi manzil (o'zgarmas nusxa)
    delivery_lat = db.Column(db.Float)
    delivery_lng = db.Column(db.Float)
    phone = db.Column(db.String(30))
    delivery_fee = db.Column(db.Integer, default=0)
    courier_id = db.Column(db.Integer, db.ForeignKey("couriers.id"))
    reject_reason = db.Column(db.String(255))                  # rad etish/bekor qilish sababi
    response_deadline = db.Column(db.DateTime)                 # dorixona shu vaqtgacha javob berishi kerak (server mahalliy vaqti)
    accepted_at = db.Column(db.DateTime)
    ready_at = db.Column(db.DateTime)
    delivered_at = db.Column(db.DateTime)
    previous_order_id = db.Column(db.Integer, db.ForeignKey("orders.id"))   # rad etilgan buyurtma o'rniga yangisi
    user = db.relationship("User", backref="orders")
    pharmacy = db.relationship("Pharmacy", backref="orders")
    courier = db.relationship("Courier", backref="orders")
    items = db.relationship("OrderItem", backref="order", cascade="all, delete-orphan")
    __table_args__ = (
        Index("ix_orders_user", "user_id"),
        Index("ix_orders_pharmacy_status", "pharmacy_id", "status"),
        Index("ix_orders_status_deadline", "status", "response_deadline"),   # scheduler: javobsiz buyurtmalar
    )

    @property
    def grand_total(self):
        return (self.total or 0) + (self.delivery_fee or 0)

    @property
    def status_label(self):
        return ORDER_STATUS.get(self.status, self.status)

    @property
    def status_color(self):
        return ORDER_COLORS.get(self.status, "secondary")


class OrderItem(db.Model):
    """11) order_items"""
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    medicine_id = db.Column(db.Integer, db.ForeignKey("medicines.id"))
    quantity = db.Column(db.Integer, default=1)
    price = db.Column(db.Integer, default=0)
    medicine = db.relationship("Medicine")
    __table_args__ = (Index("ix_order_items_order", "order_id"),)


class Advertisement(db.Model):
    """12) advertisements"""
    __tablename__ = "advertisements"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    text = db.Column(db.String(300))
    image = db.Column(db.String(200))
    link = db.Column(db.String(300))
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    is_active = db.Column(db.Boolean, default=True)

    @property
    def is_live(self):
        t = date.today()
        return self.is_active and (not self.start_date or self.start_date <= t) and (not self.end_date or self.end_date >= t)


class Review(db.Model):
    """13) reviews"""
    __tablename__ = "reviews"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    text = db.Column(db.String(600))
    created_at = db.Column(db.DateTime, default=utcnow)
    user = db.relationship("User", backref="reviews")
    __table_args__ = (
        Index("uq_review_user_doctor", "user_id", "doctor_id", unique=True),    # takroriy sharhlarga yo'l qo'ymaydi
        Index("ix_reviews_doctor", "doctor_id"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_review_rating"),
    )


class Notification(db.Model):
    """14) notifications"""
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    text = db.Column(db.String(300), nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    kind = db.Column(db.String(30))                            # confirm_t30 / confirm_t20 / queue_offer / queue_moved / order_* ...
    ref_id = db.Column(db.Integer)                             # kind ga qarab: tasdiqlash / taklif / buyurtma ID si
    link = db.Column(db.String(200))                           # bosilganda ochiladigan sayt ichidagi manzil


class AIConversation(db.Model):
    """15) ai_conversations"""
    __tablename__ = "ai_conversations"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(80), default="Yangi suhbat")
    created_at = db.Column(db.DateTime, default=utcnow)
    messages = db.relationship("AIMessage", backref="conversation", cascade="all, delete-orphan",
                               order_by="AIMessage.id")


class AIMessage(db.Model):
    """16) ai_messages — role: user / assistant"""
    __tablename__ = "ai_messages"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("ai_conversations.id"), nullable=False)
    role = db.Column(db.String(10), nullable=False)
    content = db.Column(db.Text, nullable=False)
    source = db.Column(db.String(12))          # javob manbai: claude / demo / fallback / emergency (foydalanuvchiga ko'rsatiladi)
    created_at = db.Column(db.DateTime, default=utcnow)


class AuditLog(db.Model):
    """17) audit_logs — admin va muhim amallar jurnali (parollar va maxfiy ma'lumotlarsiz)."""
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    actor_login = db.Column(db.String(40))
    action = db.Column(db.String(40), nullable=False, index=True)
    target = db.Column(db.String(80))
    detail = db.Column(db.String(300))
    ip = db.Column(db.String(45))


# =====================================================================================================
#  V3: dorixona kabineti, yetkazib berish, smart navbat
# =====================================================================================================
class PharmacyAccount(db.Model):
    """18) pharmacy_accounts — foydalanuvchi (role='pharmacy') va dorixona orasidagi xavfsiz bog'lanish.
    Bitta akkaunt faqat BITTA dorixonaga tegishli; dorixona ma'lumotlari shu bog'lanish orqali cheklanadi."""
    __tablename__ = "pharmacy_accounts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    pharmacy_id = db.Column(db.Integer, db.ForeignKey("pharmacies.id"), nullable=False, index=True)
    member_role = db.Column(db.String(10), default="staff")     # owner (ega) / staff (xodim)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    user = db.relationship("User", backref=db.backref("pharmacy_account", uselist=False))
    pharmacy = db.relationship("Pharmacy", backref="accounts")


class Courier(db.Model):
    """19) couriers — kuryer (role='courier'). pharmacy_id bo'sh bo'lsa — platforma kuryeri (admin tayinlaydi)."""
    __tablename__ = "couriers"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True)
    pharmacy_id = db.Column(db.Integer, db.ForeignKey("pharmacies.id"), index=True)
    phone = db.Column(db.String(30))
    vehicle = db.Column(db.String(40))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    user = db.relationship("User", backref=db.backref("courier_profile", uselist=False))
    pharmacy = db.relationship("Pharmacy", backref="couriers")


class DeliveryAddress(db.Model):
    """20) delivery_addresses — foydalanuvchining saqlangan yetkazib berish manzillari (GPS bilan)."""
    __tablename__ = "delivery_addresses"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    label = db.Column(db.String(40))
    address = db.Column(db.String(255), nullable=False)        # to'liq manzil matni
    street = db.Column(db.String(120))
    house = db.Column(db.String(30))
    apartment = db.Column(db.String(30))
    extra = db.Column(db.String(80))                           # kirish, qavat, mo'ljal
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    is_default = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    user = db.relationship("User", backref="addresses")

    @property
    def has_coords(self):
        return valid_coords(self.lat, self.lng)


class AppointmentConfirmation(db.Model):
    """21) appointment_confirmations — qabuldan 30/20 daqiqa oldin yuborilgan "kelasizmi?" so'rovlari va javoblar.
    (appointment_id, stage, for_time) UNIKAL: bir qabul vaqti uchun bir xil so'rov ikki marta yuborilmaydi."""
    __tablename__ = "appointment_confirmations"
    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey("appointments.id"), nullable=False)
    stage = db.Column(db.String(4), nullable=False)             # t30 / t20
    for_time = db.Column(db.Time, nullable=False)               # so'rov yuborilgan paytdagi qabul vaqti
    sent_at = db.Column(db.DateTime, default=utcnow)           # navbat vaqtlari (sent_at/expires_at) — server MAHALLIY vaqti
    expires_at = db.Column(db.DateTime)                         # javob muddati (t20 uchun)
    response = db.Column(db.String(12))                         # yes / no / skip / no_response
    responded_at = db.Column(db.DateTime)
    appointment = db.relationship("Appointment", backref="confirmations")
    __table_args__ = (Index("uq_confirmation_stage", "appointment_id", "stage", "for_time", unique=True),)


class QueueProcess(db.Model):
    """22) queue_processes — bitta "bo'shagan vaqt" bo'yicha navbat taklifi jarayoni. Bir shifokor uchun bir vaqtda
    faqat bittasi 'active', qolganlari 'waiting' (ketma-ket boshqariladi)."""
    __tablename__ = "queue_processes"
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    slot_time = db.Column(db.Time, nullable=False)              # bo'shagan vaqt boshlanishi
    slot_minutes = db.Column(db.Integer, default=30)
    origin_appointment_id = db.Column(db.Integer, db.ForeignKey("appointments.id"), nullable=False)
    reason = db.Column(db.String(16))                           # cancelled / skip / no_response / shift
    swap = db.Column(db.Boolean, default=False)                 # True: origin keyingi bemorning o'rniga o'tadi
    status = db.Column(db.String(12), default="waiting")        # waiting / active / done / exhausted
    result = db.Column(db.String(60))
    created_at = db.Column(db.DateTime, default=utcnow)
    finished_at = db.Column(db.DateTime)
    doctor = db.relationship("Doctor")
    origin = db.relationship("Appointment", foreign_keys=[origin_appointment_id])
    offers = db.relationship("QueueOffer", backref="process", order_by="QueueOffer.sequence")
    __table_args__ = (
        Index("uq_queue_process_slot", "origin_appointment_id", "slot_time", "swap", unique=True),   # bir xil jarayon takrorlanmaydi
        Index("ix_queue_process_doctor_day", "doctor_id", "date", "status"),
    )


class QueueOffer(db.Model):
    """23) queue_offers — bemorga yuborilgan "ertaroq kira olasizmi?" taklifi. Bir jarayonda bir bemorga bitta taklif;
    bir shifokorda bir vaqtda faqat bitta 'pending' taklif (database darajasida kafolatlangan)."""
    __tablename__ = "queue_offers"
    id = db.Column(db.Integer, primary_key=True)
    process_id = db.Column(db.Integer, db.ForeignKey("queue_processes.id"), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id"), nullable=False)
    target_appointment_id = db.Column(db.Integer, db.ForeignKey("appointments.id"), nullable=False)
    target_time = db.Column(db.Time, nullable=False)            # taklif tayyorlanganda bemorning vaqti (o'zgargan bo'lsa taklif yaroqsiz)
    sequence = db.Column(db.Integer, default=0)
    status = db.Column(db.String(10), default="queued")         # queued / pending / accepted / declined / expired / cancelled / failed
    created_at = db.Column(db.DateTime, default=utcnow)
    sent_at = db.Column(db.DateTime)
    expires_at = db.Column(db.DateTime)
    responded_at = db.Column(db.DateTime)
    target = db.relationship("Appointment", foreign_keys=[target_appointment_id])
    __table_args__ = (
        Index("uq_queue_offer_once", "process_id", "target_appointment_id", unique=True),
        Index("uq_queue_one_pending_per_doctor", "doctor_id", unique=True,
              sqlite_where=text("status = 'pending'"), postgresql_where=text("status = 'pending'")),
        Index("ix_queue_offer_status_exp", "status", "expires_at"),
    )


class NotificationEvent(db.Model):
    """24) notification_events — bildirishnomalar jurnali (outbox). event_key UNIKAL -> bir xabar ikki marta yaratilmaydi
    (server qayta ishga tushsa ham). status tashqi kanal (webhook) yetkazilishini ko'rsatadi."""
    __tablename__ = "notification_events"
    id = db.Column(db.Integer, primary_key=True)
    event_key = db.Column(db.String(120), nullable=False, unique=True)
    kind = db.Column(db.String(30))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    ref_id = db.Column(db.Integer)
    notification_id = db.Column(db.Integer, db.ForeignKey("notifications.id"))
    status = db.Column(db.String(10), default="sent")           # pending / sent / failed
    attempts = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)
    sent_at = db.Column(db.DateTime)
    next_attempt_at = db.Column(db.DateTime)
    last_error = db.Column(db.String(255))
    payload = db.Column(db.Text)                               # tashqi kanal uchun JSON
    __table_args__ = (Index("ix_notif_event_status", "status", "next_attempt_at"),)
