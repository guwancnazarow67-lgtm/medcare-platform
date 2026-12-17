"""Bildirishnomalar: sayt ichidagi (in-app) + ixtiyoriy tashqi kanal (webhook).

IDEMPOTENT: `event_key` berilsa, shu kalit bilan bir marta yaratiladi (notification_events.event_key — UNIKAL). Shuning uchun
fon vazifasi (scheduler) qayta ishga tushsa yoki ikki marta ishlasa ham, bemorga bir xil xabar ikki marta bormaydi.

Tashqi kanal (SMS/Telegram): `NOTIFY_WEBHOOK_URL` berilsa, har bir hodisa shu manzilga JSON sifatida yuboriladi (qayta urinish bilan).
Tayyor SMS provayderi ulanmagan — webhook orqali o'zingiz yoki integrator ulaydi (README)."""
import json
import logging
from datetime import timedelta

import requests
from flask import current_app

from ..extensions import db
from ..models import Notification, NotificationEvent, User, utcnow

log = logging.getLogger("medcare.notify")
MAX_ATTEMPTS = 5


def notify(user_id, text, kind=None, ref_id=None, link=None, event_key=None):
    """Bildirishnoma qo'shadi (commit chaqiruvchida). event_key berilsa va shu kalit bilan hodisa allaqachon bor bo'lsa — None."""
    if not user_id:
        return None
    if event_key and NotificationEvent.query.filter_by(event_key=event_key).first():
        return None
    note = Notification(user_id=user_id, text=text[:300], kind=kind, ref_id=ref_id, link=link)
    db.session.add(note)
    if event_key:
        db.session.flush()                                   # note.id kerak
        external = bool(current_app.config.get("NOTIFY_WEBHOOK_URL"))
        payload = None
        if external:
            user = db.session.get(User, user_id)
            payload = json.dumps({"event_key": event_key, "kind": kind, "text": note.text, "ref_id": ref_id, "link": link,
                                  "user_id": user_id, "phone": user.phone if user else None}, ensure_ascii=False)
        db.session.add(NotificationEvent(
            event_key=event_key[:120], kind=kind, user_id=user_id, ref_id=ref_id, notification_id=note.id,
            status="pending" if external else "sent", sent_at=None if external else utcnow(),
            next_attempt_at=utcnow() if external else None, payload=payload))
    return note


def notify_admins(text):
    for a in User.query.filter_by(role="admin"):
        notify(a.id, text)


def deliver_pending_events(now=None, limit=50):
    """Tashqi kanalga (webhook) yetkazilmagan hodisalarni yuboradi. Xato bo'lsa, kutish vaqti oshib boradi; 5 urinishdan keyin 'failed'."""
    url = current_app.config.get("NOTIFY_WEBHOOK_URL")
    if not url:
        return 0
    now = utcnow()
    events = (NotificationEvent.query.filter(NotificationEvent.status == "pending", NotificationEvent.next_attempt_at <= now)
              .order_by(NotificationEvent.id).limit(limit).all())
    sent = 0
    for ev in events:
        try:
            r = requests.post(url, data=(ev.payload or "{}").encode("utf-8"),
                              headers={"Content-Type": "application/json"}, timeout=(3, 7))
            ok = 200 <= r.status_code < 300
            err = None if ok else f"HTTP {r.status_code}"
        except requests.RequestException as e:
            ok, err = False, type(e).__name__
        ev.attempts = (ev.attempts or 0) + 1
        if ok:
            ev.status, ev.sent_at, ev.last_error = "sent", utcnow(), None
            sent += 1
        else:
            ev.last_error = err
            if ev.attempts >= MAX_ATTEMPTS:
                ev.status = "failed"
            else:
                ev.next_attempt_at = utcnow() + timedelta(seconds=min(30 * 2 ** ev.attempts, 3600))
            log.warning("Webhook yuborilmadi (event=%s, urinish=%s): %s", ev.event_key, ev.attempts, err)
        db.session.commit()
    return sent
