"""Smart navbat sof mantiqi: taklif nomzodlari, ko'chirish rejasi (swap/cascade), shoshilinch bemor, so'rov oynalari."""
import unittest
from datetime import datetime, time, timedelta

from app.core.queue import (Slot, can_offer, offer_expiry, eligible_candidates, plan_accept, plan_urgent_front,
                            round_up_5, next_prompt, confirmation_deadline)

D = datetime(2030, 1, 7)
WINDOWS = [(time(9), time(13)), (time(14), time(18))]


def at(h, m=0):
    return D.replace(hour=h, minute=m)


def S(i, h, m=0, minutes=30, status="confirmed", urgent=False):
    return Slot(i, at(h, m), minutes, status, urgent)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        # A=1 (14:00) kelmaydi. Keyingilar: B=2 (14:30), C=3 (15:00), D=4 (15:30)
        self.slots = [S(1, 14), S(2, 14, 30), S(3, 15), S(4, 15, 30), S(5, 11)]     # 5 — ertaroqgi bemor

    def test_only_later_same_day_patients_in_time_order(self):
        c = eligible_candidates(self.slots, at(14), origin_id=1, now=at(13, 30), max_n=5)
        self.assertEqual([s.id for s in c], [2, 3, 4])                  # 11:00 dagi (5) taklif olmaydi

    def test_origin_excluded_and_max_n_applied(self):
        c = eligible_candidates(self.slots, at(14), 1, at(13, 30), max_n=2)
        self.assertEqual([s.id for s in c], [2, 3])

    def test_urgent_cancelled_started_done_not_candidates(self):
        slots = [S(1, 14), S(2, 14, 30, urgent=True), S(3, 15, status="cancelled"), S(4, 15, 30, status="in_progress"),
                 S(5, 16, status="done"), S(6, 16, 30, status="pending")]
        c = eligible_candidates(slots, at(14), 1, at(13, 30), 5)
        self.assertEqual([s.id for s in c], [6])

    def test_excluded_ids_and_other_days(self):
        other_day = Slot(9, at(15) + timedelta(days=1), 30, "confirmed")
        c = eligible_candidates(self.slots + [other_day], at(14), 1, at(13, 30), 5, exclude_ids=(2,))
        self.assertEqual([s.id for s in c], [3, 4])

    def test_past_appointments_not_candidates(self):
        c = eligible_candidates(self.slots, at(14), 1, now=at(15, 10), max_n=5)       # 14:30 va 15:00 allaqachon o'tgan
        self.assertEqual([s.id for s in c], [4])

    def test_offer_timing(self):
        self.assertTrue(can_offer(at(14), at(13, 40), 3))
        self.assertFalse(can_offer(at(14), at(13, 58), 3))
        self.assertEqual(offer_expiry(at(13, 40), 120, at(14)), at(13, 42))             # 2 daqiqa
        self.assertEqual(offer_expiry(at(13, 59), 120, at(14)), at(14))                 # bo'shagan vaqtdan keyinga cho'zilmaydi


class PlanAcceptTests(unittest.TestCase):
    def test_document_example_swap(self):
        """A=14:00 kelishini tasdiqlamadi, B=14:30. B rozi bo'ladi -> B 14:00 ga, A esa 14:30 ga (hech kim yo'qolmaydi)."""
        slots = [S(1, 14), S(2, 14, 30), S(3, 15)]
        plan = plan_accept(slots, origin_id=1, target_id=2, slot_start=at(14), windows=WINDOWS, swap=True)
        self.assertTrue(plan.ok, plan.reason)
        self.assertEqual(dict(plan.moves), {2: at(14), 1: at(14, 30)})
        self.assertIsNone(plan.freed)                      # swap bo'lsa vaqt bo'shamaydi -> cascade yo'q

    def test_non_swap_frees_targets_old_slot_for_cascade(self):
        slots = [S(2, 14, 30), S(3, 15)]                   # A bekor qilingan -> slotlarda yo'q
        plan = plan_accept(slots, 1, 2, at(14), WINDOWS, swap=False)
        self.assertTrue(plan.ok, plan.reason)
        self.assertEqual(plan.moves, ((2, at(14)),))
        self.assertEqual(plan.freed, (at(14, 30), 30))

    def test_swap_requires_origin_unchanged(self):
        slots = [S(1, 14), S(2, 14, 30)]
        self.assertEqual(plan_accept(slots, 1, 2, at(13, 30), WINDOWS, True).reason, "origin_changed")   # origin 14:00 da, taklif 13:30 uchun edi
        self.assertEqual(plan_accept([S(2, 14, 30)], 1, 2, at(14), WINDOWS, True).reason, "origin_changed")
        self.assertEqual(plan_accept([S(1, 14, status="cancelled"), S(2, 14, 30)], 99, 2, at(14), WINDOWS, True).reason, "origin_changed")

    def test_non_swap_rejects_if_origin_still_active(self):
        slots = [S(1, 14), S(2, 14, 30)]
        self.assertEqual(plan_accept(slots, 1, 2, at(14), WINDOWS, False).reason, "origin_not_released")

    def test_non_swap_allows_origin_that_moved_elsewhere(self):
        """Cascade: origin (oldin ko'chgan bemor) endi boshqa vaqtda; bo'shagan vaqtni u egallab turmaydi."""
        slots = [S(1, 14), S(2, 15), S(3, 15, 30)]          # 1 — 14:00 ga ko'chgan, 14:30 bo'sh, 2 va 3 keyingilar
        plan = plan_accept(slots, 1, 2, at(14, 30), WINDOWS, swap=False)
        self.assertTrue(plan.ok, plan.reason)
        self.assertEqual(plan.moves, ((2, at(14, 30)),))

    def test_target_must_still_be_active_and_later(self):
        self.assertEqual(plan_accept([S(1, 14), S(2, 14, 30, status="cancelled")], 1, 2, at(14), WINDOWS, True).reason, "target_inactive")
        self.assertEqual(plan_accept([S(1, 14), S(2, 14, 30, status="in_progress")], 1, 2, at(14), WINDOWS, True).reason, "target_inactive")
        self.assertEqual(plan_accept([S(1, 14), S(2, 14, 30, urgent=True)], 1, 2, at(14), WINDOWS, True).reason, "target_inactive")
        self.assertEqual(plan_accept([S(1, 14, 30), S(2, 14)], 1, 2, at(14, 30), WINDOWS, True).reason, "target_not_later")

    def test_slot_taken_by_someone_else_is_rejected(self):
        slots = [S(1, 14), S(2, 14, 30), S(8, 14, 0, status="confirmed", urgent=True)]
        plan = plan_accept(slots, 1, 2, at(14), WINDOWS, swap=True)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "slot_occupied")

    def test_swap_with_different_durations_validated(self):
        # A 30 daqiqa; B 60 daqiqa (14:30-15:30). B 14:00 ga o'tsa 14:00-15:00 bo'ladi: A 14:30-15:00 ga sig'maydi
        slots = [S(1, 14), S(2, 14, 30, minutes=60), S(3, 15, 30)]
        plan = plan_accept(slots, 1, 2, at(14), WINDOWS, swap=True)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "swap_conflict")

    def test_outside_schedule_rejected(self):
        slots = [S(1, 13), S(2, 14, 30)]                    # 13:00-14:00 tushlik tanaffusi
        plan = plan_accept(slots, 1, 2, at(13), WINDOWS, swap=True)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "outside_schedule")

    def test_no_overlap_after_applying_plan(self):
        slots = [S(1, 14), S(2, 14, 30), S(3, 15), S(4, 15, 30)]
        for swap, sl in ((True, slots), (False, slots[1:])):
            plan = plan_accept(sl, 1, 3, at(14), WINDOWS, swap)
            if not plan.ok:
                continue
            moved = dict(plan.moves)
            final = [(moved.get(s.id, s.start), (moved.get(s.id, s.start) + timedelta(minutes=s.minutes))) for s in sl]
            final.sort()
            for (a0, a1), (b0, b1) in zip(final, final[1:]):
                self.assertLessEqual(a1, b0, (swap, final))


class CascadeSimulation(unittest.TestCase):
    def test_cascade_when_origin_cancelled_moves_everyone_one_slot_earlier(self):
        """A (14:00) bekor qildi. B, C, D ketma-ket rozi bo'ladi: har safar bo'shagan vaqt keyingi bemorga taklif qilinadi."""
        times = {2: at(14, 30), 3: at(15), 4: at(15, 30)}
        freed = (at(14), 30)
        for target in (2, 3, 4):
            slots = [Slot(i, t, 30, "confirmed") for i, t in times.items()]
            plan = plan_accept(slots, 99, target, freed[0], WINDOWS, swap=False)      # 99 — bekor qilingan (slotlarda yo'q)
            self.assertTrue(plan.ok, (target, plan.reason))
            times.update(dict(plan.moves))
            freed = plan.freed
        self.assertEqual(times, {2: at(14), 3: at(14, 30), 4: at(15)})
        self.assertEqual(freed, (at(15, 30), 30))              # oxirgi vaqt bo'sh qoldi (undan keyin hech kim yo'q)


class UrgentTests(unittest.TestCase):
    NOW = at(10, 7)

    def test_no_shift_when_gap_available(self):
        slots = [S(1, 9, status="done"), S(2, 11, 30)]
        plan = plan_urgent_front(slots, self.NOW, 30, WINDOWS)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.start, at(10, 10))               # keyingi 5 daqiqalik chegara
        self.assertEqual(plan.shifts, ())

    def test_chain_shift_stops_at_first_gap(self):
        slots = [S(1, 10), S(2, 10, 30), S(3, 11), S(4, 12)]
        plan = plan_urgent_front(slots, self.NOW, 30, WINDOWS)
        self.assertTrue(plan.ok, plan.reason)
        self.assertEqual(plan.start, at(10, 10))
        moved = dict(plan.shifts)
        self.assertEqual(moved[1], at(10, 40))
        self.assertEqual(moved[2], at(11, 10))
        self.assertEqual(moved[3], at(11, 40))
        self.assertEqual(moved[4], at(12, 10))

    def test_after_in_progress_appointment(self):
        slots = [S(1, 10, status="in_progress"), S(2, 10, 30)]      # 10:00-10:30 davom etmoqda
        plan = plan_urgent_front(slots, self.NOW, 30, WINDOWS)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.start, at(10, 30))
        self.assertEqual(dict(plan.shifts), {2: at(11, 0)})

    def test_rejected_when_chain_does_not_fit_before_lunch_end(self):
        slots = [S(1, 12), S(2, 12, 30)]                             # 13:00 da ish oralig'i tugaydi
        plan = plan_urgent_front(slots, at(11, 58), 30, WINDOWS)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "no_room")

    def test_outside_working_hours_rejected(self):
        plan = plan_urgent_front([], at(13, 20), 30, WINDOWS)        # tushlik
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "outside_schedule")

    def test_other_urgent_patient_is_never_displaced(self):
        slots = [S(1, 10, 10, urgent=True)]
        plan = plan_urgent_front(slots, self.NOW, 30, WINDOWS)
        self.assertFalse(plan.ok)
        self.assertEqual(plan.reason, "urgent_conflict")

    def test_shifted_result_has_no_overlaps(self):
        slots = [S(1, 10, 30), S(2, 11), S(3, 11, 30), S(4, 12)]
        plan = plan_urgent_front(slots, at(10, 20), 30, WINDOWS)
        self.assertTrue(plan.ok, plan.reason)
        final = [(plan.start, plan.start + timedelta(minutes=30))]
        moved = dict(plan.shifts)
        for s in slots:
            st = moved.get(s.id, s.start)
            final.append((st, st + timedelta(minutes=s.minutes)))
        final.sort()
        for (a0, a1), (b0, b1) in zip(final, final[1:]):
            self.assertLessEqual(a1, b0, final)

    def test_round_up_5(self):
        self.assertEqual(round_up_5(at(10, 7)), at(10, 10))
        self.assertEqual(round_up_5(at(10, 10)), at(10, 10))
        self.assertEqual(round_up_5(at(10, 10).replace(second=1)), at(10, 15))
        self.assertEqual(round_up_5(at(10, 56)), at(11, 0))


class PromptWindowTests(unittest.TestCase):
    START = at(14)

    def prompt(self, minutes_left, **kw):
        base = dict(status="confirmed", confirmed=False, has_t30=False, has_t20=False, t30_response=None)
        base.update(kw)
        return next_prompt(self.START - timedelta(minutes=minutes_left), self.START, **base)

    def test_t30_window(self):
        self.assertEqual(self.prompt(30), "t30")
        self.assertEqual(self.prompt(25), "t30")
        self.assertEqual(self.prompt(20.5), "t30")
        self.assertIsNone(self.prompt(31))                      # hali erta
        self.assertIsNone(self.prompt(60))

    def test_t20_for_unanswered(self):
        self.assertEqual(self.prompt(20), "t20")                # t30 yuborilmagan (kech yozilgan) -> darhol 20 daqiqalik
        self.assertEqual(self.prompt(19, has_t30=True), "t20")  # t30 javobsiz qoldi
        self.assertEqual(self.prompt(5, has_t30=True), "t20")

    def test_no_t20_after_answer_or_confirmation(self):
        self.assertIsNone(self.prompt(19, has_t30=True, t30_response="yes"))
        self.assertIsNone(self.prompt(19, has_t30=True, confirmed=True))
        self.assertIsNone(self.prompt(10, has_t30=True, has_t20=True))        # takror yuborilmaydi (idempotent)

    def test_stale_prompts_are_not_sent_after_downtime(self):
        self.assertIsNone(self.prompt(-5))
        self.assertIsNone(self.prompt(0))
        self.assertEqual(self.prompt(10), "t20")                # 10 daqiqa qolganda: faqat 20 daqiqalik, 30 daqiqalik emas

    def test_inactive_appointments_get_nothing(self):
        for status in ("cancelled", "done", "in_progress"):
            self.assertIsNone(self.prompt(25, status=status), status)

    def test_deadline(self):
        self.assertEqual(confirmation_deadline(at(13, 40), 5), at(13, 45))


if __name__ == "__main__":
    unittest.main()
