"""Birinchi ishga tushishda: admin yaratish va DEMO ma'lumotlar (shifokor, klinika, dori) qo'shish.
Eslatma: demo foydalanuvchi, qabul va sharhlar yaratilmaydi — statistika faqat haqiqiy ma'lumotlardan hisoblanadi."""
from datetime import time, date, timedelta
from .extensions import db
from .models import (User, Specialty, Clinic, Doctor, DoctorSchedule, Pharmacy, MedicineCategory, Medicine, Advertisement)
from .utils import gen_password

SPECIALTIES = [("Terapevt", "fa-user-doctor"), ("Kardiolog", "fa-heart-pulse"), ("Nevrolog", "fa-brain"),
               ("Pediatr", "fa-baby"), ("Dermatolog", "fa-hand-dots"), ("Stomatolog", "fa-tooth"),
               ("Oftalmolog", "fa-eye"), ("LOR", "fa-ear-listen"), ("Endokrinolog", "fa-dna"),
               ("Jarroh", "fa-syringe"), ("Ginekolog", "fa-venus")]

CLINICS = [("Shifo Med Klinikasi", "+998 71 200-10-01", "Toshkent, Yunusobod tumani, Amir Temur ko'chasi 108", 41.3643, 69.2850),
           ("Zamonaviy Tibbiyot Markazi", "+998 71 200-10-02", "Toshkent, Chilonzor tumani, Bunyodkor shoh ko'chasi 24", 41.2756, 69.2043),
           ("Sog'lom Avlod Poliklinikasi", "+998 71 200-10-03", "Toshkent, Mirzo Ulug'bek tumani, Mustaqillik ko'chasi 59", 41.3390, 69.3340)]

DOCTORS = [("Sardor", "Aliyev", "Terapevt", 12, 120000), ("Aziz", "Karimov", "Kardiolog", 15, 200000),
           ("Dilnoza", "Rahimova", "Nevrolog", 10, 180000), ("Malika", "Yusupova", "Pediatr", 8, 130000),
           ("Nigora", "Ismoilova", "Dermatolog", 9, 150000), ("Bekzod", "Umarov", "Stomatolog", 7, 140000),
           ("Zilola", "Hasanova", "Oftalmolog", 11, 160000), ("Jasur", "Tursunov", "LOR", 13, 150000),
           ("Otabek", "Nazarov", "Endokrinolog", 14, 190000), ("Rustam", "Qodirov", "Jarroh", 18, 250000),
           ("Feruza", "Abdullayeva", "Ginekolog", 16, 220000)]

MEDICINES = [("Paratsetamol 500 mg", "Og'riq va isitma", 4500, 120, False), ("Ibuprofen 200 mg", "Og'riq va isitma", 9000, 80, False),
             ("Vitamin C 500 mg", "Vitaminlar", 12000, 200, False), ("Loratadin 10 mg", "Allergiya", 15000, 60, False),
             ("Almagel suspenziya", "Oshqozon-ichak", 26000, 40, False), ("Burun uchun dengiz suvi spreyi", "Shamollash", 32000, 50, False),
             ("Amoksitsillin 500 mg", "Antibiotiklar", 28000, 30, True), ("Valsartan 80 mg", "Yurak va bosim", 55000, 25, True)]


def ensure_admin():
    """Admin yo'q bo'lsa yaratadi. Parol FAQAT shu birinchi marta terminalda ko'rsatiladi."""
    if User.query.filter_by(role="admin").first():
        return
    pw = gen_password()
    admin = User(login="admin", first_name="Bosh", last_name="Admin", phone="", role="admin")
    admin.set_password(pw)
    db.session.add(admin)
    db.session.commit()
    print("\n" + "=" * 52 + f"\n  ADMIN LOGIN:  admin\n  ADMIN PAROL:  {pw}\n  (Parolni saqlab qoying - qayta korsatilmaydi. Yoqolsa: flask --app run.py reset-admin-password)\n" + "=" * 52 + "\n")


def seed_database():
    ensure_admin()
    if Specialty.query.first():
        return
    specs = {n: Specialty(name=n, icon=i) for n, i in SPECIALTIES}
    clinics = [Clinic(name=n, phone=p, address=a, lat=la, lng=ln, work_hours="08:00 - 20:00",
                      description="Zamonaviy uskunalar va tajribali mutaxassislar.") for n, p, a, la, ln in CLINICS]
    db.session.add_all(list(specs.values()) + clinics)
    db.session.flush()
    for i, (fn, ln, sp, exp, price) in enumerate(DOCTORS):
        d = Doctor(first_name=fn, last_name=ln, specialty_id=specs[sp].id, clinic_id=clinics[i % 3].id,
                   experience_years=exp, price=price, bio=f"{sp} mutaxassisi, {exp} yillik tajribaga ega shifokor.")
        db.session.add(d)
        db.session.flush()
        for wd in range(6):          # Dushanba-Shanba 09:00-17:00
            db.session.add(DoctorSchedule(doctor_id=d.id, weekday=wd, start_time=time(9), end_time=time(17)))
    ph = [Pharmacy(name="MedCare Dorixona №1", address="Toshkent, Yunusobod, Amir Temur 108", phone="+998 71 200-20-01", work_hours="08:00 - 22:00"),
          Pharmacy(name="MedCare Dorixona №2", address="Toshkent, Chilonzor, Bunyodkor 24", phone="+998 71 200-20-02", work_hours="08:00 - 22:00")]
    cats = {}
    for _, c, *_rest in MEDICINES:
        cats.setdefault(c, MedicineCategory(name=c))
    db.session.add_all(ph + list(cats.values()))
    db.session.flush()
    for i, (n, c, price, stock, rx) in enumerate(MEDICINES):
        db.session.add(Medicine(name=n, category_id=cats[c].id, pharmacy_id=ph[i % 2].id, price=price, stock=stock,
                                requires_prescription=rx, description=f"{n} — {c.lower()} uchun. Qo'llashdan oldin yo'riqnomani o'qing va shifokor bilan maslahatlashing."))
    db.session.add_all([
        Advertisement(title="Yangi mijozlarga birinchi qabulga -10%", text="Ro'yxatdan o'ting va chegirmadan foydalaning", link="/register", start_date=date.today(), end_date=date.today() + timedelta(days=365)),
        Advertisement(title="Onlayn konsultatsiya 24/7", text="Shifokor bilan uydan chiqmasdan maslahatlashing", link="/appointments")])
    db.session.commit()
