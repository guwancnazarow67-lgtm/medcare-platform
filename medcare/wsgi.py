"""Production uchun kirish nuqtasi (WSGI):   waitress-serve --listen=0.0.0.0:8000 wsgi:app
APP_ENV=production va SECRET_KEY .env faylida yoki muhit o'zgaruvchilarida berilgan bo'lishi shart."""
import os

os.environ.setdefault("APP_ENV", "production")

from app import create_app  # noqa: E402

app = create_app()
