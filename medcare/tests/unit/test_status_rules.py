import unittest
from app.core.status_rules import (APPOINTMENT_TRANSITIONS, ORDER_TRANSITIONS, ORDER_ACTIVE, PATIENT_CANCELLABLE_ORDER,
                                   can_transition, actor_may_set, order_actor_may_set)


class AppointmentRules(unittest.TestCase):
    def test_valid_flow(self):
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "pending", "confirmed"))
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "confirmed", "done"))
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "pending", "cancelled"))
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "confirmed", "cancelled"))

    def test_invalid_transitions(self):
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "pending", "done"))        # tasdiqlamay yakunlab bo'lmaydi
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "cancelled", "confirmed"))  # bekor qilinganni tiklab bo'lmaydi
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "done", "cancelled"))
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "done", "pending"))
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "confirmed", "pending"))

    def test_unknown_status(self):
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "weird", "done"))
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "pending", "weird"))

    def test_actor_permissions(self):
        self.assertTrue(actor_may_set("patient", "cancelled"))
        self.assertFalse(actor_may_set("patient", "confirmed"))     # bemor o'z qabulini o'zi tasdiqlay olmaydi
        self.assertFalse(actor_may_set("patient", "done"))
        self.assertTrue(actor_may_set("doctor", "confirmed"))
        self.assertTrue(actor_may_set("admin", "done"))
        self.assertFalse(actor_may_set("stranger", "cancelled"))


class OrderRules(unittest.TestCase):
    FLOW = ["new", "accepted", "processing", "ready", "courier_assigned", "delivering", "delivered"]

    def test_full_delivery_flow(self):
        for a, b in zip(self.FLOW, self.FLOW[1:]):
            self.assertTrue(can_transition(ORDER_TRANSITIONS, a, b), f"{a}->{b}")

    def test_pharmacy_may_reject_only_new_orders(self):
        self.assertTrue(can_transition(ORDER_TRANSITIONS, "new", "rejected"))
        for s in ("accepted", "processing", "ready", "delivering"):
            self.assertFalse(can_transition(ORDER_TRANSITIONS, s, "rejected"), s)

    def test_cannot_skip_steps(self):
        self.assertFalse(can_transition(ORDER_TRANSITIONS, "new", "processing"))     # avval qabul qilish kerak
        self.assertFalse(can_transition(ORDER_TRANSITIONS, "accepted", "ready"))
        self.assertFalse(can_transition(ORDER_TRANSITIONS, "ready", "delivered"))
        self.assertFalse(can_transition(ORDER_TRANSITIONS, "new", "delivered"))

    def test_terminal_states_are_final(self):
        # yakuniy holatdan qaytib bo'lmaydi -> zaxira ikki marta qaytarilmaydi
        for final in ("delivered", "rejected", "cancelled", "done"):
            for target in ORDER_TRANSITIONS:
                self.assertFalse(can_transition(ORDER_TRANSITIONS, final, target), f"{final}->{target}")

    def test_every_active_status_can_be_cancelled(self):
        for s in ORDER_ACTIVE:
            self.assertTrue(can_transition(ORDER_TRANSITIONS, s, "cancelled"), s)

    def test_actor_permissions(self):
        self.assertTrue(order_actor_may_set("pharmacy", "accepted"))
        self.assertFalse(order_actor_may_set("patient", "accepted"))        # bemor o'z buyurtmasini o'zi qabul qila olmaydi
        self.assertTrue(order_actor_may_set("patient", "cancelled"))
        self.assertTrue(order_actor_may_set("courier", "delivered"))
        self.assertFalse(order_actor_may_set("courier", "accepted"))
        self.assertFalse(order_actor_may_set("courier", "cancelled"))
        self.assertFalse(order_actor_may_set("stranger", "cancelled"))

    def test_patient_cancel_window(self):
        self.assertEqual(PATIENT_CANCELLABLE_ORDER, ("new", "accepted"))

    def test_appointment_in_progress(self):
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "confirmed", "in_progress"))
        self.assertTrue(can_transition(APPOINTMENT_TRANSITIONS, "in_progress", "done"))
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "in_progress", "cancelled"))
        self.assertFalse(can_transition(APPOINTMENT_TRANSITIONS, "pending", "in_progress"))     # avval tasdiqlanadi
        self.assertTrue(actor_may_set("doctor", "in_progress"))
        self.assertFalse(actor_may_set("patient", "in_progress"))


if __name__ == "__main__":
    unittest.main()
