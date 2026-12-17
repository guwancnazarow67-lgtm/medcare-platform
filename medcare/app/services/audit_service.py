"""Audit jurnali: admin va muhim amallar yoziladi (parol va maxfiy ma'lumotlarsiz)."""
from flask import request, has_request_context
from flask_login import current_user

from ..extensions import db
from ..models import AuditLog


def audit(action, target="", detail="", actor=None):
    """Jurnalga yozuv qo'shadi. Commit chaqiruvchi tomonidan qilinadi (shunda amal bilan birga atomik saqlanadi)."""
    if actor is None and has_request_context() and current_user.is_authenticated:
        actor = current_user._get_current_object()
    ip = request.remote_addr if has_request_context() else None
    db.session.add(AuditLog(
        actor_id=actor.id if actor else None, actor_login=(actor.login if actor else "")[:40],
        action=str(action)[:40], target=str(target)[:80], detail=str(detail)[:300], ip=(ip or "")[:45]))
