"""Kuryer uchun alohida, faqat o'ziga biriktirilgan buyurtmalarga tegishli boshqaruv paneli."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from .extensions import db, login_manager
from .models import Order, ORDER_STATUS
from .services import pharmacy_service as svc
from .utils import to_int

bp = Blueprint("courier_panel", __name__, url_prefix="/courier")
PER_PAGE = 25


@bp.before_request
def guard():
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != "courier":
        abort(403)


def _courier():
    courier = current_user.courier_profile
    if not courier or not courier.is_active:
        abort(403, description="Hisobingizga faol kuryer profili biriktirilmagan. Administratorga murojaat qiling.")
    return courier


@bp.route("/")
def dashboard():
    c = _courier()
    tab = request.args.get("tab", "active")
    q = Order.query.filter_by(courier_id=c.id)

    active_statuses = ("courier_assigned", "delivering")
    history_statuses = ("delivered", "cancelled", "rejected", "done")

    if tab == "history":
        q = q.filter(Order.status.in_(history_statuses))
    elif tab in ORDER_STATUS:
        q = q.filter_by(status=tab)
    else:
        tab = "active"
        q = q.filter(Order.status.in_(active_statuses))

    pag = q.order_by(Order.id.desc()).paginate(
        page=to_int(request.args.get("page"), 1), per_page=PER_PAGE, error_out=False
    )

    all_q = Order.query.filter_by(courier_id=c.id)
    delivered_orders = all_q.filter_by(status="delivered").all()
    stats = {
        "active": all_q.filter(Order.status.in_(active_statuses)).count(),
        "delivering": all_q.filter_by(status="delivering").count(),
        "delivered": len(delivered_orders),
        "delivery_earned": sum((o.delivery_fee or 0) for o in delivered_orders),
    }

    return render_template(
        "courier_panel/dashboard.html",
        c=c,
        pag=pag,
        orders=pag.items,
        tab=tab,
        stats=stats,
        statuses=ORDER_STATUS,
    )


@bp.post("/orders/<int:order_id>/status")
def order_status(order_id):
    c = _courier()
    order = db.get_or_404(Order, order_id)
    if order.courier_id != c.id:
        abort(404)

    new_status = (request.form.get("status") or "").strip()
    if new_status not in ("delivering", "delivered"):
        flash("Kuryer faqat «Yetkazilmoqda» yoki «Yetkazib berildi» holatiga o‘tkaza oladi.", "danger")
        return redirect(url_for("courier_panel.dashboard"))

    ok, msg = svc.transition_order(order_id, new_status, current_user)
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("courier_panel.dashboard"))
