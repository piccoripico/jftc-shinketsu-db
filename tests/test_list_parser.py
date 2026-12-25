import unittest
from pathlib import Path
from jftc_shinketsu_db.list_parser import (
    ParseError,
    is_valid_document_key,
    normalize_document_key,
    parse_list_page,
)

FIXTURES = Path(__file__).parent / "fixtures"


class TestListParser(unittest.TestCase):
    def test_parse_synthetic_list_fixture(self):
        html_bytes = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
        page = parse_list_page(html_bytes)
        self.assertEqual(page.total_hits_reported, 10)
        self.assertEqual(page.current_page_reported, 1)
        self.assertEqual(page.last_page_reported, 3)
        self.assertEqual(page.per_page, 10)
        self.assertEqual(len(page.rows), 10)

        r1 = page.rows[0]
        self.assertEqual(r1.display_ordinal, 1)
        self.assertEqual(r1.document_key, "R080625R08J03000001K")
        self.assertEqual(r1.detail_url_raw, "https://snk.jftc.go.jp/DC005/R080625R08J03000001K")
        self.assertEqual(r1.category_raw, "課徴金納付命令")
        self.assertEqual(r1.category_css_class, "c_kachokin")
        self.assertEqual(r1.issuing_body_raw, "")
        self.assertEqual(r1.issuing_body_kind, "jftc")
        self.assertEqual(r1.case_number_raw, "令和08年(納)第1号")
        self.assertEqual(r1.disposition_date_raw, "令和08年06月25日")
        self.assertEqual(r1.disposition_date_iso, "2026-06-25")
        self.assertEqual(r1.applied_provisions_raw, "7条の2第1項")
        self.assertEqual(len(r1.attachments), 1)
        self.assertEqual(r1.attachments[0].size_text_raw, "120.500 KB")
        self.assertIn("架空事業者4名", r1.disposition_summary_raw)
        self.assertIsNotNone(r1.case_summary_raw)
        self.assertIn("架空市が発注する土木工事", r1.case_summary_raw)
        self.assertIsNone(r1.related_remarks_raw)

        r3 = page.rows[2]
        self.assertEqual(r3.category_raw, "決定")
        self.assertEqual(r3.issuing_body_raw, "東京高等裁判所")
        self.assertEqual(r3.issuing_body_kind, "court")
        self.assertEqual(len(r3.attachments), 0)
        self.assertIn("\n", r3.disposition_summary_raw)
        self.assertIsNotNone(r3.related_remarks_raw)
        self.assertIn("平成25年7月3日", r3.related_remarks_raw)
        self.assertIn("\n", r3.related_remarks_raw)

        r5 = page.rows[4]
        self.assertEqual(r5.case_title_raw, "test01")
        self.assertEqual(r5.issuing_body_kind, "jftc")

    def test_document_key_percent_encoding_normalization_and_validation(self):
        self.assertTrue(is_valid_document_key("R011112R0%EF%BC%91G05000626K"))
        self.assertTrue(is_valid_document_key("S390116S38J02000020_"))
        self.assertFalse(is_valid_document_key("R011112R0%ef%bc%91G05000626K"))  # lowercase hex
        self.assertFalse(is_valid_document_key("R011112R0%25EF%25BC%2591G05000626K"))  # double-encoded
        self.assertFalse(is_valid_document_key("bad/key"))
        self.assertFalse(is_valid_document_key(""))

        self.assertEqual(
            normalize_document_key("R011112R0%ef%bc%91G05000626K"),
            "R011112R0%EF%BC%91G05000626K",
        )
        with self.assertRaises(ParseError):
            normalize_document_key("R011112R0%25EFG05000626K")
        with self.assertRaises(ParseError):
            normalize_document_key("bad-key!")

        # Lowercase percent-encoding in HTML onclick is normalized to uppercase in both key and detail_url_raw
        pct_card = (
            '<html><body>'
            '<p class="counts">検索結果：1件</p>'
            '<div class="sResBox"><div class="sResL_cont"><h3>'
            '<a class="subject" onclick="detail(\'https://snk.jftc.go.jp/DC005/R011112R0%ef%bc%91G05000626K\')">Title</a>'
            '<span>判決</span></h3></div><div class="sResR">'
            '<a class="detail" onclick="detail(\'https://snk.jftc.go.jp/DC005/R011112R0%EF%BC%91G05000626K\')">本文</a>'
            '</div></div></body></html>'
        ).encode("utf-8")
        page = parse_list_page(pct_card)
        self.assertEqual(page.rows[0].document_key, "R011112R0%EF%BC%91G05000626K")
        self.assertEqual(
            page.rows[0].detail_url_raw,
            "https://snk.jftc.go.jp/DC005/R011112R0%EF%BC%91G05000626K",
        )

    def test_parse_current_page_on_later_page_and_missing_current_fails(self):
        raw_html = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes().decode("utf-8")
        page2_html = raw_html.replace(
            '<li class="pagination__item--current">1</li>',
            '<li class="pagination__item--current">2</li>',
            1,
        ).encode("utf-8")
        page2 = parse_list_page(page2_html)
        self.assertEqual(page2.current_page_reported, 2)

        broken_pag = raw_html.replace("pagination__item--current", "pagination__item--broken").encode("utf-8")
        with self.assertRaises(ParseError):
            parse_list_page(broken_pag)

    def test_fail_fast_on_broken_html(self):
        with self.assertRaises(ParseError):
            parse_list_page(b"<html><body><p>no counts here</p></body></html>")

        with self.assertRaises(ParseError):
            parse_list_page('<html><body><p class="counts">検索結果：10件</p></body></html>'.encode("utf-8"))

        broken_card = (
            '<html><body>'
            '<p class="counts">検索結果：1件</p>'
            '<div class="sResBox"><div class="sResL_cont"><h3>'
            '<a class="subject" onclick="detail(\'https://snk.jftc.go.jp/DC005/ID_A\')">Title</a>'
            '<span>審決</span></h3></div><div class="sResR">'
            '<a class="detail" onclick="detail(\'https://snk.jftc.go.jp/DC005/ID_B\')">本文</a>'
            '</div></div></body></html>'
        ).encode("utf-8")
        with self.assertRaises(ParseError):
            parse_list_page(broken_card)


if __name__ == "__main__":
    unittest.main()
