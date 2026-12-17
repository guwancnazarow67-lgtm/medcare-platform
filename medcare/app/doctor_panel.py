"""Shifokor uchun alohida, faqat o'z profiliga tegishli boshqaruv paneli.

Xavfsizlik: butun blueprint uchun bitta `before_request` qo'riqchi bor — kirmagan foydalanuvchi login sahifasiga,
shifokor bo'lmagan (oddiy foydalanuvchi yoki admin) foydalanuvchi 403 ga yo'naltiriladi. Shuning uchun keyin qo'shiladigan
yangi route ham avtomatik himoyalanadi. Har bir so'rovda ma'lumot FAQAT `current_user.doctor_profile` bo'yicha olinadi."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user
from datetime import timedelta

from .core.security_utils import PHONE_RE
from .core.status_rules import ACTIVE_APPOINTMENT
from .extensions import db, login_manager
from .models import User, Appointment, DoctorSchedule, Review, APPT_STATUS
from .services import schedule_service as sched
from .utils import now_local, to_int

bp = Blueprint("doctor_panel", __name__, url_prefix="/doctor-panel")
DAYS = sched.DAYS
PER_PAGE = 25
FILTERS = {"all": "Barcha qabullar", "today": "Bugungi", "upcoming": "Kelgusi (faol)", "pending": "Kutilmoqda",
           "confirmed": "Tasdiqlangan", "done": "Yakunlangan", "cancelled": "Bekor qilingan"}


@bp.before_request
def guard():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != "doctor":
        abort(403)


def _doctor():
    doctor = current_user.doctor_profile
    if not doctor:
        abort(403, description="Hisobingizga shifokor profili biriktirilmagan. Administratorga murojaat qiling.")
    return doctor


@bp.route("/")
def dashboard():
    d = _doctor()
    today = now_local().date()
    q = Appointment.query.filter_by(doctor_id=d.id)
    upcoming = q.filter(Appointment.date >= today, Appointment.status.in_(ACTIVE_APPOINTMENT)) \
        .order_by(Appointment.date, Appointment.time).limit(8).all()
    stats = {
        "today": q.filter(Appointment.date == today, Appointment.status != "cancelled").count(),   # bekor qilinganlar hisobga olinmaydi
        "pending": q.filter_by(status="pending").count(),
        "confirmed": q.filter_by(status="confirmed").count(),
        "done": q.filter_by(status="done").count(),
        "total": q.count(),
    }
    week = q.filter(Appointment.date >= today, Appointment.date <= today + timedelta(days=7),
                    Appointment.status.in_(ACTIVE_APPOINTMENT)).count()
    return render_template("doctor_panel/dashboard.html", d=d, stats=stats, upcoming=upcoming, week=week,
                           reviews=Review.query.filter_by(doctor_id=d.id).order_by(Review.id.desc()).limit(5).all())


@bp.route("/appointments")
def appointments():
    d = _doctor()
    status = request.args.get("status", "all")
    if status not in FILTERS:
        status = "all"
    today = now_local().date()
    q = Appointment.query.filter_by(doctor_id=d.id)
    if status == "today":
        q = q.filter(Appointment.date == today, Appointment.status != "cancelled")
    elif status == "upcoming":
        q = q.filter(Appointment.date >= today, Appointment.status.in_(ACTIVE_APPOINTMENT))
    elif status in APPT_STATUS:
        q = q.filter_by(status=status)
    pag = q.order_by(Appointment.date.desc(), Appointment.time.desc()).paginate(
        page=to_int(request.args.get("page"), 1), per_page=PER_PAGE, error_out=False)
    return render_template("doctor_panel/appointments.html", d=d, pag=pag, items=pag.items, selected=status, filters=FILTERS)


@bp.route("/schedule", methods=["GET", "POST"])
def schedule():
    d = _doctor()
    if request.method == "POST":
        weekdays = [to_int(w, -1) for w in request.form.getlist("weekday")]
        try:
            from datetime import datetime
            start = datetime.strptime(request.form.get("start", ""), "%H:%M").time()
            end = datetime.strptime(request.form.get("end", ""), "%H:%M").time()
        except (TypeError, ValueError):
            flash("Hafta kuni va vaqtlarni to'g'ri kiriting.", "danger")
            return redirect(url_for("doctor_panel.schedule"))
        ok, msg = sched.add_windows(d, weekdays, start, end)
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("doctor_panel.schedule"))
    schedules = sorted(d.schedules, key=lambda s: (s.weekday, s.start_time))
    return render_template("doctor_panel/schedule.html", d=d, schedules=schedules, days=DAYS,
                           slot_options=sched.ALLOWED_SLOT_MINUTES, step=d.slot_step)


@bp.post("/schedule/slot")
def schedule_slot():
    d = _doctor()
    ok, msg = sched.set_slot_minutes(d, to_int(request.form.get("slot_minutes")))
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("doctor_panel.schedule"))


@bp.post("/schedule/<int:schedule_id>/delete")
def schedule_delete(schedule_id):
    d = _doctor()
    row = db.get_or_404(DoctorSchedule, schedule_id)
    if row.doctor_id != d.id:          # boshqa shifokorning jadvaliga tegib bo'lmaydi
        abort(403)
    ok, msg = sched.delete_window(d, row)
    flash(msg, "info" if ok else "danger")
    return redirect(url_for("doctor_panel.schedule"))


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    d = _doctor()
    if request.method == "POST":
        first = " ".join(request.form.get("first_name", "").split())[:60]
        last = " ".join(request.form.get("last_name", "").split())[:60]
        phone = " ".join(request.form.get("phone", "").split())[:30]
        bio = request.form.get("bio", "").strip()[:1500]
        if not first or not last:
            flash("Ism va familiya bo'sh bo'lmasligi kerak.", "danger")
        elif phone and not PHONE_RE.match(phone):
            flash("Telefon raqamini to'g'ri kiriting. Masalan: +998 90 123 45 67", "danger")
        elif phone and User.query.filter(User.phone == phone, User.id != current_user.id).first():
            flash("Bu telefon raqami boshqa foydalanuvchida mavjud.", "danger")
        else:
            current_user.first_name, current_user.last_name = first, last
            current_user.phone = phone
            d.first_name, d.last_name, d.bio = first, last, bio
            db.session.commit()
            flash("Profilingiz yangilandi.", "success")
            return redirect(url_for("doctor_panel.profile"))
    return render_template("doctor_panel/profile.html", d=d)


@bp.route("/reviews")
def reviews():
    d = _doctor()
    items = Review.query.filter_by(doctor_id=d.id).order_by(Review.id.desc()).all()
    return render_template("doctor_panel/reviews.html", d=d, items=items)
