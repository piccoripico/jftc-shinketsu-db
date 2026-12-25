import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from jftc_shinketsu_db.builder import build_parsed_database, generate_selected_csv
from jftc_shinketsu_db.list_parser import parse_list_page
from jftc_shinketsu_db.public_export import export_public_dataset
from jftc_shinketsu_db.raw_db import RawArchiveDB

FIXTURES = Path(__file__).parent / "fixtures"


class TestCorrectionsAndCanonicalExport(unittest.TestCase):
    def _build_fixture_parsed_db(self, tmp: Path, mismatch_ah_body: bool = False) -> Path:
        raw_db_path = tmp / "snk-raw.sqlite3"
        db = RawArchiveDB(raw_db_path)
        db.init_schema()
        list_rid = "20261222T043723Z_list_full"
        db.start_run(list_rid, "list_full", "2026-12-22T04:37:23Z", "ua", 2.5, 4.0, "{}")

        rb = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
        db.store_search_page(
            list_rid, "search_type=2;freeword=;par_page=50", 1, 10,
            "POST", "https://snk.jftc.go.jp/DC004", "{}",
            200, "2026-12-22T04:38:00Z", parse_list_page(rb), rb, "text/html; charset=UTF-8",
        )
        db.finish_run(list_rid, "completed", "2026-12-22T04:39:00Z", "complete")

        detail_rid = "20261222T064304Z_detail_stage_b"
        db.start_run(detail_rid, "detail_stage_b", "2026-12-22T06:43:04Z", "ua", 2.5, 4.0, "{}")
        detail_base = (FIXTURES / "synthetic_dc005_detail.html").read_bytes()

        for document_key in db.get_list_run_document_keys(list_rid):
            payload = detail_base
            if document_key == "R020326H30G01000004K":
                payload = detail_base.replace("<h3>審判審決</h3>".encode("utf-8"), "<h3>判決</h3>".encode("utf-8"), 1)
            if mismatch_ah_body and document_key == "H060728S59J01000001_":
                payload = detail_base.replace(
                    "SYNTHETIC_PRIVATE_BODY_ONLY_MARKER".encode("utf-8"),
                    "DIFFERENT_BODY_MARKER".encode("utf-8"),
                    1,
                )
            db.store_detail_fetch(
                detail_rid,
                document_key,
                f"https://snk.jftc.go.jp/DC005/{document_key}",
                f"https://snk.jftc.go.jp/DC005/{document_key}",
                200,
                False,
                "2026-12-22T06:44:00Z",
                payload,
                "text/html; charset=UTF-8",
            )
        db.finish_run(detail_rid, "completed", "2026-12-22T06:45:00Z", "complete")
        db.close()

        sel_csv = tmp / "selected.csv"
        generate_selected_csv(raw_db_path, list_rid, sel_csv, detail_run_id=detail_rid)
        parsed_db = tmp / "snk-parsed.sqlite3"
        build_parsed_database(raw_db_path, sel_csv, parsed_db, built_at_utc="2026-12-22T07:00:00Z")
        return parsed_db

    def test_canonical_export_excludes_test_merges_exact_ah_and_applies_corrections(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            parsed_db = self._build_fixture_parsed_db(t, mismatch_ah_body=False)

            corr_path = t / "corrections.json"
            corr_path.write_text(
                json.dumps(
                    {
                        "schema_version": 2,
                        "records": [
                            {
                                "document_key": "A101010S60J02000011Z",
                                "action": "exclude",
                                "correction_reason": "test_record_excluded",
                                "expected_before": {"case_title_raw": "test01", "applied_provisions_raw": "111"},
                                "evidence": "test",
                            },
                            {
                                "document_key": "H101010S60J02000011Z",
                                "action": "exclude",
                                "correction_reason": "test_record_excluded",
                                "expected_before": {"case_title_raw": "test01", "applied_provisions_raw": "111"},
                                "evidence": "test",
                            },
                            {
                                "document_key": "R020326H30G01000004K",
                                "action": "correct",
                                "correction_reason": "category_corrected_from_dc005",
                                "expected_before": {
                                    "category_raw": "審決",
                                    "issuing_body_raw": "東京地方裁判所民事第8部",
                                    "decision_subtype_raw": "判決",
                                },
                                "corrected": {
                                    "category": "判決",
                                    "issuing_body_kind": "court",
                                },
                                "evidence": "DC005 h3 is 判決",
                            },
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            pub_gz = t / "out/jftc-shinketsu-public.json.gz"
            manifest = export_public_dataset(
                parsed_db, pub_gz, exported_at_utc="2026-12-22T07:00:00Z", corrections_path=corr_path
            )
            # 10 source docs - 2 excluded test01 - 2 non-test exact A/H pairs = 6 canonical docs
            self.assertEqual(manifest["schema_version"], 4)
            self.assertEqual(manifest["document_count"], 6)
            json_bytes = gzip.decompress(pub_gz.read_bytes())
            self.assertEqual(manifest["payload"]["json_sha256"], hashlib.sha256(json_bytes).hexdigest())
            self.assertEqual(manifest["payload"]["sha256"], hashlib.sha256(pub_gz.read_bytes()).hexdigest())

            payload = json.loads(json_bytes.decode("utf-8"))
            self.assertEqual(payload["schema_version"], 4)
            summary = payload["public_export_summary"]
            self.assertEqual(summary["source_document_count"], 10)
            self.assertEqual(summary["excluded_document_count"], 2)
            self.assertEqual(summary["merged_exact_ah_duplicate_count"], 2)
            self.assertEqual(summary["exported_document_count"], 6)
            self.assertEqual(summary["corrected_document_count"], 1)
            self.assertEqual(
                summary["documents_with_pdf_count"],
                sum(1 for d in payload["documents"] if d["has_pdf"]),
            )
            self.assertEqual(summary["documents_with_detail_body_count"], 6)
            self.assertGreater(summary["law_catalog_count"], 0)
            self.assertGreater(summary["total_citation_count"], 0)

            by_key = {d["document_key"]: d for d in payload["documents"]}
            self.assertNotIn("A101010S60J02000011Z", by_key)
            self.assertNotIn("H101010S60J02000011Z", by_key)
            self.assertNotIn("A060728S59J01000001_", by_key)
            self.assertEqual(by_key["H060728S59J01000001_"]["alternate_document_keys"], ["A060728S59J01000001_"])
            self.assertTrue(by_key["R080625R08J03000001K"]["has_pdf"])
            self.assertFalse(by_key["R050410R04G01000003_"]["has_pdf"])
            self.assertTrue(by_key["R050410R04G01000003_"]["has_detail_body"])

            fixed = by_key["R020326H30G01000004K"]
            self.assertEqual(fixed["category_raw"], "審決")
            self.assertEqual(fixed["category"], "判決")
            self.assertEqual(fixed["issuing_body_kind"], "court")
            self.assertEqual(fixed["correction_reasons"], ["category_corrected_from_dc005"])

    def test_mismatched_ah_body_pair_is_not_merged(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            parsed_db = self._build_fixture_parsed_db(t, mismatch_ah_body=True)
            pub_gz = t / "out/jftc-shinketsu-public.json.gz"
            export_public_dataset(parsed_db, pub_gz, exported_at_utc="2026-12-22T07:00:00Z")
            payload = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            by_key = {d["document_key"]: d for d in payload["documents"]}
            self.assertIn("A060728S59J01000001_", by_key)
            self.assertIn("H060728S59J01000001_", by_key)
            self.assertEqual(by_key["H060728S59J01000001_"]["alternate_document_keys"], [])
            # Only the other 2 pairs (test01 + 051006) are merged
            self.assertEqual(payload["public_export_summary"]["merged_exact_ah_duplicate_count"], 2)

    def test_corrections_fail_fast_on_unused_rule_and_before_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            parsed_db = self._build_fixture_parsed_db(t, mismatch_ah_body=False)

            unused_corr = t / "unused.json"
            unused_corr.write_text(
                json.dumps(
                    {
                        "schema_version": 2,
                        "records": [
                            {
                                "document_key": "Z999999Z99Z99999999Z",
                                "action": "exclude",
                                "correction_reason": "test_record_excluded",
                                "expected_before": {"case_title_raw": "test01"},
                                "evidence": "nonexistent",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                export_public_dataset(parsed_db, t / "out1/pub.json.gz", corrections_path=unused_corr)

            bad_before = t / "bad_before.json"
            bad_before.write_text(
                json.dumps(
                    {
                        "schema_version": 2,
                        "records": [
                            {
                                "document_key": "R020326H30G01000004K",
                                "action": "correct",
                                "correction_reason": "category_corrected_from_dc005",
                                "expected_before": {"category_raw": "判決"},
                                "corrected": {"category": "決定"},
                                "evidence": "wrong before value",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                export_public_dataset(parsed_db, t / "out2/pub.json.gz", corrections_path=bad_before)

            # Old schema_version 1 with doc_id must be rejected (no backward compatibility)
            legacy_corr = t / "legacy_v1.json"
            legacy_corr.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "records": [
                            {
                                "doc_id": "A101010S60J02000011Z",
                                "action": "exclude",
                                "correction_reason": "test_record_excluded",
                                "expected_before": {"case_title_raw": "test01"},
                                "evidence": "legacy",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                export_public_dataset(parsed_db, t / "out3/pub.json.gz", corrections_path=legacy_corr)


if __name__ == "__main__":
    unittest.main()
