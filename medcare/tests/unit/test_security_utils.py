import unittest
from app.core.security_utils import (safe_next, is_safe_link, password_error,
                                     csv_safe, like_escape, PHONE_RE)


class RedirectTests(unittest.TestCase):
    def test_safe_paths(self):
        for p in ("/", "/doctors", "/doctors/3?x=1", "/doctor-panel/"):
            self.assertEqual(safe_next(p), p, p)

    def test_unsafe_targets(self):
        for p in ("//evil.com", "/\\evil.com", "\\\\evil.com", "http://evil.com", "https://evil.com/x",
                  "javascript:alert(1)", "evil.com", "", None, " //evil.com", "/ok\r\nSet-Cookie: x=1", "/a\tb",
                  "///evil.com", "/" + "a" * 600, 123):
            self.assertIsNone(safe_next(p), repr(p))

    def test_links(self):
        self.assertTrue(is_safe_link("/doctors"))
        self.assertTrue(is_safe_link("https://example.com/promo"))
        for bad in ("javascript:alert(1)", "data:text/html,x", "//evil.com", "ftp://x.com", "", None, "https://", "http://a b.com"):
            self.assertFalse(is_safe_link(bad), repr(bad))


class PasswordTests(unittest.TestCase):
    def test_rejects_weak(self):
        for pw in ("", "abc", "short1", "onlyletters", "12345678", "qwerty123", "Password1"[:7], None):
            self.assertIsNotNone(password_error(pw), repr(pw))

    def test_accepts_good(self):
        for pw in ("Salomat2026", "tibbiyot-77", "Mening parolim 1"):
            self.assertIsNone(password_error(pw), pw)

    def test_too_long(self):
        self.assertIsNotNone(password_error("a1" * 100))


class CsvAndLikeTests(unittest.TestCase):
    def test_csv_injection(self):
        self.assertEqual(csv_safe("=HYPERLINK(\"http://x\")"), "'=HYPERLINK(\"http://x\")")
        self.assertEqual(csv_safe("+998901234567"), "'+998901234567")
        self.assertEqual(csv_safe("@cmd"), "'@cmd")
        self.assertEqual(csv_safe("Ali Valiyev"), "Ali Valiyev")
        self.assertEqual(csv_safe(15), 15)

    def test_like_escape(self):
        self.assertEqual(like_escape("100%_x\\"), "100\\%\\_x\\\\")


class PhoneTests(unittest.TestCase):
    def test_phone_pattern(self):
        for ok in ("+998 90 123 45 67", "901234567", "+998901234567", "90-123-45-67"):
            self.assertTrue(PHONE_RE.match(ok), ok)
        for bad in ("abc", "12", "++998901234567", "90 123 45 67 89 01 23 45 67 8"):
            self.assertFalse(PHONE_RE.match(bad), bad)


if __name__ == "__main__":
    unittest.main()
