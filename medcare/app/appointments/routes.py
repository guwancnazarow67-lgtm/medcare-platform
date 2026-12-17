"""Qabulga yozilish: forma, bo'sh vaqtlar API, bekor qilish, ko'chirish, holat o'zgartirish."""
from flask import Blueprint, render_template, request, flash, jsonify, abort, redirect, url_for
from flask_login import login_required, current_user

from ..core.security_utils import PHONE_RE
from ..core.status_rules import actor_may_set
from ..extensions import db, limiter, user_or_ip_key
from ..models import Doctor, Appointment
from ..utils import to_int, redirect_back
from ..services import appointment_service as svc

bp = Blueprint("appointments", __name__)


@bp.route("/")
@login_required
def index():
    """Oddiy foydalanuvchi: yozilish formasi + o'z qabullari. Shifokor: o'z paneli. Admin: qabullar sahifasi."""
    if current_user.role == "admin":
        flash("Admin hisobi bilan qabulga yozilib bo'lmaydi — yozilish faqat bemor (oddiy foydalanuvchi) hisobi bilan. "
              "Bu yerda barcha qabullar ko'rsatilgan.", "info")
        return redirect(url_for("admin.appointments"))
    if current_user.role == "doctor":
        flash("Shifokor hisobi bilan qabulga yozilib bo'lmaydi. Bu yerda sizning qabullaringiz ko'rsatilgan.", "info")
        return redirect(url_for("doctor_panel.dashboard"))
    items = Appointment.query.filter_by(user_id=current_user.id).order_by(Appointment.date.desc(), Appointment.time.desc()).all()
    return render_template("appointments.html", items=items, doctor_mode=False,
                           doctors=Doctor.query.filter_by(is_active=True).all(),
                           selected=to_int(request.args.get("doctor")))


@bp.route("/slots")
@limiter.limit("120 per minute")
def slots():
    """JS uchun: tanlangan shifokor va sanadagi bo'sh vaqtlar."""
    d = db.session.get(Doctor, to_int(request.args.get("doctor_id")))
    if not d:
        return jsonify([])
    exclude = to_int(request.args.get("exclude"), None)
    return jsonify([t.strftime("%H:%M") for t in svc.get_free_slots(d, svc.parse_date(request.args.get("date")), exclude)])


@bp.post("/book")
@login_required
@limiter.limit("20 per hour", key_func=user_or_ip_key)
def book():
    f = request.form
    doctor_id = to_int(f.get("doctor_id"))
    day, t = svc.parse_date(f.get("date")), svc.parse_time(f.get("time"))
    name, phone = " ".join(f.get("name", "").split())[:100], " ".join(f.get("phone", "").split())[:30]
    if current_user.role != "user" or not doctor_id or not day or not t or not name or not PHONE_RE.match(phone):
        flash("Barcha maydonlarni to'g'ri to'ldiring (telefon: +998 90 123 45 67).", "danger")
        return redirect(url_for("appointments.index"))
    ok, res = svc.book(current_user, doctor_id, day, t, f.get("kind"), name, phone, f.get("note"))
    flash("Qabulga yozildingiz! Shifokor tasdiqlashini kuting." if ok else res, "success" if ok else "danger")
    return redirect(url_for("appointments.index"))


def _load(appt_id):
    """Qabulni oladi; foydalanuvchi unga aloqador bo'lmasa (begona bemor, boshqa shifokor) 403."""
    a = db.get_or_404(Appointment, appt_id)
    role = svc.actor_role(current_user, a)
    if role is None:
        abort(403)
    return a, role


@bp.post("/<int:appt_id>/cancel")
@login_required
def cancel(appt_id):
    a, _ = _load(appt_id)
    ok, res = svc.change_status(a.id, "cancelled", current_user)
    flash("Qabul bekor qilindi." if ok else res, "info" if ok else "danger")
    return redirect_back("appointments.index")


@bp.post("/<int:appt_id>/reschedule")
@login_required
@limiter.limit("30 per hour", key_func=user_or_ip_key)
def reschedule(appt_id):
    a, _ = _load(appt_id)
    day, t = svc.parse_date(request.form.get("date")), svc.parse_time(request.form.get("time"))
    if not day or not t:
        flash("Vaqtni to'g'ri tanlang.", "danger")
    else:
        ok, res = svc.reschedule(a.id, current_user, day, t)
        flash("Qabul vaqti o'zgartirildi." if ok else res, "success" if ok else "danger")
    return redirect_back("appointments.index")


@bp.post("/<int:appt_id>/status")
@login_required
def status(appt_id):
    a, role = _load(appt_id)
    new = request.form.get("status")
    if new not in ("confirmed", "done", "cancelled") or not actor_may_set(role, new):
        abort(403)                  # masalan, bemor o'z qabulini o'zi "tasdiqlay" olmaydi
    ok, res = svc.change_status(a.id, new, current_user)
    flash("Holat yangilandi." if ok else res, "success" if ok else "danger")
    return redirect_back("appointments.index")
