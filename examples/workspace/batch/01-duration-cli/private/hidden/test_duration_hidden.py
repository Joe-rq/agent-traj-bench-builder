import unittest

from duration_cli.parser import parse_duration


class TestDurationHidden(unittest.TestCase):
    def test_multi_unit(self):
        try:
            self.assertEqual(parse_duration("1h30m"), 5400)
            self.assertEqual(parse_duration("2h15m30s"), 8130)
        except ValueError as exc:
            self.fail(f"multi-unit duration was rejected: {exc}")

    def test_single_unit_still_works(self):
        self.assertEqual(parse_duration("2h"), 7200)
        self.assertEqual(parse_duration("30m"), 1800)

    def test_invalid_still_rejected(self):
        for bad in ("", "1x", "-1h"):
            with self.assertRaises(ValueError):
                parse_duration(bad)


if __name__ == "__main__":
    unittest.main()
