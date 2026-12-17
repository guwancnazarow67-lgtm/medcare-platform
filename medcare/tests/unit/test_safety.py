import unittest
from app.core.safety import (detect_emergency, normalize, redact_pii, looks_like_dosage, guard_reply, DOSE_NOTE)
from app.core.chat import prepare_history


class EmergencyTests(unittest.TestCase):
    def test_medical_positive(self):
        cases = [
            "ko'krak og'rig'i bor", "Ko'kragim qattiq og'riyapti", "ko‘kragim og‘riyapti",      # ‘ apostrof
            "koʻkragim ogʻriyapti",                                                               # ʻ (U+02BB)
            "nafas ololmayapman", "nafasim qisilyapti", "nafas olish qiyin", "havo yetmayapti",
            "otam hushdan ketdi", "hushini yo'qotdi", "insult bo'ldi shekilli", "qon qusyapman",
            "qattiq qon ketyapti", "bola zaharlandi", "yuragim to'xtab qoldi", "yurak xuruji",
            "yuzi qiyshayib qoldi", "tutqanoq tutdi", "kuchli qon ketishi to'xtamayapti",
            "ko'p dori ichib yubordim", "боль в груди", "не могу дышать", "потерял сознание",
            "кўкрагим оғрияпти", "нафасим қисиляпти",
        ]
        for c in cases:
            self.assertEqual(detect_emergency(c), "medical", c)

    def test_self_harm(self):
        for c in ("o'zimni o'ldirmoqchiman", "o‘zimni o‘ldiraman", "yashagim kelmayapti", "intihor haqida o'ylayapman",
                  "хочу умереть", "o'lgim keldi"):
            self.assertEqual(detect_emergency(c), "self_harm", c)

    def test_normal_messages_not_flagged(self):
        for c in ("bosh og'riyapti", "tomog'im og'riyapti", "tishim og'riyapti", "isitmam bor", "qabulga qanday yozilaman?",
                  "paratsetamol narxi qancha", "ko'zim qichishyapti", "qorin og'riyapti", "", "salom", "yo'talim bor"):
            self.assertIsNone(detect_emergency(c), c)

    def test_normalize_apostrophes(self):
        self.assertEqual(normalize("Oʻzbek  Oʼzbek  O‘zbek"), "o'zbek o'zbek o'zbek")


class PiiTests(unittest.TestCase):
    def test_phone_email_card_passport(self):
        t = redact_pii("Telefonim +998 90 123 45 67, email ali@mail.uz, karta 8600 1234 5678 9012, pasport AA1234567")
        self.assertNotIn("123 45 67", t)
        self.assertNotIn("ali@mail.uz", t)
        self.assertNotIn("5678", t)
        self.assertNotIn("AA1234567", t)
        for token in ("[telefon]", "[email]", "[raqam]", "[pasport]"):
            self.assertIn(token, t)

    def test_plain_medical_text_untouched(self):
        s = "3 kundan beri isitmam 38.5, bosh og'riyapti"
        self.assertEqual(redact_pii(s), s)

    def test_nine_digit_local_phone(self):
        self.assertNotIn("901234567", redact_pii("raqamim 901234567"))


class DoseTests(unittest.TestCase):
    def test_dosage_detected(self):
        self.assertTrue(looks_like_dosage("Paratsetamol 500 mg ni kuniga 3 marta ichasiz"))
        self.assertIn(DOSE_NOTE.strip()[:10], guard_reply("Ibuprofen 200 mg kuniga 2 marta"))

    def test_normal_text_not_flagged(self):
        self.assertFalse(looks_like_dosage("Terapevt qabuliga yoziling, u sizni ko'rib chiqadi."))
        self.assertEqual(guard_reply("Terapevtga murojaat qiling."), "Terapevtga murojaat qiling.")


class HistoryTests(unittest.TestCase):
    def _hist(self, n_pairs):
        h = []
        for i in range(n_pairs):
            h += [{"role": "user", "content": f"savol {i}"}, {"role": "assistant", "content": f"javob {i}"}]
        h.append({"role": "user", "content": "oxirgi savol"})
        return h

    def test_never_starts_with_assistant(self):
        # Eski xato: 11 ta xabarning oxirgi 10 tasi 'assistant' bilan boshlanardi (API 400 xatosi)
        for pairs in range(0, 12):
            msgs = prepare_history(self._hist(pairs), max_messages=10)
            self.assertEqual(msgs[0]["role"], "user", pairs)
            self.assertEqual(msgs[-1]["content"], "oxirgi savol")

    def test_pii_removed_from_user_only(self):
        msgs = prepare_history([{"role": "user", "content": "raqamim +998901234567"}])
        self.assertNotIn("901234567", msgs[0]["content"])

    def test_invalid_entries_skipped(self):
        msgs = prepare_history([{"role": "system", "content": "x"}, {"role": "user", "content": "  "},
                                {"role": "user", "content": "salom"}])
        self.assertEqual(msgs, [{"role": "user", "content": "salom"}])


if __name__ == "__main__":
    unittest.main()
