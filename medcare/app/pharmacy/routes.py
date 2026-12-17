"""Dorixona: katalog, dori sahifasi, savatcha (session), buyurtma, bekor qilish va tarix."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, current_app, abort
from flask_login import login_required, current_user

from ..core.security_utils import like_escape
from ..extensions import db, limiter, user_or_ip_key
from ..models import Medicine, MedicineCategory, Pharmacy, Order, ORDER_STATUS
from ..services import pharmacy_service as svc
from ..utils import to_int, redirect_back

bp = Blueprint("pharmacy", __name__)


def _cart():
    return session.setdefault("cart", {})


@bp.route("/")
def index():
    a = request.args
    q = Medicine.query
    if a.get("q"):
        q = q.filter(Medicine.name.ilike(f"%{like_escape(a['q'].strip())}%", escape="\\"))
    if a.get("category"):
        q = q.filter_by(category_id=to_int(a["category"]))
    if a.get("pharmacy"):
        q = q.filter_by(pharmacy_id=to_int(a["pharmacy"]))
    page = q.order_by(Medicine.name).paginate(page=to_int(a.get("page"), 1), per_page=current_app.config["ITEMS_PER_PAGE"], error_out=False)
    return render_template("pharmacy.html", pag=page, categories=MedicineCategory.query.all(), pharmacies=Pharmacy.query.all())


@bp.route("/medicine/<int:med_id>")
def detail(med_id):
    return render_template("medicine_detail.html", m=db.get_or_404(Medicine, med_id))


@bp.post("/cart/add/<int:med_id>")
def cart_add(med_id):
    m = db.get_or_404(Medicine, med_id)
    limit = current_app.config["MAX_QTY_PER_ITEM"]
    if m.requires_prescription:        # tibbiy xavfsizlik: retseptli dori savatchaga qo'shilmaydi
        flash("Bu dori faqat shifokor retsepti bilan beriladi. Dorixonaga retsept bilan boring.", "warning")
    elif (m.stock or 0) < 1:
        flash("Bu dori omborda qolmagan.", "warning")
    else:
        cart = _cart()
        cart[str(m.id)] = min(cart.get(str(m.id), 0) + 1, m.stock, limit)
        session.modified = True
        flash(f"«{m.name}» savatchaga qo'shildi.", "success")
    return redirect_back("pharmacy.index")

@bp.route("/cart")
def cart():
    items, total = [], 0
    default_pharmacy_id = None
    for mid, qty in svc.parse_cart(_cart(), current_app.config["MAX_QTY_PER_ITEM"]).items():
        m = db.session.get(Medicine, mid)
        if m:
            items.append((m, qty, (m.price or 0) * qty))
            total += (m.price or 0) * qty
            if default_pharmacy_id is None and m.pharmacy_id:
                default_pharmacy_id = m.pharmacy_id
    pharmacies = Pharmacy.query.order_by(Pharmacy.name).all()
    return render_template("cart.html", items=items, total=total, pharmacies=pharmacies, default_pharmacy_id=default_pharmacy_id)



@bp.post("/cart/update/<int:med_id>")
def cart_update(med_id):
    m, qty = db.get_or_404(Medicine, med_id), to_int(request.form.get("qty"))
    cart = _cart()
    if qty <= 0:
        cart.pop(str(med_id), None)
    elif m.requires_prescription:           # retseptli dorini savatga qo'shishning bu yo'li ham yopiq
        flash("Bu dori faqat shifokor retsepti bilan beriladi.", "warning")
    elif (m.stock or 0) < 1:
        cart.pop(str(med_id), None)
        flash("Bu dori omborda qolmagan.", "warning")
    else:
        cart[str(med_id)] = min(qty, m.stock, current_app.config["MAX_QTY_PER_ITEM"])
    session.modified = True
    return redirect(url_for("pharmacy.cart"))


@bp.post("/cart/checkout")
@login_required
@limiter.limit("10 per minute", key_func=user_or_ip_key)
def checkout():
    ok, res = svc.checkout(current_user, _cart(), current_app.config["MAX_QTY_PER_ITEM"])
    if not ok:
        flash(res, "danger")
        return redirect(url_for("pharmacy.cart" if _cart() else "pharmacy.index"))
    session["cart"] = {}
    flash("Buyurtmangiz qabul qilindi!", "success")
    return redirect(url_for("pharmacy.orders"))


@bp.route("/orders")
@login_required
def orders():
    return render_template("orders.html", statuses=ORDER_STATUS,
                           orders=Order.query.filter_by(user_id=current_user.id).order_by(Order.id.desc()).all())


@bp.post("/orders/<int:order_id>/cancel")
@login_required
def order_cancel(order_id):
    order = db.get_or_404(Order, order_id)
    if order.user_id != current_user.id and current_user.role != "admin":
        abort(404)                      # begona buyurtma mavjudligi ham oshkor bo'lmasin
    ok, msg = svc.cancel_order(order_id, current_user)
    flash(msg, "info" if ok else "danger")
    return redirect(url_for("pharmacy.orders"))
