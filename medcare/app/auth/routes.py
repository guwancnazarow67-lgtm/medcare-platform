"""Kirish, ro'yxatdan o'tish, chiqish va shaxsiy kabinet."""
import logging

from flask import Blueprint, render_template, redirect, url_for, flash, request, session
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash

from ..extensions import db, limiter, login_attempt_key, failed_attempt
from ..models import User, Notification, Appointment, AIConversation
from ..forms import LoginForm, RegisterForm, ProfileForm, ChangePasswordForm
from ..utils import make_login, safe_next
from ..services.notification_service import notify

bp = Blueprint("auth", __name__)
log = logging.getLogger("medcare.auth")

# Mavjud bo'lmagan login kiritilganda ham parol tekshiruvi vaqti taxminan bir xil bo'lishi uchun
_DUMMY_HASH = generate_password_hash("mavjud-bolmagan-foydalanuvchi")


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = RegisterForm()
    if form.validate_on_submit():
        phone = " ".join(form.phone.data.split())
        if User.query.filter_by(phone=phone).first():
            flash("Bu telefon raqami allaqachon ro'yxatdan o'tgan.", "danger")
        else:
            try:
                u = User(login=make_login("user"), first_name=form.first_name.data.strip(),
                         last_name=form.last_name.data.strip(), phone=phone, role="user")
                u.set_password(form.password.data)
                db.session.add(u)
                db.session.flush()
                notify(u.id, "MedCare'ga xush kelibsiz! Endi shifokorga onlayn yozilishingiz mumkin.")
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Ro'yxatdan o'tishda xatolik. Qayta urinib ko'ring.", "danger")
                return render_template("register.html", form=form)
            login_user(u)
            session.permanent = True
            flash(f"Ro'yxatdan o'tdingiz! Sizning loginingiz: {u.login} — uni saqlab qo'ying.", "success")
            return redirect(url_for("auth.profile"))
    return render_template("register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per 15 minutes", methods=["POST"], key_func=login_attempt_key, deduct_when=failed_attempt)
@limiter.limit("30 per hour", methods=["POST"], deduct_when=failed_attempt)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = LoginForm()
    if form.validate_on_submit():
        u = User.query.filter_by(login=form.login.data.strip().lower()).first()
        if u:
            ok = u.check_password(form.password.data)
        else:
            check_password_hash(_DUMMY_HASH, form.password.data)
            ok = False
        if not ok or u.role == "admin":              # admin faqat /admin/login orqali kiradi
            log.warning("Muvaffaqiyatsiz kirish urinishi (IP: %s)", request.remote_addr)
            flash("Login yoki parol noto'g'ri.", "danger")
        elif u.is_blocked:
            flash("Hisobingiz bloklangan. Administratorga murojaat qiling.", "danger")
        else:
            login_user(u)
            session.permanent = True
            return redirect(safe_next(request.args.get("next")) or
                            url_for("doctor_panel.dashboard" if u.role == "doctor" else "main.index"))
    return render_template("login.html", form=form)


@bp.post("/logout")
@login_required
def logout():
    """Chiqish faqat POST (CSRF tokeni bilan): begona sayt rasm/havola orqali sizni tizimdan chiqarib yubora olmaydi."""
    logout_user()
    session.pop("cart", None)
    flash("Tizimdan chiqdingiz.", "info")
    return redirect(url_for("main.index"))


@bp.route("/profile")
@login_required
def profile():
    appts = Appointment.query.filter_by(user_id=current_user.id).order_by(Appointment.date.desc(), Appointment.time.desc()).all()
    return render_template(
        "profile.html", pform=ProfileForm(obj=current_user), cform=ChangePasswordForm(),
        upcoming=[a for a in appts if a.status in ("pending", "confirmed")],
        history=[a for a in appts if a.status in ("done", "cancelled")],
        notifications=Notification.query.filter_by(user_id=current_user.id).order_by(Notification.id.desc()).limit(30).all(),
        conversations=AIConversation.query.filter_by(user_id=current_user.id).order_by(AIConversation.id.desc()).all())


@bp.post("/profile/update")
@login_required
def profile_update():
    form = ProfileForm()
    if form.validate_on_submit():
        phone = " ".join(form.phone.data.split())
        if User.query.filter(User.phone == phone, User.id != current_user.id).first():
            flash("Bu telefon raqami boshqa foydalanuvchida mavjud.", "danger")
        else:
            current_user.first_name, current_user.last_name = form.first_name.data.strip(), form.last_name.data.strip()
            current_user.phone = phone
            db.session.commit()
            flash("Profil yangilandi.", "success")
    else:
        flash(next(iter(sum(form.errors.values(), [])), "Xatolik"), "danger")
    return redirect(url_for("auth.profile"))


@bp.post("/profile/password")
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.old.data):
            flash("Joriy parol noto'g'ri.", "danger")
        elif form.old.data == form.new.data:
            flash("Yangi parol joriy paroldan farq qilsin.", "danger")
        else:
            current_user.set_password(form.new.data)
            db.session.commit()
            log.info("Parol o'zgartirildi (user_id=%s)", current_user.id)
            flash("Parol o'zgartirildi.", "success")
    else:
        flash(next(iter(sum(form.errors.values(), [])), "Xatolik"), "danger")
    return redirect(url_for("auth.profile"))
