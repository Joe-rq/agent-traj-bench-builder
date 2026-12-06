import unittest

from duration_cli.parser import parse_duration


class TestDuration(unittest.TestCase):
    def test_single_unit(self):
        self.assertEqual(parse_duration("2h"), 7200)
        self.assertEqual(parse_duration("30m"), 1800)
        self.assertEqual(parse_duration("45s"), 45)

    def test_multi_unit(self):
        self.assertEqual(parse_duration("1h30m"), 5400)
        self.assertEqual(parse_duration("2h15m30s"), 8130)


if __name__ == "__main__":
    unittest.main()
