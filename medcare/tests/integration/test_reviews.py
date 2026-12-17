"""Sharhlar: ruxsatlar, takroriy sharh, baho tekshiruvi, admin moderatsiyasi."""
from datetime import date, time, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Appointment, Review


def _visit(app, world, status="done"):
    with app.app_context():
        db.session.add(Appointment(user_id=world["pat_a"], doctor_id=world["doc_a"], date=date.today() - timedelta(days=2),
                                   time=time(10, 0), duration_minutes=30, patient_name="Bemor", phone="+998901112233",
                                   kind="clinic", status=status))
        db.session.commit()


def _reviews(app):
    with app.app_context():
        return Review.query.all(), [(r.rating, r.text) for r in Review.query.all()]


def test_review_requires_completed_visit(app, world, patient_a):
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 5, "text": "zo'r"})
    assert _reviews(app)[0] == []
    _visit(app, world, status="cancelled")                                       # bekor qilingan qabul hisobga olinmaydi
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 5, "text": "zo'r"})
    assert _reviews(app)[0] == []


def test_review_after_completed_visit_and_no_duplicates(app, world, patient_a):
    _visit(app, world)
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 5, "text": "zo'r"})
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 3, "text": "o'zgardi"})   # yangilanadi, ikkinchi qator emas
    items = _reviews(app)[1]
    assert items == [(3, "o'zgardi")]


def test_review_validation(app, world, patient_a):
    _visit(app, world)
    for bad in ({"rating": 0}, {"rating": 6}, {"rating": "abc"}, {}, {"rating": -1}):
        patient_a.post(f"/doctors/{world['doc_a']}/review", data=bad)
    assert _reviews(app)[0] == []
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 4, "text": "x" * 2000})
    assert len(_reviews(app)[1][0][1]) == 600                                    # matn qisqartirildi


def test_review_requirement_can_be_disabled(app, world, patient_a):
    app.config["REVIEW_REQUIRES_COMPLETED_VISIT"] = False
    patient_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 4, "text": "yaxshi"})
    assert len(_reviews(app)[0]) == 1


def test_doctor_and_admin_cannot_review(app, world, doctor_a, admin_client):
    app.config["REVIEW_REQUIRES_COMPLETED_VISIT"] = False
    doctor_a.post(f"/doctors/{world['doc_a']}/review", data={"rating": 5, "text": "o'zimga"})        # o'z-o'ziga sharh
    admin_client.post(f"/doctors/{world['doc_a']}/review", data={"rating": 1, "text": "admin"})
    assert _reviews(app)[0] == []


def test_database_blocks_duplicate_reviews(app, world):
    with app.app_context():
        db.session.add(Review(user_id=world["pat_a"], doctor_id=world["doc_a"], rating=5, text="a"))
        db.session.commit()
        db.session.add(Review(user_id=world["pat_a"], doctor_id=world["doc_a"], rating=4, text="b"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_doctor_sees_own_reviews_and_rating(app, world, doctor_a):
    with app.app_context():
        db.session.add_all([Review(user_id=world["pat_a"], doctor_id=world["doc_a"], rating=5, text="A-sharh"),
                            Review(user_id=world["pat_b"], doctor_id=world["doc_a"], rating=3, text="B-sharh"),
                            Review(user_id=world["pat_b"], doctor_id=world["doc_b"], rating=1, text="BOSHQA-SHIFOKOR")])
        db.session.commit()
        from app.models import Doctor
        assert db.session.get(Doctor, world["doc_a"]).rating == 4.0
    html = doctor_a.get("/doctor-panel/reviews").get_data(as_text=True)
    assert "A-sharh" in html and "B-sharh" in html and "BOSHQA-SHIFOKOR" not in html


def test_admin_can_moderate_reviews(app, world, admin_client, patient_a):
    with app.app_context():
        db.session.add(Review(user_id=world["pat_a"], doctor_id=world["doc_a"], rating=2, text="haqorat"))
        db.session.commit()
        rid = Review.query.one().id
    assert "haqorat" in admin_client.get("/admin/reviews").get_data(as_text=True)
    assert patient_a.post(f"/admin/reviews/{rid}/delete").status_code == 302            # oddiy foydalanuvchi o'chira olmaydi
    assert len(_reviews(app)[0]) == 1
    admin_client.post(f"/admin/reviews/{rid}/delete")
    assert _reviews(app)[0] == []
