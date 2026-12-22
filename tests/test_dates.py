import unittest
from jftc_shinketsu_db.dates import parse_wareki_to_iso


class TestWarekiDates(unittest.TestCase):
    def test_standard_eras(self):
        self.assertEqual(parse_wareki_to_iso("令和08年06月25日"), "2026-06-25")
        self.assertEqual(parse_wareki_to_iso("令和4年3月3日"), "2022-03-03")
        self.assertEqual(parse_wareki_to_iso("令和元年12月19日"), "2019-12-19")
        self.assertEqual(parse_wareki_to_iso("平成06年07月28日"), "1994-07-28")
        self.assertEqual(parse_wareki_to_iso("平成元年5月1日"), "1989-05-01")
        self.assertEqual(parse_wareki_to_iso("昭和59年4月20日"), "1984-04-20")
        self.assertEqual(parse_wareki_to_iso("昭和22年12月22日"), "1947-12-22")

    def test_fullwidth_digits_and_spaces(self):
        self.assertEqual(parse_wareki_to_iso("令和 ８年 ４月 ２２日"), "2026-04-22")

    def test_invalid_or_partial_returns_none(self):
        self.assertIsNone(parse_wareki_to_iso(None))
        self.assertIsNone(parse_wareki_to_iso(""))
        self.assertIsNone(parse_wareki_to_iso("令和8年2月30日"))
        self.assertIsNone(parse_wareki_to_iso("令和0年1月1日"))
        self.assertIsNone(parse_wareki_to_iso("令和8年6月"))
        self.assertIsNone(parse_wareki_to_iso("不明"))


if __name__ == "__main__":
    unittest.main()
