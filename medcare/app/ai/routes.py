"""AI chatbot: suhbatlar tarixi, xabar yuborish, tozalash, o'chirish. Faqat o'z suhbatlariga ruxsat."""
from flask import Blueprint, render_template, request, jsonify, redirect, url_for, abort, flash, current_app
from flask_login import login_required, current_user

from ..extensions import db, limiter, user_or_ip_key
from ..models import AIConversation, AIMessage
from ..services import ai_service

bp = Blueprint("ai", __name__)


def _my_conv(cid):
    """Suhbat faqat egasiga tegishli bo'lsa qaytadi; aks holda None (mavjudligi ham oshkor bo'lmasin)."""
    if isinstance(cid, bool) or not isinstance(cid, int):
        return None
    c = db.session.get(AIConversation, cid)
    return c if c and c.user_id == current_user.id else None


def _my_conv_or_404(cid):
    c = _my_conv(cid)
    if c is None:
        abort(404)
    return c


@bp.route("/")
@login_required
def index():
    convs = AIConversation.query.filter_by(user_id=current_user.id).order_by(AIConversation.id.desc()).all()
    cid = request.args.get("c", type=int)
    if cid:
        current = _my_conv_or_404(cid)            # begona suhbat ochilsa 404
    else:
        current = None if request.args.get("new") else (convs[0] if convs else None)
    return render_template("ai_chat.html", convs=convs, current=current, ai_mode=ai_service.ai_mode(),
                           source_labels=ai_service.SOURCE_LABELS,
                           retention_days=current_app.config["AI_RETENTION_DAYS"])


@bp.post("/send")
@login_required
@limiter.limit("20 per minute; 200 per day", key_func=user_or_ip_key)
def send():
    data = request.get_json(silent=True) or {}
    text = (data.get("message") or "")
    if not isinstance(text, str):
        return jsonify(error="Xabar matn bo'lishi kerak"), 400
    text = text.strip()[:1000]
    if not text:
        return jsonify(error="Xabar bo'sh"), 400
    raw_cid = data.get("conversation_id")
    conv = _my_conv(raw_cid) if raw_cid is not None else None
    if raw_cid is not None and conv is None:
        return jsonify(error="Suhbat topilmadi"), 404

    # 1) Foydalanuvchi xabarini DARHOL saqlaymiz (qisqa tranzaksiya). Tashqi API'ni kutayotganda database qulfi ushlanmaydi
    if conv is None:
        conv = AIConversation(user_id=current_user.id, title=text[:40])
        db.session.add(conv)
        db.session.flush()
    db.session.add(AIMessage(conversation_id=conv.id, role="user", content=text))
    db.session.commit()
    conv_id, title = conv.id, conv.title

    # 2) AI javobi (shoshilinch holat tekshiruvi ichida; API xatosida DEMO'ga o'tadi, hech qachon xato ko'tarmaydi)
    history = [{"role": m.role, "content": m.content}
               for m in AIMessage.query.filter_by(conversation_id=conv_id).order_by(AIMessage.id.desc()).limit(20).all()][::-1]
    reply = ai_service.ask(history, text)

    # 3) Javobni saqlash
    db.session.add(AIMessage(conversation_id=conv_id, role="assistant", content=reply.text, source=reply.source))
    db.session.commit()
    return jsonify(reply=reply.text, source=reply.source, source_label=ai_service.SOURCE_LABELS[reply.source],
                   conversation_id=conv_id, title=title)


@bp.post("/<int:cid>/clear")
@login_required
def clear(cid):
    c = _my_conv_or_404(cid)
    AIMessage.query.filter_by(conversation_id=c.id).delete()
    db.session.commit()
    return redirect(url_for("ai.index", c=cid))


@bp.post("/<int:cid>/delete")
@login_required
def delete(cid):
    c = _my_conv_or_404(cid)
    db.session.delete(c)
    db.session.commit()
    return redirect(url_for("ai.index"))


@bp.post("/delete-all")
@login_required
def delete_all():
    """Foydalanuvchi barcha AI suhbatlarini o'chiradi (maxfiylik)."""
    for c in AIConversation.query.filter_by(user_id=current_user.id).all():
        db.session.delete(c)
    db.session.commit()
    flash("Barcha AI suhbatlaringiz o'chirildi.", "info")
    return redirect(url_for("ai.index"))
