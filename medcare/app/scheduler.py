"""Fon vazifalari ishga tushiruvchisi.

Ikki usul:
  1) Ilova ichida (standart, development uchun qulay): `start_background_scheduler(app)` — daemon oqim har
     SCHEDULER_INTERVAL_SECONDS soniyada tick() ni chaqiradi.
  2) Alohida jarayon (production uchun TAVSIYA): veb-serverlarda SCHEDULER_ENABLED=false, alohida `python worker.py`.
Ikkala holatda ham holat database'da, shuning uchun qayta ishga tushish vazifalarni yo'qotmaydi."""
import logging
import os
import threading

log = logging.getLogger("medcare.scheduler")


def start_background_scheduler(app):
    """Daemon oqimni ishga tushiradi. Test rejimida, o'chirilganda yoki Werkzeug reloader'ning asosiy jarayonida ishga tushmaydi."""
    if not app.config.get("SCHEDULER_ENABLED") or app.config.get("TESTING"):
        return None
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return None                                  # debug reloader: faqat bola jarayonda (ikki marta ishlamasligi uchun)
    if getattr(app, "_scheduler_thread", None) is not None:
        return app._scheduler_thread
    stop = threading.Event()
    interval = max(5, int(app.config["SCHEDULER_INTERVAL_SECONDS"]))

    def loop():
        from .services.scheduler_service import tick
        log.info("Fon vazifalari ishga tushdi (har %s soniyada)", interval)
        while not stop.is_set():
            try:
                with app.app_context():
                    tick()
            except Exception:
                log.exception("Scheduler tsiklida xato")
            stop.wait(interval)

    thread = threading.Thread(target=loop, name="medcare-scheduler", daemon=True)
    thread.start()
    app._scheduler_thread, app._scheduler_stop = thread, stop
    return thread
