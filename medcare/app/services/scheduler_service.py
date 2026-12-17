"""Fon vazifalari: bitta `tick()` hamma ishni bajaradi. Holat to'liq database'da -> server qayta ishga tushsa ham hech narsa yo'qolmaydi.

tick() IDEMPOTENT: ikki marta (yoki ikki jarayondan bir vaqtda) chaqirilsa ham takroriy xabar/taklif yaratilmaydi
(unikal indekslar, event_key, qulflar va shartli UPDATE'lar buni kafolatlaydi)."""
import logging

from ..extensions import db
from ..utils import now_local
from . import notification_service, pharmacy_service, queue_service

log = logging.getLogger("medcare.scheduler")


def tick(now=None):
    """Barcha fon vazifalarini bir marta bajaradi. Natija: {vazifa: bajarilgan ishlar soni | 'xato'}."""
    now = now or now_local()
    steps = (
        ("kelish_sorovlari", lambda: queue_service.scan_confirmations(now)),         # 30/20 daqiqalik so'rovlar
        ("javobsiz_sorovlar", lambda: queue_service.expire_confirmations(now)),      # javob bermaganlar -> navbat taklifi
        ("takliflar_muddati", lambda: queue_service.expire_offers(now)),             # 2 daqiqalik takliflar
        ("jarayonlarni_tiklash", lambda: queue_service.recover_processes(now)),      # qayta ishga tushgandan keyin davom ettirish
        ("javobsiz_buyurtmalar", lambda: pharmacy_service.expire_unanswered_orders(now)),   # dorixona javob bermadi
        ("tashqi_kanal", lambda: notification_service.deliver_pending_events(now)),  # webhook (SMS/Telegram)
    )
    result = {}
    for name, fn in steps:
        try:
            result[name] = fn()
        except Exception:
            db.session.rollback()
            log.exception("Fon vazifasi bajarilmadi: %s", name)
            result[name] = "xato"
    return result
