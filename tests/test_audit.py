import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jftc_shinketsu_db.audit import run_full_audit
from jftc_shinketsu_db.builder import build_parsed_database, generate_selected_csv
from jftc_shinketsu_db.list_parser import parse_list_page
from jftc_shinketsu_db.public_export import export_public_dataset
from jftc_shinketsu_db.raw_db import RawArchiveDB

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def _resign_public_json(pub_gz: Path, payload: dict) -> None:
    json_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    gz_bytes = gzip.compress(json_bytes, compresslevel=9, mtime=0)
    pub_gz.write_bytes(gz_bytes)
    mf = pub_gz.parent / "manifest.json"
    mdata = json.loads(mf.read_text(encoding="utf-8"))
    mdata["document_count"] = len(payload["documents"])
    mdata["payload"]["gzip_bytes"] = len(gz_bytes)
    mdata["payload"]["json_bytes"] = len(json_bytes)
    mdata["payload"]["sha256"] = hashlib.sha256(gz_bytes).hexdigest()
    mdata["payload"]["json_sha256"] = hashlib.sha256(json_bytes).hexdigest()
    mf.write_text(json.dumps(mdata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestFullAudit(unittest.TestCase):
    def _create_fixture_db(self, tmp: Path, include_all_details: bool = True, mismatch_ah_body: bool = False):
        raw_db_path = tmp / "snk-raw.sqlite3"
        db = RawArchiveDB(raw_db_path)
        db.init_schema()
        list_rid = "20261222T043723Z_list_full"
        db.start_run(list_rid, "list_full", "2026-12-22T04:37:23Z", "ua", 2.5, 4.0, "{}")

        raw_list = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
        parsed_list = parse_list_page(raw_list)
        db.store_search_page(
            list_rid, "search_type=2;freeword=;par_page=50", 1, 10,
            "POST", "https://snk.jftc.go.jp/DC004", "{}",
            200, "2026-12-22T04:38:00Z", parsed_list, raw_list, "text/html; charset=UTF-8",
        )
        db.finish_run(list_rid, "completed", "2026-12-22T04:39:00Z", "complete")

        detail_rid = "20261222T060000Z_detail_stage_b"
        db.start_run(detail_rid, "detail_stage_b", "2026-12-22T06:00:00Z", "ua", 2.5, 4.0, "{}")
        detail_base = (FIXTURES / "synthetic_dc005_detail.html").read_bytes()

        target_rows = parsed_list.rows if include_all_details else parsed_list.rows[:8]
        for row in target_rows:
            payload = detail_base
            if mismatch_ah_body and row.document_key == "H060728S59J01000001_":
                payload = detail_base.replace(
                    "SYNTHETIC_PRIVATE_BODY_ONLY_MARKER".encode("utf-8"),
                    "DIFFERENT_BODY_MARKER".encode("utf-8"),
                    1,
                )
            if row.document_key == "H051006S63K09000002_":
                payload = payload.replace(
                    "</body>".encode("utf-8"),
                    '<div class="dl_area"><a href="https://snk.jftc.go.jp/pdf/H051006S63K09000002_/extra_only_dc005.pdf">PDF</a></div></body>'.encode("utf-8"),
                    1,
                )
            db.store_detail_fetch(
                detail_rid,
                row.document_key,
                f"https://snk.jftc.go.jp/DC005/{row.document_key}",
                f"https://snk.jftc.go.jp/DC005/{row.document_key}",
                200,
                False,
                "2026-12-22T06:01:00Z",
                payload,
                "text/html; charset=UTF-8",
            )
        db.finish_run(detail_rid, "completed", "2026-12-22T06:05:00Z", "complete")
        db.close()

        sel_csv = tmp / "selected.csv"
        generate_selected_csv(raw_db_path, list_rid, sel_csv, selection_reason="audit_test")
        parsed_db = tmp / "snk-parsed.sqlite3"
        build_parsed_database(raw_db_path, sel_csv, parsed_db, built_at_utc="2026-12-22T06:10:00Z")
        pub_gz = tmp / "public/jftc-shinketsu-public.json.gz"
        export_public_dataset(parsed_db, pub_gz, exported_at_utc="2026-12-22T06:10:00Z")
        return raw_db_path, parsed_db, list_rid, detail_rid, pub_gz

    def test_full_audit_go_and_ah_dl_area_reporting(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(
                t, include_all_details=True, mismatch_ah_body=False
            )
            report = run_full_audit(
                raw_db_path=raw_db,
                parsed_db_path=parsed_db,
                list_run_id=list_rid,
                detail_run_id=detail_rid,
                public_json_gz=pub_gz,
            )
            self.assertEqual(report["status"], "GO")
            self.assertEqual(report["blocking_issues"], [])
            self.assertEqual(report["stage_a"]["page_count"], 1)
            self.assertEqual(report["stage_a"]["distinct_document_key_count"], 10)
            self.assertEqual(report["stage_b"]["missing_document_key_count"], 0)
            self.assertEqual(report["ah_pairs"]["total_pairs"], 3)
            self.assertEqual(report["ah_pairs"]["body_sha_exact_match"], 3)
            self.assertEqual(report["ah_pairs"]["body_sha_mismatch_pairs"], [])
            self.assertEqual(report["dc005_dl_area"]["dc005_only_link_doc_count"], 1)
            self.assertTrue(report["public_boundary"]["passed"])
            self.assertTrue(report["public_boundary"]["identifier_and_url_verified"])
            self.assertTrue(report["public_boundary"]["observability_flags_verified"])

            env = dict(os.environ)
            env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}{os.pathsep}{REPO_ROOT}"
            out_json = t / "audit.json"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "scripts.audit_full",
                    "--raw-db", str(raw_db),
                    "--parsed-db", str(parsed_db),
                    "--list-run-id", list_rid,
                    "--detail-run-id", detail_rid,
                    "--public-json", str(pub_gz),
                    "--output-json", str(out_json),
                ],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out_json.exists())
            loaded = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(loaded["status"], "GO")

    def test_full_audit_nogo_on_missing_details_and_body_mismatch_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(
                t, include_all_details=False, mismatch_ah_body=True
            )
            report = run_full_audit(
                raw_db_path=raw_db,
                parsed_db_path=parsed_db,
                list_run_id=list_rid,
                detail_run_id=detail_rid,
                public_json_gz=pub_gz,
            )
            self.assertEqual(report["status"], "NO-GO")
            self.assertEqual(report["stage_b"]["missing_document_key_count"], 2)
            self.assertEqual(len(report["ah_pairs"]["body_sha_mismatch_pairs"]), 1)
            self.assertEqual(
                report["ah_pairs"]["body_sha_mismatch_pairs"][0]["a_document_key"],
                "A060728S59J01000001_",
            )

            env = dict(os.environ)
            env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}{os.pathsep}{REPO_ROOT}"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "scripts.audit_full",
                    "--raw-db", str(raw_db),
                    "--parsed-db", str(parsed_db),
                    "--list-run-id", list_rid,
                    "--detail-run-id", detail_rid,
                ],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)

    def test_full_audit_nogo_on_public_body_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(
                t, include_all_details=True, mismatch_ah_body=False
            )
            data = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            data["documents"][0]["body_text_raw"] = "LEAKED FULL BODY"
            pub_gz.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"), mtime=0))

            report = run_full_audit(
                raw_db_path=raw_db,
                parsed_db_path=parsed_db,
                list_run_id=list_rid,
                detail_run_id=detail_rid,
                public_json_gz=pub_gz,
            )
            self.assertEqual(report["status"], "NO-GO")
            self.assertFalse(report["public_boundary"]["passed"])

    def test_full_audit_nogo_on_identifier_url_or_flag_tamper(self):
        # 1. Tamper detail_url (re-signed manifest) -> NO-GO
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(t)
            data = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            data["documents"][0]["detail_url"] = "https://snk.jftc.go.jp/DC005/WRONG_KEY"
            _resign_public_json(pub_gz, data)
            rep = run_full_audit(raw_db, parsed_db, list_rid, detail_rid, pub_gz)
            self.assertEqual(rep["status"], "NO-GO")
            self.assertFalse(rep["public_boundary"]["identifier_and_url_verified"])

        # 2. Tamper document_key with double-encoding %25 -> NO-GO
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(t)
            data = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            bad_key = "R011112R0%25EFG05000626K"
            data["documents"][0]["document_key"] = bad_key
            data["documents"][0]["detail_url"] = f"https://snk.jftc.go.jp/DC005/{bad_key}"
            _resign_public_json(pub_gz, data)
            rep = run_full_audit(raw_db, parsed_db, list_rid, detail_rid, pub_gz)
            self.assertEqual(rep["status"], "NO-GO")
            self.assertFalse(rep["public_boundary"]["identifier_and_url_verified"])

        # 3. Tamper has_pdf -> NO-GO
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(t)
            data = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            data["documents"][0]["has_pdf"] = not data["documents"][0]["has_pdf"]
            _resign_public_json(pub_gz, data)
            rep = run_full_audit(raw_db, parsed_db, list_rid, detail_rid, pub_gz)
            self.assertEqual(rep["status"], "NO-GO")
            self.assertFalse(rep["public_boundary"]["observability_flags_verified"])

        # 4. Tamper has_detail_body -> NO-GO
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(t)
            data = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            data["documents"][0]["has_detail_body"] = False
            _resign_public_json(pub_gz, data)
            rep = run_full_audit(raw_db, parsed_db, list_rid, detail_rid, pub_gz)
            self.assertEqual(rep["status"], "NO-GO")
            self.assertFalse(rep["public_boundary"]["observability_flags_verified"])

    def test_full_audit_nogo_on_manifest_tamper_and_readonly_missing_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db, parsed_db, list_rid, detail_rid, pub_gz = self._create_fixture_db(
                t, include_all_details=True, mismatch_ah_body=False
            )
            mf = pub_gz.parent / "manifest.json"
            mdata = json.loads(mf.read_text(encoding="utf-8"))
            mdata["payload"]["json_sha256"] = "0" * 64
            mf.write_text(json.dumps(mdata, ensure_ascii=False, indent=2), encoding="utf-8")

            report = run_full_audit(
                raw_db_path=raw_db,
                parsed_db_path=parsed_db,
                list_run_id=list_rid,
                detail_run_id=detail_rid,
                public_json_gz=pub_gz,
            )
            self.assertEqual(report["status"], "NO-GO")
            self.assertFalse(report["public_boundary"]["passed"])

            missing_db = t / "missing_dir/missing.sqlite3"
            with self.assertRaises(FileNotFoundError):
                run_full_audit(missing_db, parsed_db, list_rid)
            self.assertFalse(missing_db.exists())


if __name__ == "__main__":
    unittest.main()
