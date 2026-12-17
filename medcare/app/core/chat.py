"""AI suhbat tarixini Claude API talablariga moslab tayyorlash."""
from .safety import redact_pii


def prepare_history(history, max_messages=10, max_chars=6000, redact=True):
    """history: [{'role','content'}] — oxirgi element foydalanuvchining joriy xabari.

    Muhim: Claude API birinchi xabar 'user' bo'lishini talab qiladi. Oxirgi 10 ta xabarni kesib olganda
    ro'yxat 'assistant' bilan boshlanib qolishi mumkin edi (API 400 xatosi -> jim DEMO'ga o'tish). Bu yerda tuzatilgan.
    """
    clean = []
    for m in history or []:
        role = m.get("role")
        content = (m.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if redact and role == "user":
            content = redact_pii(content)          # API'ga shaxsiy ma'lumot ketmasin
        clean.append({"role": role, "content": content[:2000]})
    clean = clean[-max_messages:]
    while len(clean) > 1 and sum(len(m["content"]) for m in clean) > max_chars:
        clean.pop(0)
    while clean and clean[0]["role"] != "user":
        clean.pop(0)
    return clean
