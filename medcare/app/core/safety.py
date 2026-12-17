"""Tibbiy xavfsizlik: shoshilinch holat aniqlash, shaxsiy ma'lumotni yashirish, doza haqidagi javobni cheklash.

Muhim cheklov: bu kalit so'z/ibora asosidagi tekshiruv. U har bir xavfli holatni ushlay olmaydi
(masalan, imlo xatolari yoki boshqa tildagi yozuvlar). Shuning uchun AI tizim ko'rsatmasida ham xavfli
holatlar uchun alohida qoida bor va sayt pastida "tibbiy maslahat emas" eslatmasi turadi."""
import re
import unicodedata

# Barcha apostrof ko'rinishlari -> oddiy '  (o'zbek lotin yozuvida o‘, oʻ, o’, o` ... uchraydi)
_APOS = dict.fromkeys(map(ord, "ʻʼ’‘`´′ʹ"), "'")

EMERGENCY_TEXT = ("⚠️ Bu belgilar xavfli bo'lishi mumkin. Iltimos, DARHOL 103 (tez yordam) ga qo'ng'iroq qiling "
                  "yoki eng yaqin shifoxonaga boring. Men shifokor emasman va bunday holatda kutib turmang.")
SELF_HARM_TEXT = ("Aytganlaringiz meni jiddiy tashvishga soldi. Iltimos, hoziroq yoningizdagi yaqin odamingizga ayting "
                  "va 103 (tez yordam) ga qo'ng'iroq qiling yoki eng yaqin shifoxonaga boring. Siz yolg'iz emassiz — "
                  "yordam so'rash kuch belgisi. Men shifokor emasman, shuning uchun bu holatda mutaxassis yordami kerak.")

# Oddiy kalit so'zlar (eski EMERGENCY_WORDS ro'yxati saqlab qolindi va kengaytirildi)
EMERGENCY_WORDS = ["ko'krak og'ri", "nafas qisil", "nafas ololmayap", "hushdan ket", "hushini yo'qot", "insult",
                   "qon qusish", "qattiq qon ket", "zaharlan", "yurak to'xta", "infarkt", "tutqanoq"]
SELF_HARM_WORDS = ["o'zimni o'ldir", "o'zimni osib", "intihor", "o'lgim kel", "yashagim kelmay", "o'z joniga qasd"]

_W = r"(?:\s+\w+){0,3}?"      # oraliqdagi 0-3 ta so'z ("ko'kragimda qattiq og'riq")

_MEDICAL_PATTERNS = [re.compile(p) for p in [
    # --- lotin (o'zbek) ---
    r"ko'kra[kg]\w*" + _W + r"\s+(?:og'ri|sanchi|siqil|bosil|qisil|yonay)",
    r"yura[kg]\w*" + _W + r"\s+(?:og'ri|sanchi|siqil)",
    r"yurak\s+xuruj", r"infarkt", r"yura[kg]\w*\s+(?:to'xta|urmay)", r"puls\w*\s+yo'q",
    r"nafas\w*" + _W + r"\s+(?:qis|olol|olmay|yetmay|to'xta|tiqil|qiyin)",
    r"havo\s+yetmay", r"bo'g'il\w*", r"tomog'\w*" + _W + r"\s+(?:tiqil|shish|bit)",
    r"hush\w*" + _W + r"\s+(?:ket|yo'qot|yo'qol|buz)", r"hushsiz", r"tutqanoq", r"talvasa", r"komaga",
    r"insult", r"falaj", r"yuz\w*" + _W + r"\s+qiyshay", r"gapira\s+olmay",
    r"qon\s+qus", r"qon\s+tupur", r"qonli\s+(?:qusuq|axlat|najas)", r"qora\s+(?:axlat|najas)",
    r"qattiq\s+qon\s+ket", r"(?:ko'p|kuchli)\s+qon\s+(?:ket|yo'qot)", r"qon\s+ket\w*" + _W + r"\s+to'xtamay",
    r"zaharlan", r"zahar\w*\s+ichib", r"ko'p\s+(?:dori|tabletka)\w*\s+(?:ichib|yutib)",
    r"dozadan\s+(?:ortiq|oshi)", r"ortiqcha\s+doza", r"overdoz", r"anafilaksi",
    r"(?:lab|til|yuz)\w*\s+shish\w*",
    # --- kirill (o'zbek) ---
    r"кўкра\w*" + _W + r"\s+(?:оғри|огри|сиқил)", r"нафас\w*" + _W + r"\s+(?:қис|ол|етмай|тиқил)",
    r"ҳуш\w*" + _W + r"\s+(?:кет|йўқот)", r"қон\s+қус", r"заҳарлан", r"инсульт", r"инфаркт",
    # --- rus ---
    r"боль\s+в\s+груди", r"грудь\s+болит", r"болит\s+(?:в\s+)?(?:грудь|груди|сердце)", r"не\s+могу\s+дышать",
    r"трудно\s+дышать", r"задыха", r"потерял\w*\s+сознан", r"без\s+сознан", r"инсульт", r"инфаркт",
    r"рвота\s+кровью", r"кровь\s+не\s+останавл", r"отравил", r"отравлен", r"судорог", r"остановка\s+сердца",
]]

_SELF_HARM_PATTERNS = [re.compile(p) for p in [
    r"o'zimni\s+(?:o'ldir|osib|yo'q\s+qil|kes|jarohatla|zaharla)", r"o'z\s+joniga\s+qasd",
    r"o'z-o'zini\s+(?:o'ldir|jarohatla)", r"o'lgim\s+kel", r"o'lib\s+qolgim\s+kel", r"yashagim\s+kelmay",
    r"intihor", r"jonimga\s+qasd", r"o'zimga\s+zarar\s+yetkaz",
    r"ўзимни\s+ўлдир", r"ўлгим\s+кел", r"яшагим\s+келмай", r"интиҳор",
    r"хочу\s+умереть", r"покончить\s+с\s+собой", r"суицид", r"убить\s+себя", r"не\s+хочу\s+жить",
]]


def normalize(text):
    """Kichik harf, barcha apostrof ko'rinishlari -> ', ortiqcha bo'shliqlarsiz."""
    t = unicodedata.normalize("NFKC", text or "").lower().translate(_APOS)
    return re.sub(r"\s+", " ", t).strip()


def detect_emergency(text):
    """'self_harm', 'medical' yoki None. Xavfsiz tomonga xato qiladi (yolg'on signal bo'lishi mumkin)."""
    t = normalize(text)
    if not t:
        return None
    if any(w in t for w in SELF_HARM_WORDS) or any(p.search(t) for p in _SELF_HARM_PATTERNS):
        return "self_harm"
    if any(w in t for w in EMERGENCY_WORDS) or any(p.search(t) for p in _MEDICAL_PATTERNS):
        return "medical"
    return None


# ---------------- Shaxsiy ma'lumotni yashirish (API'ga yuborishdan oldin) ----------------
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)")     # karta, PINFL va h.k. (13-19 raqam)
_PHONE = re.compile(r"(?<!\d)(?:\+?998[\s\-]?)?\(?\d{2}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)")
_PASSPORT = re.compile(r"\b[A-Za-z]{2}\s?\d{7}\b")


def redact_pii(text):
    """Telefon, email, karta/ID raqami va pasport seriyasini [..] bilan almashtiradi."""
    t = _EMAIL.sub("[email]", text or "")
    t = _LONG_NUMBER.sub("[raqam]", t)
    t = _PHONE.sub("[telefon]", t)
    return _PASSPORT.sub("[pasport]", t)


# ---------------- Doza haqidagi javobni cheklash ----------------
_DOSE_QTY = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mg|mkg|mcg|ml|g|gr|tabletka\w*|tab|kapsula\w*|tomchi\w*|ampula\w*|iu)\b")
_DOSE_FREQ = re.compile(r"(?:kuniga|kunda|marta|mahal|soatda|har\s+\d+\s+soat|ertalab|kechqurun|ovqatdan)")
DOSE_NOTE = ("\n\n⚠️ Dori dozasi va qabul qilish tartibini faqat shifokor yoki farmatsevt belgilaydi. "
             "Yuqoridagi ma'lumot ko'rsatma emas.")


def looks_like_dosage(text):
    t = normalize(text)
    return bool(_DOSE_QTY.search(t) and _DOSE_FREQ.search(t))


def guard_reply(text):
    """AI javobida doza ko'rsatmasi bo'lib ko'rinsa, ogohlantirish qo'shadi; juda uzun javobni qisqartiradi."""
    text = (text or "").strip()[:4000]
    return text + DOSE_NOTE if looks_like_dosage(text) else text
