"""Shifokorlar ro'yxati (qidiruv, filtr, sahifalash), batafsil sahifa, sharh va sevimlilar."""
import logging

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from ..core.security_utils import like_escape
from ..extensions import db, limiter, user_or_ip_key
from ..models import Doctor, Specialty, Clinic, Review, Appointment
from ..utils import to_int, redirect_back

bp = Blueprint("doctors", __name__)
log = logging.getLogger("medcare.doctors")
DAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]


@bp.route("/")
def index():
    a = request.args
    rating_sq = db.session.query(Review.doctor_id, func.avg(Review.rating).label("r")).group_by(Review.doctor_id).subquery()
    q = Doctor.query.filter_by(is_active=True).outerjoin(rating_sq, rating_sq.c.doctor_id == Doctor.id).outerjoin(Clinic)
    if a.get("q"):
        like = f"%{like_escape(a['q'].strip())}%"
        q = q.filter(or_(Doctor.first_name.ilike(like, escape="\\"), Doctor.last_name.ilike(like, escape="\\"),
                         Clinic.name.ilike(like, escape="\\"), Clinic.address.ilike(like, escape="\\")))
    if a.get("specialty"):
        q = q.filter(Doctor.specialty_id == to_int(a["specialty"]))
    if a.get("clinic"):
        q = q.filter(Doctor.clinic_id == to_int(a["clinic"]))
    if a.get("max_price"):
        q = q.filter(Doctor.price <= to_int(a["max_price"], 10**9))
    if a.get("min_rating"):
        q = q.filter(func.coalesce(rating_sq.c.r, 0) >= to_int(a["min_rating"]))
    order = {"price": Doctor.price.asc(), "exp": Doctor.experience_years.desc()}.get(a.get("sort"), func.coalesce(rating_sq.c.r, 0).desc())
    page = q.order_by(order, Doctor.id).paginate(page=to_int(a.get("page"), 1), per_page=current_app.config["ITEMS_PER_PAGE"], error_out=False)
    return render_template("doctors.html", pag=page, specialties=Specialty.query.all(), clinics=Clinic.query.all())


@bp.route("/<int:doctor_id>")
def detail(doctor_id):
    d = db.get_or_404(Doctor, doctor_id)
    if not d.is_active:
        abort(404)
    days = sorted({s.weekday for s in d.schedules})
    my_review = Review.query.filter_by(user_id=current_user.id, doctor_id=d.id).first() if current_user.is_authenticated else None
    can_review, review_hint = _may_review(d) if current_user.is_authenticated else (False, "")
    return render_template("doctor_detail.html", d=d, days=[DAYS[i] for i in days], my_review=my_review,
                           can_review=can_review, review_hint=review_hint,
                           reviews=sorted(d.reviews, key=lambda r: -r.id),
                           is_fav=current_user.is_authenticated and d in current_user.favorites)


def _may_review(doctor):
    """(ruxsat, xabar). Sharhni faqat oddiy foydalanuvchi (bemor) qoldira oladi; sozlamaga ko'ra - qabuli yakunlangan bo'lsa."""
    if current_user.role != "user":
        return False, "Sharhni faqat bemorlar qoldira oladi."
    if current_app.config["REVIEW_REQUIRES_COMPLETED_VISIT"]:
        visited = Appointment.query.filter_by(user_id=current_user.id, doctor_id=doctor.id, status="done").first()
        if not visited:
            return False, "Sharh qoldirish uchun shu shifokor qabulini yakunlagan bo'lishingiz kerak."
    return True, ""


@bp.post("/<int:doctor_id>/review")
@login_required
@limiter.limit("20 per hour", key_func=user_or_ip_key)
def review(doctor_id):
    d = db.get_or_404(Doctor, doctor_id)
    back = redirect(url_for("doctors.detail", doctor_id=d.id))
    allowed, why = _may_review(d)
    if not allowed:
        flash(why, "warning")
        return back
    rating = to_int(request.form.get("rating"))
    if not 1 <= rating <= 5:
        flash("Bahoni 1 dan 5 gacha tanlang.", "danger")
        return back
    text = " ".join(request.form.get("text", "").split())[:600]
    for attempt in range(2):        # bir vaqtda ikki marta yuborilsa: unique indeks takrorni to'xtatadi, ikkinchi urinishda yangilanadi
        r = Review.query.filter_by(user_id=current_user.id, doctor_id=d.id).first()
        if r is None:
            r = Review(user_id=current_user.id, doctor_id=d.id)
            db.session.add(r)
        r.rating, r.text = rating, text
        try:
            db.session.commit()
            flash("Fikringiz uchun rahmat!", "success")
            break
        except IntegrityError:
            db.session.rollback()
    else:
        flash("Sharhni saqlab bo'lmadi. Qayta urinib ko'ring.", "danger")
    return back


@bp.post("/<int:doctor_id>/favorite")
@login_required
def favorite(doctor_id):
    d = db.get_or_404(Doctor, doctor_id)
    if d in current_user.favorites:
        current_user.favorites.remove(d)
    else:
        current_user.favorites.append(d)
    db.session.commit()
    return redirect_back("doctors.detail", doctor_id=d.id)
