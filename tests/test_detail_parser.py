import unittest
from pathlib import Path
from jftc_shinketsu_db.detail_parser import DetailParseError, parse_detail_page

FIXTURES = Path(__file__).parent / "fixtures"


class TestDetailParser(unittest.TestCase):
    def test_parse_synthetic_detail_fixture(self):
        html_bytes = (FIXTURES / "synthetic_dc005_detail.html").read_bytes()
        parsed = parse_detail_page(html_bytes, expected_document_key="A060728S59J01000001_")
        self.assertEqual(parsed.detail_title_raw, "架空商事株式会社ほか2名に対する件")
        self.assertEqual(parsed.detail_applied_provisions_raw, "独禁法3条後段")
        self.assertEqual(parsed.detail_case_number_raw, "昭和59年（判）第1号")
        self.assertEqual(parsed.decision_subtype_raw, "審判審決")
        self.assertIn("SYNTHETIC_PRIVATE_BODY_ONLY_MARKER", parsed.body_text_raw)
        self.assertIn("\n", parsed.body_text_raw)
        self.assertEqual(len(parsed.body_sha256), 64)

    def test_fail_fast_on_list_redirect_html(self):
        list_bytes = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
        with self.assertRaises(DetailParseError):
            parse_detail_page(list_bytes, expected_document_key="Z999999Z99Z99999999Z")

    def test_fail_fast_on_empty_html(self):
        with self.assertRaises(DetailParseError):
            parse_detail_page(b"<html><body></body></html>", expected_document_key="X")


if __name__ == "__main__":
    unittest.main()
