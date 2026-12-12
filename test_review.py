import unittest
from review import combine, render


class ReviewTest(unittest.TestCase):
    def test_quality_overrides_ship(self):
        self.assertEqual(combine("BLOCK", "SHIP"), "BLOCK")

    def test_invalid_never_ships(self):
        for engineering in ("PASS", "BLOCK", "INVALID"):
            self.assertEqual(combine(engineering, "INVALID"), "INVALID")
        self.assertEqual(combine("INVALID", "SHIP"), "INVALID")

    def test_valid_results(self):
        for state in ("SHIP", "BLOCK", "HOLD"):
            self.assertEqual(combine("PASS", state), state)

    def test_unknown_is_not_a_pass(self):
        with self.assertRaises(ValueError):
            combine("UNKNOWN", "SHIP")

    def test_html_escaping(self):
        self.assertNotIn("</script><b>", render({"issue": "</script><b>"}))
