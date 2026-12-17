"""Holat (status) o'tish qoidalari: qaysi holatdan qaysi holatga o'tish mumkin va kim o'zgartira oladi."""

# Qabul: pending -> confirmed -> done; pending/confirmed -> cancelled. done va cancelled - yakuniy holatlar.
APPOINTMENT_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"in_progress", "done", "cancelled"},
    "in_progress": {"done"},                # qabul boshlandi -> yakunlandi
    "done": set(),
    "cancelled": set(),
}
ACTIVE_APPOINTMENT = ("pending", "confirmed")

# Rol bo'yicha qaysi YANGI holatga o'tkaza olishi
ACTOR_TARGETS = {
    "patient": {"cancelled"},
    "doctor": {"confirmed", "in_progress", "done", "cancelled"},
    "admin": {"confirmed", "in_progress", "done", "cancelled"},
}

# Buyurtma (dorixona yetkazib berish):
#   new -> accepted -> processing -> ready -> courier_assigned -> delivering -> delivered
#   new -> rejected (dorixona rad etdi / javob bermadi);  har qanday faol holatdan -> cancelled
# "done" — eski (v2) buyurtmalar holati; yakuniy hisoblanadi.
ORDER_TRANSITIONS = {
    "new": {"accepted", "rejected", "cancelled"},
    "accepted": {"processing", "cancelled"},
    "processing": {"ready", "cancelled"},
    "ready": {"courier_assigned", "delivering", "cancelled"},
    "courier_assigned": {"delivering", "cancelled"},
    "delivering": {"delivered", "cancelled"},
    "delivered": set(),
    "rejected": set(),
    "cancelled": set(),
    "done": set(),
}
ORDER_ACTIVE = ("new", "accepted", "processing", "ready", "courier_assigned", "delivering")
ORDER_RELEASES_STOCK = ("rejected", "cancelled")        # shu holatlarga o'tganda zaxira aynan bir marta qaytariladi
PATIENT_CANCELLABLE_ORDER = ("new", "accepted")         # bemor tayyorlash boshlanmaguncha bekor qila oladi
CANCELLABLE_ORDER = ORDER_ACTIVE

# Rol bo'yicha qaysi YANGI holatga o'tkaza olishi
ORDER_ACTOR_TARGETS = {
    "pharmacy": {"accepted", "rejected", "processing", "ready", "courier_assigned", "delivering", "delivered", "cancelled"},
    "courier": {"delivering", "delivered"},
    "patient": {"cancelled"},
    "admin": {"accepted", "rejected", "processing", "ready", "courier_assigned", "delivering", "delivered", "cancelled"},
}


def can_transition(table, current, new):
    return new in table.get(current, set())


def actor_may_set(actor, new_status):
    return new_status in ACTOR_TARGETS.get(actor, set())


def order_actor_may_set(actor, new_status):
    return new_status in ORDER_ACTOR_TARGETS.get(actor, set())
