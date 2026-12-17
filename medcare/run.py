"""Ishga tushirish fayli:  python run.py

Rejim APP_ENV bilan tanlanadi (standart: development). Production'da bu fayl emas, wsgi.py (waitress/gunicorn) ishlatiladi."""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    if not app.config["DEBUG"] and os.environ.get("APP_ENV", "development").lower() == "production":
        print("OGOHLANTIRISH: production uchun `waitress-serve --listen=0.0.0.0:8000 wsgi:app` ishlating (README'ga qarang).")
    # debug rejimi faqat development'da yoqiladi (config.py). Production'da traceback foydalanuvchiga ko'rsatilmaydi.
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")), debug=app.config["DEBUG"])
