"""Admin paneli: dashboard, shifokorlar, foydalanuvchilar, qabullar, klinikalar, mutaxassisliklar, reklamalar,
dorixona, sharhlar, audit jurnali, CSV eksport.

Xavfsizlik: butun blueprint `guard` bilan himoyalangan; login — rate limit bilan; muhim amallar audit jurnaliga yoziladi."""
import csv
import io
import logging
import re
from datetime import date, timedelta, datetime

from flask import Blueprint, render_template, request, redirect, url_for, flash, Response
from flask_login import login_user, current_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from ..core.security_utils import PHONE_RE, csv_safe, is_safe_link
from ..core.status_rules import ACTIVE_APPOINTMENT
from ..extensions import db, limiter, login_attempt_key, failed_attempt
from ..forms import LoginForm
from ..models import (User, Doctor, Specialty, Clinic, Appointment, Advertisement, Pharmacy, MedicineCategory, Medicine,
                      Order, OrderItem, Review, Notification, AIConversation, AuditLog, ORDER_STATUS, APPT_STATUS)
from ..services import appointment_service as appt_svc
from ..services import pharmacy_service as pharm_svc
from ..services import schedule_service as sched
from ..services.audit_service import audit
from ..services.pharmacy_account_service import AccountError, create_courier

from ..utils import save_image, make_login, gen_password, to_int, now_local, redirect_back

bp = Blueprint("admin", __name__)
log = logging.getLogger("medcare.admin")
ICON_RE = re.compile(r"^fa-[a-z0-9-]{2,40}$")
MAX_MONEY = 10**9


@bp.before_request
def guard():
    """Admin sahifalariga faqat admin roli kira oladi (login sahifasidan tashqari)."""
    if request.endpoint == "admin.login":
        return None
    if not (current_user.is_authenticated and current_user.role == "admin"):
        return redirect(url_for("admin.login"))


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per 15 minutes", methods=["POST"], key_func=login_attempt_key, deduct_when=failed_attempt)
@limiter.limit("20 per hour", methods=["POST"], deduct_when=failed_attempt)
def login():
    if current_user.is_authenticated and current_user.role == "admin":
        return redirect(url_for("admin.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        u = User.query.filter_by(login=form.login.data.strip().lower(), role="admin").first()
        if u and u.check_password(form.password.data) and not u.is_blocked:
            login_user(u)
            from flask import session
            session.permanent = True
            audit("admin_login", f"user:{u.id}", "muvaffaqiyatli kirish", actor=u)
            db.session.commit()
            return redirect(url_for("admin.dashboard"))
        # Muvaffaqiyatsiz urinish jurnalga yoziladi (kiritilgan login/parol saqlanmaydi)
        audit("admin_login_failed", "", "muvaffaqiyatsiz kirish urinishi")
        db.session.commit()
        log.warning("Admin paneliga muvaffaqiyatsiz kirish urinishi (IP: %s)", request.remote_addr)
        flash("Admin login yoki parol noto'g'ri.", "danger")
    return render_template("admin/login.html", form=form)


@bp.route("/")
def dashboard():
    today = date.today()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    per_day = dict(db.session.query(Appointment.date, func.count()).filter(Appointment.date >= days[0]).group_by(Appointment.date).all())
    by_spec = db.session.query(Specialty.name, func.count(Appointment.id)).select_from(Appointment).join(Doctor).join(Specialty).group_by(Specialty.name).all()
    by_status = dict(db.session.query(Appointment.status, func.count()).group_by(Appointment.status).all())
    data = {"days": [d.strftime("%d.%m") for d in days], "counts": [per_day.get(d, 0) for d in days],
            "spec_labels": [s for s, _ in by_spec], "spec_counts": [c for _, c in by_spec],
            "status_labels": [APPT_STATUS.get(k, (k,))[0] for k in by_status], "status_counts": list(by_status.values())}
    stats = [("Shifokorlar", Doctor.query.count(), "fa-user-doctor", "primary"), ("Foydalanuvchilar", User.query.filter_by(role="user").count(), "fa-users", "success"),
             ("Jami qabullar", Appointment.query.count(), "fa-calendar-check", "info"), ("Bugungi qabullar", Appointment.query.filter(Appointment.date == today, Appointment.status != "cancelled").count(), "fa-calendar-day", "warning"),
             ("Kutilayotgan", Appointment.query.filter_by(status="pending").count(), "fa-hourglass-half", "danger"), ("Buyurtmalar", Order.query.count(), "fa-cart-shopping", "secondary")]
    return render_template("admin/dashboard.html", stats=stats, data=data,
                           recent=Appointment.query.order_by(Appointment.id.desc()).limit(8).all())


# ---------------- SHIFOKORLAR ----------------
@bp.route("/doctors")
def doctors():
    edit = db.get_or_404(Doctor, to_int(request.args.get("edit"))) if request.args.get("edit") else None
    wd = {s.weekday for s in edit.schedules} if edit else {0, 1, 2, 3, 4, 5}
    first = sorted(edit.schedules, key=lambda s: (s.weekday, s.start_time))[0] if edit and edit.schedules else None
    return render_template("admin/doctors.html", doctors=Doctor.query.order_by(Doctor.id.desc()).all(), edit=edit, weekdays=wd,
                           start=f"{first.start_time:%H:%M}" if first else "09:00", end=f"{first.end_time:%H:%M}" if first else "17:00",
                           specialties=Specialty.query.all(), clinics=Clinic.query.all())


def _parse_hhmm(value):
    try:
        return datetime.strptime(value or "", "%H:%M").time()
    except ValueError:
        return None


@bp.post("/doctors/save")
def doctor_save():
    f = request.form
    edit_id = to_int(f.get("id"), None) if f.get("id") else None
    d = db.get_or_404(Doctor, edit_id) if edit_id else Doctor()
    back = redirect(url_for("admin.doctors", edit=edit_id) if edit_id else url_for("admin.doctors"))
    first, last = " ".join(f.get("first_name", "").split())[:60], " ".join(f.get("last_name", "").split())[:60]
    if not first or not last:
        flash("Ism va familiya majburiy.", "danger")
        return back
    specialty_id, clinic_id = to_int(f.get("specialty_id"), None), to_int(f.get("clinic_id"), None)
    if (specialty_id and not db.session.get(Specialty, specialty_id)) or (clinic_id and not db.session.get(Clinic, clinic_id)):
        flash("Mutaxassislik yoki klinika noto'g'ri tanlangan.", "danger")
        return back
    start, end = _parse_hhmm(f.get("start")), _parse_hhmm(f.get("end"))
    if not start or not end or start >= end:
        flash("Ish vaqtini to'g'ri kiriting: boshlanish tugashdan oldin bo'lishi kerak.", "danger")
        return back
    weekdays = {to_int(w, -1) for w in f.getlist("days")}
    if not weekdays <= set(range(7)):
        flash("Hafta kunlari noto'g'ri.", "danger")
        return back

    d.first_name, d.last_name = first, last
    d.specialty_id, d.clinic_id = specialty_id, clinic_id
    d.experience_years = min(max(to_int(f.get("experience")), 0), 80)
    d.price = min(max(to_int(f.get("price")), 0), MAX_MONEY)
    d.bio, d.is_active = f.get("bio", "").strip()[:1500], bool(f.get("is_active"))
    new = d.id is None
    if new:
        db.session.add(d)
    db.session.flush()
    ok, msg = sched.apply_admin_schedule(d, weekdays, start, end,
                                         _parse_hhmm(f.get("orig_start")), _parse_hhmm(f.get("orig_end")))
    if not ok:
        db.session.rollback()                     # hech narsa saqlanmaydi
        flash(msg, "danger")
        return back
    photo = save_image(request.files.get("photo"), "doctor")
    if photo:
        d.photo = photo
    audit("doctor_save", f"doctor:{d.id}", f"{'yangi' if new else 'tahrir'}: {first} {last}")
    db.session.commit()
    flash("Shifokor saqlandi.", "success")
    if new:
        _create_doctor_account(d)
    return redirect(url_for("admin.doctors"))


def _create_doctor_account(d):
    """Shifokor uchun kabinet (login/parol) yaratadi va admin'ga BIR MARTA ko'rsatadi (parol bazada faqat hash holida)."""
    if d.user_id:
        return
    pw, login = gen_password(), make_login("doc")
    u = User(login=login, first_name=d.first_name, last_name=d.last_name, phone="", role="doctor")
    u.set_password(pw)
    db.session.add(u)
    db.session.flush()
    d.user_id = u.id
    audit("doctor_account", f"doctor:{d.id}", f"kabinet yaratildi: {login}")
    db.session.commit()
    flash(f"Shifokor kabineti yaratildi — login: {login}, parol: {pw} (saqlab qo'ying!)", "warning")


@bp.post("/doctors/<int:doctor_id>/account")
def doctor_account(doctor_id):
    _create_doctor_account(db.get_or_404(Doctor, doctor_id))
    return redirect(url_for("admin.doctors"))


@bp.post("/doctors/<int:doctor_id>/toggle")
def doctor_toggle(doctor_id):
    d = db.get_or_404(Doctor, doctor_id)
    d.is_active = not d.is_active
    if not d.is_active:
        n = Appointment.query.filter(Appointment.doctor_id == d.id, Appointment.status.in_(ACTIVE_APPOINTMENT),
                                     Appointment.date >= now_local().date()).count()
        if n:
            flash(f"Diqqat: shifokorda {n} ta faol qabul bor. Ular bekor qilinmadi — bemorlar bilan kelishing.", "warning")
    audit("doctor_toggle", f"doctor:{d.id}", "faol" if d.is_active else "nofaol")
    db.session.commit()
    return redirect(url_for("admin.doctors"))


@bp.post("/doctors/<int:doctor_id>/delete")
def doctor_delete(doctor_id):
    d = db.get_or_404(Doctor, doctor_id)
    if Appointment.query.filter_by(doctor_id=d.id).count():
        flash("Qabullari bor shifokorni o'chirib bo'lmaydi (bemorlar tarixi saqlanishi kerak). Uni «Nofaol» qiling.", "danger")
        return redirect(url_for("admin.doctors"))
    try:
        user = d.user
        name = d.full_name
        if user:
            Notification.query.filter_by(user_id=user.id).delete(synchronize_session=False)
            for c in AIConversation.query.filter_by(user_id=user.id).all():
                db.session.delete(c)
        db.session.delete(d)
        if user:
            db.session.delete(user)
        audit("doctor_delete", f"doctor:{doctor_id}", name)
        db.session.commit()
        flash("Shifokor o'chirildi.", "info")
    except IntegrityError:
        db.session.rollback()
        log.exception("Shifokorni o'chirib bo'lmadi (doctor_id=%s)", doctor_id)
        flash("Shifokor hisobiga bog'liq ma'lumotlar bor, o'chirib bo'lmadi. Uni «Nofaol» qiling.", "danger")
    return redirect(url_for("admin.doctors"))


# ---------------- FOYDALANUVCHILAR ----------------
@bp.route("/users")
def users():
    q = User.query.filter(User.role != "admin")
    if request.args.get("q"):
        from ..core.security_utils import like_escape
        like = f"%{like_escape(request.args['q'].strip()[:100])}%"
        esc = {"escape": "\\"}
        q = q.filter(User.first_name.ilike(like, **esc) | User.last_name.ilike(like, **esc) | User.login.ilike(like, **esc) | User.phone.ilike(like, **esc))
    page = q.order_by(User.id.desc()).paginate(page=to_int(request.args.get("page"), 1), per_page=15, error_out=False)
    return render_template("admin/users.html", pag=page)


@bp.route("/users/<int:user_id>")
def user_detail(user_id):
    u = db.get_or_404(User, user_id)
    return render_template("admin/user_detail.html", u=u, appts=Appointment.query.filter_by(user_id=u.id).order_by(Appointment.date.desc()).all())


@bp.post("/users/<int:user_id>/toggle")
def user_toggle(user_id):
    u = db.get_or_404(User, user_id)
    if u.role != "admin":
        u.is_blocked = not u.is_blocked
        audit("user_block" if u.is_blocked else "user_unblock", f"user:{u.id}", u.login)
        db.session.commit()
        flash("Foydalanuvchi bloklandi." if u.is_blocked else "Foydalanuvchi faollashtirildi.", "info")
    return redirect_back("admin.users")


# ---------------- QABULLAR ----------------
@bp.route("/appointments")
def appointments():
    q, flt = Appointment.query, request.args.get("f", "")
    if flt == "today":
        q = q.filter(Appointment.date == date.today())
    elif flt in APPT_STATUS:
        q = q.filter_by(status=flt)
    return render_template("admin/appointments.html", items=q.order_by(Appointment.date.desc(), Appointment.time.desc()).limit(200).all(), flt=flt)


def _csv_cell(value):
    """Telefon raqamlari o'zgartirilmaydi; boshqa matnlar CSV-injection'dan himoyalanadi."""
    if isinstance(value, str) and PHONE_RE.match(value):
        return value
    return csv_safe(value)


@bp.route("/export/appointments.csv")
def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "Sana", "Vaqt", "Bemor", "Telefon", "Shifokor", "Tur", "Holat"])
    for a in Appointment.query.order_by(Appointment.id):
        w.writerow([_csv_cell(v) for v in (a.id, a.date, f"{a.time:%H:%M}", a.patient_name, a.phone, a.doctor.full_name, a.kind_label, a.status_label)])
    audit("export_csv", "appointments", "qabullar CSV eksporti")
    db.session.commit()
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=qabullar.csv"})


# ---------------- KLINIKALAR ----------------
@bp.route("/clinics")
def clinics():
    edit = db.get_or_404(Clinic, to_int(request.args.get("edit"))) if request.args.get("edit") else None
    return render_template("admin/clinics.html", clinics=Clinic.query.all(), edit=edit)


@bp.post("/clinics/save")
def clinic_save():
    f = request.form
    c = db.get_or_404(Clinic, to_int(f.get("id"))) if f.get("id") else Clinic()
    if not f.get("name", "").strip():
        flash("Klinika nomi majburiy.", "danger")
        return redirect(url_for("admin.clinics"))
    c.name, c.phone, c.address = f["name"].strip()[:120], f.get("phone", "").strip()[:30], f.get("address", "").strip()[:255]
    c.work_hours, c.description = f.get("work_hours", "").strip()[:80] or "08:00 - 20:00", f.get("description", "").strip()[:2000]
    try:
        lat, lng = float(f.get("lat")), float(f.get("lng"))
        c.lat, c.lng = (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else (None, None)
    except (TypeError, ValueError):
        c.lat = c.lng = None
    img = save_image(request.files.get("image"), "clinic")
    if img:
        c.image = img
    db.session.add(c)
    audit("clinic_save", f"clinic:{c.id or 'yangi'}", c.name)
    db.session.commit()
    flash("Klinika saqlandi.", "success")
    return redirect(url_for("admin.clinics"))


@bp.post("/clinics/<int:cid>/delete")
def clinic_delete(cid):
    c = db.get_or_404(Clinic, cid)
    Doctor.query.filter_by(clinic_id=c.id).update({"clinic_id": None})
    audit("clinic_delete", f"clinic:{c.id}", c.name)
    db.session.delete(c)
    db.session.commit()
    flash("Klinika o'chirildi.", "info")
    return redirect(url_for("admin.clinics"))


# ---------------- MUTAXASSISLIKLAR ----------------
@bp.route("/specialties")
def specialties():
    counts = dict(db.session.query(Doctor.specialty_id, func.count(Doctor.id)).group_by(Doctor.specialty_id).all())
    return render_template("admin/specialties.html", items=Specialty.query.order_by(Specialty.name).all(), counts=counts)


@bp.post("/specialties/save")
def specialty_save():
    name = " ".join(request.form.get("name", "").split())[:60]
    icon = request.form.get("icon", "").strip() or "fa-stethoscope"
    if not name:
        flash("Mutaxassislik nomi majburiy.", "danger")
    elif not ICON_RE.match(icon):
        flash("Ikonka nomi 'fa-...' ko'rinishida bo'lishi kerak (masalan, fa-heart-pulse).", "danger")
    elif Specialty.query.filter(func.lower(Specialty.name) == name.lower()).first():
        flash("Bunday mutaxassislik allaqachon mavjud.", "warning")
    else:
        db.session.add(Specialty(name=name, icon=icon))
        audit("specialty_add", name)
        db.session.commit()
        flash("Mutaxassislik qo'shildi.", "success")
    return redirect(url_for("admin.specialties"))


@bp.post("/specialties/<int:sid>/delete")
def specialty_delete(sid):
    s = db.get_or_404(Specialty, sid)
    if Doctor.query.filter_by(specialty_id=s.id).count():
        flash("Bu mutaxassislikda shifokorlar bor — avval ularni boshqa mutaxassislikka o'tkazing.", "danger")
    else:
        audit("specialty_delete", s.name)
        db.session.delete(s)
        db.session.commit()
        flash("Mutaxassislik o'chirildi.", "info")
    return redirect(url_for("admin.specialties"))


# ---------------- REKLAMALAR ----------------
@bp.route("/ads")
def ads():
    return render_template("admin/ads.html", ads=Advertisement.query.order_by(Advertisement.id.desc()).all())


@bp.post("/ads/save")
def ad_save():
    f = request.form
    link = f.get("link", "").strip()[:300]
    start, end = appt_svc.parse_date(f.get("start_date")), appt_svc.parse_date(f.get("end_date"))
    if not f.get("title", "").strip():
        flash("Sarlavha majburiy.", "danger")
    elif link and not is_safe_link(link):
        flash("Havola faqat sayt ichidagi yo'l (/doctors) yoki http(s):// manzil bo'lishi mumkin.", "danger")
    elif start and end and end < start:
        flash("Tugash sanasi boshlanishdan oldin bo'lmasligi kerak.", "danger")
    else:
        db.session.add(Advertisement(title=f["title"].strip()[:150], text=f.get("text", "").strip()[:300], link=link,
                                     image=save_image(request.files.get("image"), "ad"), is_active=True,
                                     start_date=start, end_date=end))
        audit("ad_add", f["title"].strip()[:60])
        db.session.commit()
        flash("Reklama qo'shildi.", "success")
    return redirect(url_for("admin.ads"))


@bp.post("/ads/<int:aid>/toggle")
def ad_toggle(aid):
    a = db.get_or_404(Advertisement, aid)
    a.is_active = not a.is_active
    db.session.commit()
    return redirect(url_for("admin.ads"))


@bp.post("/ads/<int:aid>/delete")
def ad_delete(aid):
    a = db.get_or_404(Advertisement, aid)
    audit("ad_delete", a.title[:60])
    db.session.delete(a)
    db.session.commit()
    return redirect(url_for("admin.ads"))


# ---------------- DORIXONA ----------------
@bp.route("/pharmacy")
def pharmacy():
    return render_template("admin/pharmacy.html", medicines=Medicine.query.order_by(Medicine.id.desc()).limit(150).all(),
                           pharmacies=Pharmacy.query.all(), categories=MedicineCategory.query.all(),
                           orders=Order.query.order_by(Order.id.desc()).limit(50).all(), statuses=ORDER_STATUS,
                           edit=db.get_or_404(Medicine, to_int(request.args.get("edit"))) if request.args.get("edit") else None)


@bp.post("/pharmacy/medicine")
def medicine_save():
    f = request.form
    m = db.get_or_404(Medicine, to_int(f.get("id"))) if f.get("id") else Medicine()
    if not f.get("name", "").strip():
        flash("Dori nomi majburiy.", "danger")
        return redirect(url_for("admin.pharmacy"))
    cat_id, ph_id = to_int(f.get("category_id"), None), to_int(f.get("pharmacy_id"), None)
    if (cat_id and not db.session.get(MedicineCategory, cat_id)) or (ph_id and not db.session.get(Pharmacy, ph_id)):
        flash("Kategoriya yoki dorixona noto'g'ri tanlangan.", "danger")
        return redirect(url_for("admin.pharmacy"))
    m.name, m.description = f["name"].strip()[:120], f.get("description", "").strip()[:2000]
    m.category_id, m.pharmacy_id = cat_id, ph_id
    m.price, m.stock = min(max(to_int(f.get("price")), 0), MAX_MONEY), min(max(to_int(f.get("stock")), 0), 10**6)
    m.requires_prescription = bool(f.get("rx"))
    img = save_image(request.files.get("image"), "med")
    if img:
        m.image = img
    db.session.add(m)
    audit("medicine_save", f"medicine:{m.id or 'yangi'}", m.name)
    db.session.commit()
    flash("Dori saqlandi.", "success")
    return redirect(url_for("admin.pharmacy"))


@bp.post("/pharmacy/medicine/<int:mid>/delete")
def medicine_delete(mid):
    m = db.get_or_404(Medicine, mid)
    if OrderItem.query.filter_by(medicine_id=m.id).count():
        flash("Bu dori buyurtmalarda ishlatilgan, o'chirib bo'lmaydi (buyurtmalar tarixi saqlanadi). Zaxirani 0 qiling.", "danger")
        return redirect(url_for("admin.pharmacy"))
    audit("medicine_delete", f"medicine:{m.id}", m.name)
    db.session.delete(m)
    db.session.commit()
    return redirect(url_for("admin.pharmacy"))


@bp.post("/pharmacy/pharmacy")
def pharmacy_save():
    f = request.form
    if f.get("name", "").strip():
        db.session.add(Pharmacy(name=f["name"].strip()[:120], address=f.get("address", "").strip()[:255], phone=f.get("phone", "").strip()[:30],
                                work_hours=f.get("work_hours", "").strip()[:80] or "08:00 - 22:00"))
        db.session.commit()
        flash("Dorixona qo'shildi.", "success")
    return redirect(url_for("admin.pharmacy"))


@bp.post("/pharmacy/category")
def category_save():
    name = " ".join(request.form.get("name", "").split())[:80]
    if name and not MedicineCategory.query.filter_by(name=name).first():
        db.session.add(MedicineCategory(name=name))
        db.session.commit()
    return redirect(url_for("admin.pharmacy"))
@bp.post("/pharmacy/courier")
def courier_save():
    f = request.form
    first = " ".join((f.get("first_name") or "").split())[:60]
    last = " ".join((f.get("last_name") or "").split())[:60]
    phone = (f.get("phone") or "").strip()[:30]
    vehicle = (f.get("vehicle") or "").strip()[:40]
    ph_id = to_int(f.get("pharmacy_id"), None) if f.get("pharmacy_id") else None

    if not first or not last:
        flash("Kuryerning ismi va familiyasi majburiy.", "danger")
        return redirect(url_for("admin.pharmacy"))

    try:
        courier, pw = create_courier(
            first=first,
            last=last,
            phone=phone,
            pharmacy_id=ph_id,
            vehicle=vehicle,
        )
        db.session.commit()
        flash(
            f"Kuryer qo'shildi! Login: {courier.user.login} | Parol: {pw} (saqlab qo'ying!)",
            "success",
        )
    except AccountError as e:
        db.session.rollback()
        flash(str(e), "danger")

    return redirect(url_for("admin.pharmacy"))


@bp.post("/pharmacy/order/<int:oid>")
def order_status(oid):
    db.get_or_404(Order, oid)
    ok, msg = pharm_svc.set_order_status(oid, request.form.get("status", ""), current_user)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("admin.pharmacy"))


# ---------------- SHARHLAR ----------------
@bp.route("/reviews")
def reviews():
    page = Review.query.order_by(Review.id.desc()).paginate(page=to_int(request.args.get("page"), 1), per_page=20, error_out=False)
    return render_template("admin/reviews.html", pag=page)


@bp.post("/reviews/<int:rid>/delete")
def review_delete(rid):
    r = db.get_or_404(Review, rid)
    audit("review_delete", f"review:{r.id}", f"doctor:{r.doctor_id} user:{r.user_id}")
    db.session.delete(r)
    db.session.commit()
    flash("Sharh o'chirildi.", "info")
    return redirect_back("admin.reviews")


# ---------------- AUDIT JURNALI ----------------
@bp.route("/audit")
def audit_log():
    return render_template("admin/audit.html", items=AuditLog.query.order_by(AuditLog.id.desc()).limit(200).all())
