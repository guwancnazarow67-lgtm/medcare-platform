"""Asosiy sahifalar: bosh sahifa, klinikalar, qidiruv, statistika API, bildirishnomalar."""
from datetime import date
from flask import Blueprint, render_template, jsonify, request, redirect, url_for, flash, Response
from flask_login import login_required, current_user
from sqlalchemy import or_
from ..core.security_utils import like_escape
from ..extensions import db, limiter
from ..models import (User, Doctor, Clinic, Appointment, Specialty, Review, Advertisement, Medicine, Notification)
from ..services.notification_service import notify_admins

bp = Blueprint("main", __name__)

NEWS = [("Klinikamizda yangi diagnostika uskunalari", "Zamonaviy UZI va EKG qurilmalari o'rnatildi."),
        ("Onlayn qabul tizimi ishga tushdi", "Endi shifokorga uydan chiqmasdan yozilish mumkin."),
        ("Bolalar uchun bepul profilaktik ko'rik", "Har oyning birinchi shanbasida pediatr qabuli.")]
TIPS = [("fa-droplet", "Kuniga 1,5–2 litr suv iching"), ("fa-person-walking", "Har kuni kamida 30 daqiqa yuring"),
        ("fa-bed", "Kuniga 7–8 soat uxlang"), ("fa-apple-whole", "Sabzavot va mevalarni ko'proq iste'mol qiling")]


def get_stats():
    """Statistika bevosita database'dan hisoblanadi (soxta raqamlar yo'q)."""
    return {"doctors": Doctor.query.filter_by(is_active=True).count(), "clinics": Clinic.query.count(),
            "users": User.query.filter_by(role="user").count(), "appointments": Appointment.query.count(),
            "today": Appointment.query.filter_by(date=date.today()).count()}


@bp.route("/")
def index():
    docs = sorted(Doctor.query.filter_by(is_active=True).all(), key=lambda d: (-d.rating, -d.experience_years))[:4]
    specs = Specialty.query.all()
    return render_template(
        "index.html", stats=get_stats(), top_doctors=docs, specialties=specs, clinics=Clinic.query.limit(6).all(),
        reviews=Review.query.order_by(Review.id.desc()).limit(3).all(), news=NEWS, tips=TIPS,
        ads=[a for a in Advertisement.query.all() if a.is_live])


@bp.route("/api/stats")
@limiter.limit("60 per minute")
def api_stats():
    return jsonify(get_stats())


@bp.route("/clinics")
def clinics():
    items = Clinic.query.all()
    points = [{"name": c.name, "lat": c.lat, "lng": c.lng, "address": c.address, "doctors": len(c.doctors)} for c in items if c.lat and c.lng]
    return render_template("clinics.html", clinics=items, points=points)


@bp.route("/about")
def about():
    return render_template("about.html", stats=get_stats())


@bp.route("/contact", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])      # spamdan himoya
def contact():
    if request.method == "POST":
        name, text = request.form.get("name", "").strip()[:60], request.form.get("message", "").strip()[:250]
        if name and text:
            notify_admins(f"Aloqa xabari — {name} ({request.form.get('phone', '')[:25]}): {text}")
            db.session.commit()
            flash("Xabaringiz yuborildi. Tez orada bog'lanamiz.", "success")
            return redirect(url_for("main.contact"))
        flash("Ism va xabarni to'ldiring.", "danger")
    return render_template("contact.html")


@bp.route("/search")
def search():
    q = request.args.get("q", "").strip()
    docs = clin = meds = []
    if q:
        like = f"%{like_escape(q[:100])}%"
        esc = {"escape": "\\"}
        docs = Doctor.query.outerjoin(Specialty).filter(Doctor.is_active.is_(True), or_(
            Doctor.first_name.ilike(like, **esc), Doctor.last_name.ilike(like, **esc), Specialty.name.ilike(like, **esc))).limit(12).all()
        clin = Clinic.query.filter(or_(Clinic.name.ilike(like, **esc), Clinic.address.ilike(like, **esc))).limit(8).all()
        meds = Medicine.query.filter(Medicine.name.ilike(like, **esc)).limit(12).all()
    return render_template("search.html", q=q, docs=docs, clin=clin, meds=meds)


@bp.route("/notifications", methods=["GET", "POST"])
@login_required
def notifications():
    if request.method == "POST":
        Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
        db.session.commit()
        return redirect(url_for("main.notifications"))
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.id.desc()).limit(50).all()
    return render_template("notifications.html", items=items)


@bp.route("/robots.txt")
def robots():
    return Response(f"User-agent: *\nDisallow: /admin\nSitemap: {request.url_root}sitemap.xml\n", mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemap():
    pages = ["main.index", "doctors.index", "pharmacy.index", "main.clinics", "main.about", "main.contact"]
    xml = "".join(f"<url><loc>{url_for(p, _external=True)}</loc></url>" for p in pages)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{xml}</urlset>', mimetype="application/xml")
