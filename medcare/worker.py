"""Fon vazifalari uchun ALOHIDA jarayon (production uchun tavsiya):

    python worker.py

Veb-server(lar)ni SCHEDULER_ENABLED=false bilan ishga tushiring, bu esa — bitta worker. Vazifalar:
30/20 daqiqalik kelish so'rovlari, navbat takliflari (2 daqiqa), javobsiz buyurtmalar, webhook yetkazish.
Qayta ishga tushsa, holat database'dan tiklanadi. (Windows: alohida CMD oynasida yoki Task Scheduler / NSSM orqali.)"""
import signal
import threading

from app import create_app

app = create_app(overrides={"SCHEDULER_ENABLED": False})      # worker o'zi tsiklni boshqaradi
stop = threading.Event()


def _graceful(*_):
    stop.set()


if __name__ == "__main__":
    from app.services.scheduler_service import tick
    signal.signal(signal.SIGINT, _graceful)
    signal.signal(signal.SIGTERM, _graceful)
    interval = max(5, int(app.config["SCHEDULER_INTERVAL_SECONDS"]))
    print(f"MedCare worker ishga tushdi (har {interval} soniyada). To'xtatish: Ctrl+C")
    while not stop.is_set():
        with app.app_context():
            print(tick())
        stop.wait(interval)
