"""AI yordamchi. API kaliti bo'lsa Claude API, bo'lmasa DEMO rejimi ishlatiladi.

Muhim qoidalar:
  * Shoshilinch holat (EMERGENCY) tekshiruvi AI'ga murojaatdan OLDIN va API'ga bog'liq bo'lmagan holda ishlaydi.
  * API'ga yuboriladigan matndan telefon/email/karta raqamlari yashiriladi.
  * API ishlamasa sayt to'xtamaydi: DEMO javob beriladi va u "demo" deb belgilanadi (haqiqiy AI deb ko'rsatilmaydi).
  * Xatolar loglanadi (kalit va foydalanuvchi matni log'ga yozilmaydi)."""
import logging
from dataclasses import dataclass

import requests
from flask import current_app

from ..core.chat import prepare_history
from ..core.safety import (detect_emergency, guard_reply, normalize, EMERGENCY_TEXT, SELF_HARM_TEXT,
                           EMERGENCY_WORDS)   # noqa: F401  (EMERGENCY_WORDS eski nom bilan ham import qilinadi)
from ..models import Doctor, Specialty, Clinic

log = logging.getLogger("medcare.ai")

API_URL = "https://api.anthropic.com/v1/messages"

SYMPTOMS = {
    "Kardiolog": ["yurak", "bosim", "puls"], "Nevrolog": ["bosh og'ri", "migren", "uvish", "bosh aylan"],
    "LOR": ["tomoq", "quloq", "burun", "yo'tal"], "Terapevt": ["isitma", "shamollash", "holsiz", "charchoq", "harorat"],
    "Dermatolog": ["toshma", "teri", "qichish", "husnbuzar"], "Stomatolog": ["tish", "milk"],
    "Oftalmolog": ["ko'z", "ko'rish"], "Pediatr": ["bola", "chaqaloq", "farzand"],
    "Endokrinolog": ["qand", "qalqonsimon", "semirish", "diabet"], "Ginekolog": ["homila", "hayz", "ayollar"],
    "Jarroh": ["jarohat", "operatsiya", "churra"],
}

# Javob manbalari (AIMessage.source va interfeysdagi yorliq)
SOURCE_LABELS = {
    "claude": "AI javobi (Claude) — tibbiy maslahat emas",
    "demo": "DEMO javob — haqiqiy AI emas, tayyor andozalar",
    "fallback": "DEMO javob — AI xizmati vaqtincha ishlamadi",
    "emergency": "Xavfsizlik ogohlantirishi",
}


@dataclass
class AIReply:
    text: str
    source: str            # claude | demo | fallback | emergency


class AIServiceError(Exception):
    """Claude API bilan bog'liq xato (foydalanuvchiga ko'rsatilmaydi, faqat loglanadi)."""


def ai_mode():
    """'claude' (API kaliti bor) yoki 'demo' — foydalanuvchiga aniq ko'rsatish uchun."""
    return "claude" if current_app.config.get("ANTHROPIC_API_KEY") else "demo"


def _system_prompt():
    specs = ", ".join(s.name for s in Specialty.query.all())
    docs = "; ".join(f"{d.full_name} ({d.specialty.name if d.specialty else '-'})"
                     for d in Doctor.query.filter_by(is_active=True).limit(15))
    return (
        "Sen MedCare platformasining AI yordamchisisan. Faqat o'zbek tilida, qisqa va tushunarli javob ber.\n"
        "QOIDALAR: 1) Tashxis qo'yma. 2) Dori dozasini aytma va dori buyurma. 3) Retseptli dorilarni tavsiya qilma. "
        "4) Xavfli belgilarda (ko'krak og'rig'i, nafas qisilishi, hushdan ketish, kuchli qon ketish, zaharlanish) darhol 103 ga "
        "murojaat qilishni ayt; suhbatning oldingi xabarlarida shunday belgi aytilgan bo'lsa, buni yana eslat. "
        "5) Kerak bo'lsa shifokorga murojaat qilishni eslat. 6) Foydalanuvchi o'zini yoki boshqani xavf ostiga qo'yadigan "
        "narsa yozsa, 103 ga murojaat qilishni va yaqin odamiga aytishni tavsiya qil. "
        "7) Foydalanuvchining shaxsiy ma'lumotlarini (telefon, manzil, hujjat raqami) so'rama.\n"
        "Sen shifokor mutaxassisligini tanlashga, saytdagi shifokorlar va klinikalarni topishga, qabulga yozilishga, "
        "dorixona bo'limiga va umumiy sog'liq ma'lumotlariga yordam berasan.\n"
        f"Mutaxassisliklar: {specs}.\nShifokorlar: {docs}."
    )


def _demo_reply(text):
    t = normalize(text)
    for spec, words in SYMPTOMS.items():
        if any(w in t for w in words):
            docs = Doctor.query.join(Specialty).filter(Specialty.name == spec, Doctor.is_active.is_(True)).limit(3).all()
            names = ", ".join(d.full_name for d in docs) or "hozircha shifokor yo'q"
            return (f"Aytgan belgilaringiz bo'yicha {spec} mutaxassisiga murojaat qilish mumkin. "
                    f"Saytdagi shifokorlar: {names}. «Qabulga yozilish» bo'limidan vaqt tanlang. "
                    "Bu tashxis emas — aniq xulosani faqat shifokor beradi.")
    if any(w in t for w in ["qabul", "yozil", "navbat"]):
        return ("Qabulga yozilish: 1) tizimga kiring, 2) «Qabulga yozilish»ni oching, 3) shifokor, sana va bo'sh vaqtni "
                "tanlang, 4) «Yozilish»ni bosing. Tasdiqlanganda bildirishnoma keladi.")
    if any(w in t for w in ["dori", "dorixona", "retsept"]):
        return ("«Dorixona» bo'limida retseptsiz dorilarni qidirib, savatchaga qo'shishingiz mumkin. Retseptli dorilar "
                "faqat shifokor retsepti bilan beriladi. Dori dozasini shifokor yoki farmatsevt bilan kelishing.")
    if "klinika" in t:
        names = ", ".join(c.name for c in Clinic.query.limit(5)) or "hozircha yo'q"
        return f"Hamkor klinikalarimiz: {names}. Manzil va xaritani «Klinikalar» sahifasida ko'rasiz."
    return ("Men MedCare yordamchisiman (DEMO rejim). Belgilaringizni yozing — qaysi mutaxassisga borishni aytaman, "
            "yoki qabul, dorixona va klinikalar haqida so'rang. Men shifokor emasman.")


def _call_claude(messages, system, key):
    """Claude API'ga so'rov. Muvaffaqiyatli bo'lsa javob matni, aks holda AIServiceError."""
    cfg = current_app.config
    try:
        r = requests.post(
            API_URL,
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": cfg["AI_MODEL"], "max_tokens": 600, "system": system, "messages": messages},
            timeout=(cfg["AI_TIMEOUT_CONNECT"], cfg["AI_TIMEOUT_READ"]))
    except requests.Timeout as e:
        raise AIServiceError("timeout") from e
    except requests.RequestException as e:
        raise AIServiceError(f"tarmoq xatosi: {type(e).__name__}") from e
    if r.status_code != 200:
        err_type = ""
        try:
            err_type = (r.json().get("error") or {}).get("type", "")
        except ValueError:
            pass
        raise AIServiceError(f"HTTP {r.status_code} {err_type}".strip())
    try:
        blocks = r.json().get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
    except (ValueError, AttributeError, TypeError) as e:
        raise AIServiceError("javob formati noto'g'ri") from e
    if not text:
        raise AIServiceError("bo'sh javob")
    return text


def ask(history, text):
    """history: [{'role','content'}] (oxirgi foydalanuvchi xabari ham ichida). AIReply qaytaradi. Hech qachon xato ko'tarmaydi."""
    # 1) Shoshilinch holat — AI'ga bog'liq emas, darhol
    kind = detect_emergency(text)
    if kind:
        return AIReply(SELF_HARM_TEXT if kind == "self_harm" else EMERGENCY_TEXT, "emergency")
    # 2) API kaliti yo'q — DEMO
    key = current_app.config.get("ANTHROPIC_API_KEY")
    if not key:
        return AIReply(_demo_reply(text), "demo")
    # 3) Claude API (xato bo'lsa DEMO'ga o'tadi, lekin buni ochiq aytadi)
    try:
        messages = prepare_history(history, max_messages=current_app.config["AI_HISTORY_MESSAGES"])
        if not messages:
            raise AIServiceError("bo'sh tarix")
        return AIReply(guard_reply(_call_claude(messages, _system_prompt(), key)), "claude")
    except AIServiceError as e:
        log.warning("Claude API xatosi: %s — DEMO javobga o'tildi", e)
    except Exception:
        log.exception("AI xizmatida kutilmagan xato — DEMO javobga o'tildi")
    return AIReply(_demo_reply(text) + "\n\n(AI xizmati vaqtincha ishlamayapti, demo javob berildi.)", "fallback")


def purge_old_conversations(days):
    """Oxirgi xabari `days` kundan eski bo'lgan AI suhbatlarni o'chiradi (saqlash muddati siyosati). O'chirilganlar sonini qaytaradi."""
    from datetime import timedelta
    from sqlalchemy import func
    from ..extensions import db
    from ..models import AIConversation, AIMessage, utcnow
    cutoff = utcnow() - timedelta(days=days)
    last_msg = (db.session.query(AIMessage.conversation_id, func.max(AIMessage.created_at).label("last"))
                .group_by(AIMessage.conversation_id).subquery())
    old = (db.session.query(AIConversation)
           .outerjoin(last_msg, last_msg.c.conversation_id == AIConversation.id)
           .filter(func.coalesce(last_msg.c.last, AIConversation.created_at) < cutoff).all())
    for conv in old:
        db.session.delete(conv)          # xabarlar kaskad bilan o'chadi
    db.session.commit()
    return len(old)
