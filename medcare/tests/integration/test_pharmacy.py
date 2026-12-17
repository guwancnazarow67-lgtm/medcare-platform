"""Dorixona: savat, checkout, zaxira (stock), parallel buyurtmalar, bekor qilish."""
import threading
from types import SimpleNamespace

from app.extensions import db
from app.models import Medicine, Order, OrderItem
from app.services import pharmacy_service as svc
from tests.conftest import make_user


def _stock(app, med_id):
    with app.app_context():
        return db.session.get(Medicine, med_id).stock


def _order(app, user_id, cart):
    with app.app_context():
        return svc.checkout(SimpleNamespace(id=user_id), cart)


def test_checkout_success_decreases_stock_and_uses_db_price(app, world, patient_a):
    patient_a.post(f"/pharmacy/cart/add/{world['med']}")
    patient_a.post(f"/pharmacy/cart/update/{world['med']}", data={"qty": 3})
    r = patient_a.post("/pharmacy/cart/checkout")
    assert r.status_code == 302 and r.headers["Location"].endswith("/pharmacy/orders")
    assert _stock(app, world["med"]) == 2
    with app.app_context():
        order = Order.query.one()
        assert order.total == 3 * 5000 and order.status == "new"
        assert [(i.quantity, i.price) for i in order.items] == [(3, 5000)]
    assert "Paratsetamol" in patient_a.get("/pharmacy/orders").get_data(as_text=True)


def test_checkout_rejects_insufficient_stock_without_partial_changes(app, world):
    with app.app_context():
        second = Medicine(name="Boshqa dori", price=1000, stock=1, requires_prescription=False)
        db.session.add(second)
        db.session.commit()
        second_id = second.id
    ok, msg = _order(app, world["pat_a"], {str(world["med"]): 2, str(second_id): 5})      # ikkinchisi yetmaydi
    assert not ok and "yetarli emas" in msg
    assert _stock(app, world["med"]) == 5 and _stock(app, second_id) == 1                    # hech narsa kamaymadi
    with app.app_context():
        assert Order.query.count() == 0


def test_prescription_medicine_cannot_be_ordered_even_by_crafted_request(app, world, patient_a):
    patient_a.post(f"/pharmacy/cart/add/{world['med_rx']}")
    patient_a.post(f"/pharmacy/cart/update/{world['med_rx']}", data={"qty": 2})            # savatga boshqa yo'l bilan qo'shishga urinish
    with patient_a.session_transaction() as s:
        assert not s.get("cart")
    ok, msg = _order(app, world["pat_a"], {str(world["med_rx"]): 1})                         # servisga to'g'ridan-to'g'ri
    assert not ok and "retsept" in msg
    assert _stock(app, world["med_rx"]) == 10


def test_checkout_sanitizes_bad_cart_values(app, world):
    for bad in ({}, {"abc": 1}, {str(world["med"]): -3}, {str(world["med"]): 0}, {"99999": 1}, None, "x"):
        ok, _ = _order(app, world["pat_a"], bad)
        assert not ok
    assert _stock(app, world["med"]) == 5
    ok, _ = _order(app, world["pat_a"], {str(world["med"]): 9999})                          # juda katta miqdor chegaralanadi, zaxiradan oshsa rad
    assert not ok and _stock(app, world["med"]) == 5


def test_concurrent_checkout_never_oversells(app, world):
    with app.app_context():
        users = [make_user(f"buyer{i}").id for i in range(8)]
        db.session.commit()
    barrier, results = threading.Barrier(len(users)), []

    def worker(uid):
        with app.app_context():
            barrier.wait()
            ok, _ = svc.checkout(SimpleNamespace(id=uid), {str(world["med"]): 2})
            results.append(ok)

    threads = [threading.Thread(target=worker, args=(u,)) for u in users]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 2                                  # 5 dona: faqat 2 ta xaridor 2 donadan oladi
    assert _stock(app, world["med"]) == 1                            # manfiy yoki noto'g'ri emas
    with app.app_context():
        assert Order.query.count() == 2


def test_user_cancel_restores_stock_exactly_once(app, world, patient_a):
    ok, order = _order(app, world["pat_a"], {str(world["med"]): 2})
    assert ok and _stock(app, world["med"]) == 3
    with app.app_context():
        oid = Order.query.one().id
    patient_a.post(f"/pharmacy/orders/{oid}/cancel")
    assert _stock(app, world["med"]) == 5
    patient_a.post(f"/pharmacy/orders/{oid}/cancel")                 # ikkinchi marta
    assert _stock(app, world["med"]) == 5                            # ikki marta qaytmadi
    with app.app_context():
        assert db.session.get(Order, oid).status == "cancelled"


def test_cancel_is_atomic_under_concurrency(app, world):
    ok, _ = _order(app, world["pat_a"], {str(world["med"]): 2})
    assert ok
    with app.app_context():
        oid = Order.query.one().id
    barrier, results = threading.Barrier(4), []

    def worker():
        with app.app_context():
            barrier.wait()
            results.append(svc.cancel_order(oid, SimpleNamespace(id=world["pat_a"], role="user"))[0])

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1
    assert _stock(app, world["med"]) == 5


def test_other_user_cannot_cancel_order(app, world, patient_b):
    _order(app, world["pat_a"], {str(world["med"]): 1})
    with app.app_context():
        oid = Order.query.one().id
    assert patient_b.post(f"/pharmacy/orders/{oid}/cancel").status_code == 404
    with app.app_context():
        assert db.session.get(Order, oid).status == "new"


def test_user_cannot_cancel_processing_but_admin_can(app, world, patient_a, admin_client):
    _order(app, world["pat_a"], {str(world["med"]): 2})
    with app.app_context():
        oid = Order.query.one().id
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "processing"})
    patient_a.post(f"/pharmacy/orders/{oid}/cancel")
    with app.app_context():
        assert db.session.get(Order, oid).status == "processing"
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "cancelled"})
    with app.app_context():
        assert db.session.get(Order, oid).status == "cancelled"
    assert _stock(app, world["med"]) == 5


def test_admin_order_status_rules(app, world, admin_client):
    _order(app, world["pat_a"], {str(world["med"]): 1})
    with app.app_context():
        oid = Order.query.one().id
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "done"})            # new -> done taqiqlangan
    with app.app_context():
        assert db.session.get(Order, oid).status == "new"
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "processing"})
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "done"})
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "cancelled"})       # yakunlangan buyurtma bekor bo'lmaydi
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "bogus"})
    with app.app_context():
        assert db.session.get(Order, oid).status == "done"
    assert _stock(app, world["med"]) == 4


def test_cancelled_order_cannot_be_reopened(app, world, admin_client, patient_a):
    _order(app, world["pat_a"], {str(world["med"]): 1})
    with app.app_context():
        oid = Order.query.one().id
    patient_a.post(f"/pharmacy/orders/{oid}/cancel")
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "new"})
    admin_client.post(f"/admin/pharmacy/order/{oid}", data={"status": "processing"})
    with app.app_context():
        assert db.session.get(Order, oid).status == "cancelled"
    assert _stock(app, world["med"]) == 5


def test_medicine_used_in_orders_cannot_be_deleted(app, world, admin_client):
    _order(app, world["pat_a"], {str(world["med"]): 1})
    admin_client.post(f"/admin/pharmacy/medicine/{world['med']}/delete")
    with app.app_context():
        assert db.session.get(Medicine, world["med"]) is not None
        assert OrderItem.query.count() == 1
    admin_client.post(f"/admin/pharmacy/medicine/{world['med_rx']}/delete")              # buyurtmalarda yo'q -> o'chadi
    with app.app_context():
        assert db.session.get(Medicine, world["med_rx"]) is None


def test_pharmacy_search_handles_wildcards_and_bad_page(app, world):
    c = app.test_client()
    assert c.get("/pharmacy/?q=%25").status_code == 200
    assert c.get("/pharmacy/?q=Parat&page=-5").status_code == 200
    assert c.get("/pharmacy/?page=abc&category=zzz").status_code == 200
    assert "Paratsetamol" in c.get("/pharmacy/?q=Parat").get_data(as_text=True)
    assert "Paratsetamol" not in c.get("/pharmacy/?q=%25").get_data(as_text=True)         # % belgisi hammasini ko'rsatmaydi
