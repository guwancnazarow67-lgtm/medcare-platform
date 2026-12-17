"""Qabul oraliqlari va slotlar (sof mantiq testi — database kerak emas)."""
import unittest
from datetime import date, datetime, time

from app.core.intervals import (clamp_step, overlaps, interval, generate_slots,
                                find_overlapping_windows, fits_in_windows)

D = date(2030, 1, 7)


def dt(h, m=0):
    return datetime.combine(D, time(h, m))


class OverlapTests(unittest.TestCase):
    def test_partial_overlap_is_detected(self):
        # 10:00-10:30 va 10:15-10:45 ustma-ust tushadi (talabdagi asosiy misol)
        self.assertTrue(overlaps(dt(10, 0), dt(10, 30), dt(10, 15), dt(10, 45)))

    def test_touching_intervals_do_not_overlap(self):
        self.assertFalse(overlaps(dt(10, 0), dt(10, 30), dt(10, 30), dt(11, 0)))
        self.assertFalse(overlaps(dt(10, 30), dt(11, 0), dt(10, 0), dt(10, 30)))

    def test_containment_and_equality(self):
        self.assertTrue(overlaps(dt(10, 0), dt(11, 0), dt(10, 15), dt(10, 30)))
        self.assertTrue(overlaps(dt(10, 0), dt(10, 30), dt(10, 0), dt(10, 30)))

    def test_far_apart(self):
        self.assertFalse(overlaps(dt(9, 0), dt(9, 30), dt(15, 0), dt(15, 30)))


class SlotTests(unittest.TestCase):
    def test_basic_grid(self):
        slots = generate_slots(D, [(time(9), time(11))], 30)
        self.assertEqual(slots, [time(9, 0), time(9, 30), time(10, 0), time(10, 30)])

    def test_last_slot_must_fit_before_end(self):
        self.assertEqual(generate_slots(D, [(time(9), time(9, 45))], 30), [time(9, 0)])

    def test_busy_removes_overlapping_slots(self):
        busy = [(dt(10, 0), dt(10, 30))]
        slots = generate_slots(D, [(time(9), time(12))], 30, busy=busy)
        self.assertNotIn(time(10, 0), slots)
        self.assertIn(time(9, 30), slots)
        self.assertIn(time(10, 30), slots)

    def test_off_grid_busy_blocks_both_neighbours(self):
        # 10:15-10:45 band bo'lsa, 10:00 va 10:30 slotlari ikkalasi ham to'qnashadi
        busy = [(dt(10, 15), dt(10, 45))]
        slots = generate_slots(D, [(time(9), time(12))], 30, busy=busy)
        self.assertNotIn(time(10, 0), slots)
        self.assertNotIn(time(10, 30), slots)
        self.assertIn(time(9, 30), slots)
        self.assertIn(time(11, 0), slots)

    def test_past_slots_removed(self):
        slots = generate_slots(D, [(time(9), time(12))], 30, now=dt(10, 0))
        self.assertEqual(slots[0], time(10, 30))      # 10:00 ning o'zi ham o'tgan hisoblanadi

    def test_multiple_windows(self):
        slots = generate_slots(D, [(time(9), time(10)), (time(14), time(15))], 30)
        self.assertEqual(slots, [time(9), time(9, 30), time(14), time(14, 30)])

    def test_bad_step_does_not_loop_forever(self):
        for bad in (0, -30, None, "abc"):
            self.assertTrue(len(generate_slots(D, [(time(9), time(10))], bad)) > 0)

    def test_clamp_step(self):
        self.assertEqual(clamp_step(None), 30)
        self.assertEqual(clamp_step(1), 5)
        self.assertEqual(clamp_step(9999), 240)
        self.assertEqual(clamp_step("45"), 45)


class WindowTests(unittest.TestCase):
    def test_overlapping_windows_found(self):
        self.assertIsNotNone(find_overlapping_windows([(time(9), time(13)), (time(12), time(16))]))

    def test_adjacent_windows_ok(self):
        self.assertIsNone(find_overlapping_windows([(time(9), time(13)), (time(13), time(17))]))

    def test_fits_in_windows(self):
        w = [(time(9), time(13)), (time(14), time(17))]
        self.assertTrue(fits_in_windows(D, time(9), 30, w))
        self.assertTrue(fits_in_windows(D, time(12, 30), 30, w))
        self.assertFalse(fits_in_windows(D, time(12, 45), 30, w))     # tushlik tanaffusiga chiqib ketadi
        self.assertFalse(fits_in_windows(D, time(13, 0), 30, w))
        self.assertFalse(fits_in_windows(D, time(8, 30), 30, w))

    def test_interval_helper(self):
        s, e = interval(D, time(10, 0), 45)
        self.assertEqual((s, e), (dt(10, 0), dt(10, 45)))


if __name__ == "__main__":
    unittest.main()
