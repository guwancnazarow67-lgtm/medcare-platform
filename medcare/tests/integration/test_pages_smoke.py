"""Barcha ommaviy va rolga xos sahifalar xatosiz ochilishi (HTML template xatolarini ushlash uchun)."""
import pytest

PUBLIC = ["/", "/doctors/", "/pharmacy/", "/clinics", "/about", "/contact", "/search?q=ali", "/search", "/login", "/register",
          "/pharmacy/cart", "/robots.txt", "/sitemap.xml", "/api/stats", "/admin/login"]


@pytest.mark.parametrize("url", PUBLIC)
def test_public_pages_open(app, world, url):
    r = app.test_client().get(url)
    assert r.status_code in (200, 302), f"{url} -> {r.status_code}"


def test_doctor_detail_and_medicine_pages(app, world):
    c = app.test_client()
    assert c.get(f"/doctors/{world['doc_a']}").status_code == 200
    assert c.get(f"/pharmacy/medicine/{world['med']}").status_code == 200
    assert c.get("/doctors/99999").status_code == 404
    assert c.get("/pharmacy/medicine/99999").status_code == 404


def test_logged_in_pages_open(app, world, patient_a):
    for url in ("/profile", "/appointments/", "/ai/", "/ai/?new=1", "/pharmacy/orders", "/notifications",
                f"/doctors/{world['doc_a']}", "/doctors/?page=999&sort=price&min_rating=abc"):
        assert patient_a.get(url).status_code == 200, url


def test_doctor_pages_render_with_data(app, world, doctor_a):
    for url in ("/doctor-panel/", "/doctor-panel/appointments", "/doctor-panel/schedule", "/doctor-panel/profile", "/doctor-panel/reviews"):
        assert doctor_a.get(url).status_code == 200, url


def test_doctor_profile_update_validation(app, world, doctor_a):
    assert doctor_a.post("/doctor-panel/profile", data={"first_name": "Yangi", "last_name": "Ism", "phone": "+998 90 111 22 33", "bio": "x"}).status_code == 302
    assert doctor_a.post("/doctor-panel/profile", data={"first_name": "", "last_name": "Ism", "phone": "", "bio": ""}).status_code == 200
    assert doctor_a.post("/doctor-panel/profile", data={"first_name": "A", "last_name": "B", "phone": "abc", "bio": ""}).status_code == 200
