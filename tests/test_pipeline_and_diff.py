import gzip
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from jftc_shinketsu_db import __version__
from jftc_shinketsu_db.builder import build_parsed_database, generate_selected_csv
from jftc_shinketsu_db.diff_audit import diff_list_runs, write_diff_reports
from jftc_shinketsu_db.list_parser import parse_list_page
from jftc_shinketsu_db.public_export import PUBLIC_SOURCE_LICENSE_NOTE, export_public_dataset
from jftc_shinketsu_db.raw_db import RawArchiveDB

FIXTURES = Path(__file__).parent / "fixtures"


class TestPipelineAndDiff(unittest.TestCase):
    def _populate_sample_raw_db(self, raw_db_path: Path) -> str:
        db = RawArchiveDB(raw_db_path)
        db.init_schema()
        run_id = "20261222T030000Z_list_probe"
        db.start_run(
            run_id=run_id,
            mode="list_probe",
            started_at_utc="2026-12-22T03:00:00Z",
            user_agent="test-agent",
            interval_min_sec=2.5,
            interval_max_sec=4.0,
            target_scope='{"fixtures": true}',
        )
        raw_bytes = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
        parsed = parse_list_page(raw_bytes)
        db.store_search_page(
            run_id=run_id,
            query_key="search_type=2",
            page_no=1,
            per_page=parsed.per_page,
            request_method="POST",
            request_url="https://snk.jftc.go.jp/DC004",
            request_body_json=json.dumps({"query_key": "search_type=2"}),
            http_status=200,
            fetched_at_utc="2026-12-22T03:01:00Z",
            parsed_page=parsed,
            raw_bytes=raw_bytes,
            content_type="text/html; charset=UTF-8",
        )
        detail_bytes = (FIXTURES / "synthetic_dc005_detail.html").read_bytes()
        db.store_detail_fetch(
            run_id=run_id,
            document_key="A060728S59J01000001_",
            request_url="https://snk.jftc.go.jp/DC005/A060728S59J01000001_",
            final_url="https://snk.jftc.go.jp/DC005/A060728S59J01000001_",
            http_status=200,
            is_redirected_to_list=False,
            fetched_at_utc="2026-12-22T03:02:00Z",
            raw_bytes=detail_bytes,
            content_type="text/html; charset=UTF-8",
        )
        db.finish_run(run_id, status="completed", finished_at_utc="2026-12-22T03:03:00Z")
        db.close()
        return run_id

    def test_end_to_end_deterministic_build_anomalies_and_public_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db_path = t / "snk-raw.sqlite3"
            run_id = self._populate_sample_raw_db(raw_db_path)

            db = RawArchiveDB(raw_db_path)
            before_cnt = db.conn.execute("SELECT COUNT(*) FROM raw_payloads").fetchone()[0]
            same_bytes = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
            db.store_raw_payload(same_bytes, "text/html; charset=UTF-8", "2026-12-22T03:05:00Z")
            after_cnt = db.conn.execute("SELECT COUNT(*) FROM raw_payloads").fetchone()[0]
            self.assertEqual(before_cnt, after_cnt)
            self.assertEqual(db.get_fetched_page_numbers(run_id, "search_type=2"), {1})
            db.close()

            selected_csv = t / "selected.csv"
            generate_selected_csv(raw_db_path, run_id, selected_csv, selection_reason="test_run")

            out1 = t / "out1"
            out2 = t / "out2"
            out1.mkdir()
            out2.mkdir()
            parsed1 = out1 / "snk-parsed.sqlite3"
            parsed2 = out2 / "snk-parsed.sqlite3"
            build_parsed_database(raw_db_path, selected_csv, parsed1, built_at_utc="2026-12-22T04:00:00Z")
            build_parsed_database(raw_db_path, selected_csv, parsed2, built_at_utc="2026-12-22T04:00:00Z")

            pub1 = out1 / "jftc-shinketsu-public.json.gz"
            pub2 = out2 / "jftc-shinketsu-public.json.gz"
            m1 = export_public_dataset(parsed1, pub1, exported_at_utc="2026-12-22T04:00:00Z")
            m2 = export_public_dataset(parsed2, pub2, exported_at_utc="2026-12-22T04:00:00Z")

            self.assertEqual(pub1.read_bytes(), pub2.read_bytes())
            self.assertEqual(m1["payload"]["sha256"], m2["payload"]["sha256"])
            self.assertEqual(m1["payload"]["json_sha256"], m2["payload"]["json_sha256"])
            self.assertEqual(
                m1["payload"]["json_sha256"],
                hashlib.sha256(gzip.decompress(pub1.read_bytes())).hexdigest(),
            )

            conn = sqlite3.connect(parsed1)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 10)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM document_detail_bodies").fetchone()[0], 1)
            pv = conn.execute("SELECT value FROM build_metadata WHERE key = 'parser_version'").fetchone()[0]
            self.assertEqual(pv, "2.0.0")
            self.assertEqual(__version__, "2.0.0")

            anomalies = set(conn.execute("SELECT document_key, anomaly_code FROM document_anomalies").fetchall())
            self.assertIn(("A101010S60J02000011Z", "suspected_test_data"), anomalies)
            self.assertIn(("H101010S60J02000011Z", "suspected_test_data"), anomalies)
            self.assertIn(("A060728S59J01000001_", "duplicate_a_h_pair"), anomalies)
            self.assertIn(("H060728S59J01000001_", "duplicate_a_h_pair"), anomalies)
            self.assertIn(("R020326H30G01000004K", "category_court_mismatch"), anomalies)
            conn.close()

            # 10 source docs; 2 A/H pairs have neither side detail body -> merged (2);
            # A060728/H060728 has body on A only -> NOT merged -> 8 exported docs
            payload = json.loads(gzip.decompress(pub1.read_bytes()).decode("utf-8"))
            self.assertEqual(payload["source"]["terms_url"], "https://www.jftc.go.jp/kiyaku/")
            self.assertEqual(payload["source"]["license_note"], PUBLIC_SOURCE_LICENSE_NOTE)
            self.assertNotIn("照会中", payload["source"]["license_note"])
            self.assertEqual(len(payload["documents"]), 8)
            by_key = {d["document_key"]: d for d in payload["documents"]}
            self.assertIn("架空事業者4名", by_key["R080625R08J03000001K"]["disposition_summary_raw"])
            self.assertIn("架空市が発注する土木工事", by_key["R080625R08J03000001K"]["case_summary_raw"])
            self.assertIn("平成25年7月3日", by_key["R050410R04G01000003_"]["related_remarks_raw"])
            self.assertEqual(by_key["A060728S59J01000001_"]["decision_subtype_raw"], "審判審決")
            self.assertTrue(by_key["A060728S59J01000001_"]["has_detail_body"])
            self.assertFalse(by_key["H060728S59J01000001_"]["has_detail_body"])
            self.assertEqual(payload["public_export_summary"]["documents_with_detail_body_count"], 1)
            self.assertNotIn("body_text_raw", by_key["A060728S59J01000001_"])
            self.assertNotIn("SYNTHETIC_PRIVATE_BODY_ONLY_MARKER", json.dumps(payload, ensure_ascii=False))

    def test_list_run_diff_detection_and_report_and_strict_run_id_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db_path = t / "snk-raw.sqlite3"
            db = RawArchiveDB(raw_db_path)
            db.init_schema()
            raw_list = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
            parsed_list = parse_list_page(raw_list)

            for rid in ["run_prev", "run_same", "run_next"]:
                db.start_run(rid, "list_full", "2026-12-22T00:00:00Z", "ua", 2.5, 4.0, "{}")
                db.store_search_page(rid, "search_type=2", 1, 10, "POST", "https://snk.jftc.go.jp/DC004", "{}", 200, "2026-12-22T00:00:00Z", parsed_list, raw_list, "text/html")
                db.finish_run(rid, "completed", "2026-12-22T00:05:00Z", "complete")

            db.start_run("run_incomplete", "list_full", "2026-12-22T00:00:00Z", "ua", 2.5, 4.0, "{}")

            db.conn.execute("DELETE FROM search_index_rows WHERE run_id = 'run_next' AND row_position = 1")
            db.conn.execute("UPDATE search_index_rows SET row_text_sha256 = 'deadbeef' WHERE run_id = 'run_next' AND row_position = 2")
            db.conn.execute(
                "INSERT INTO search_index_rows ("
                "run_id, query_key, page_no, row_position, display_ordinal, "
                "document_key, detail_url_raw, case_title_raw, category_raw, category_css_class, "
                "issuing_body_raw, case_number_raw, disposition_date_raw, applied_provisions_raw, "
                "pdf_url_raw, pdf_size_raw, disposition_summary_raw, case_summary_raw, "
                "related_remarks_raw, row_text_sha256"
                ") VALUES ("
                "'run_next', 'search_type=2', 1, 11, 11, "
                "'R081201R08J11000099K', 'https://snk.jftc.go.jp/DC005/R081201R08J11000099K', "
                "'新規追加事件', '排除措置命令', 'c_sochi', '', '令和08年(措)第99号', "
                "'令和08年12月01日', '3条後段', NULL, NULL, '概要', '事案', NULL, 'newhash')"
            )
            db.conn.commit()
            db.close()

            with self.assertRaises(ValueError):
                diff_list_runs(raw_db_path, "no_such_run", "run_next")
            with self.assertRaises(ValueError):
                diff_list_runs(raw_db_path, "run_prev", "run_incomplete")
            with self.assertRaises(ValueError):
                generate_selected_csv(raw_db_path, "no_such_run", t / "s1.csv")
            with self.assertRaises(ValueError):
                generate_selected_csv(raw_db_path, "run_incomplete", t / "s2.csv")

            same_diff = diff_list_runs(raw_db_path, "run_prev", "run_same")
            self.assertEqual(same_diff.added_document_keys, [])
            self.assertEqual(same_diff.removed_document_keys, [])
            self.assertEqual(same_diff.changed_document_keys, [])

            next_diff = diff_list_runs(raw_db_path, "run_prev", "run_next")
            self.assertEqual(next_diff.added_document_keys, ["R081201R08J11000099K"])
            self.assertEqual(next_diff.removed_document_keys, ["R080625R08J03000001K"])
            self.assertEqual(next_diff.changed_document_keys, ["R080625R08J11000002K"])

            diff_dir = t / "diff_out"
            write_diff_reports(next_diff, diff_dir)
            self.assertTrue((diff_dir / "diff_summary.json").exists())
            self.assertTrue((diff_dir / "removed_review_queue.csv").exists())
            q_text = (diff_dir / "removed_review_queue.csv").read_text(encoding="utf-8")
            self.assertTrue(q_text.startswith("document_key,prev_run_id,"))
            self.assertIn("R080625R08J03000001K", q_text)

    def test_build_failure_leaves_no_output_db_file_and_rejects_inconsistent_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db_path = t / "snk-raw.sqlite3"
            run_id = self._populate_sample_raw_db(raw_db_path)

            missing_selected = t / "does_not_exist.csv"
            out_db = t / "snk-parsed.sqlite3"
            with self.assertRaises(FileNotFoundError):
                build_parsed_database(raw_db_path, missing_selected, out_db)
            self.assertFalse(out_db.exists())
            self.assertEqual([p.name for p in t.iterdir() if ".tmp." in p.name], [])

            sel_csv = t / "bad_selected.csv"
            generate_selected_csv(raw_db_path, run_id, sel_csv)
            lines = sel_csv.read_text(encoding="utf-8").splitlines()
            bad_lines = [lines[0]]
            for ln in lines[1:]:
                cols = ln.split(",")
                if cols[0] == "A060728S59J01000001_":
                    cols[8] = ""
                bad_lines.append(",".join(cols))
            sel_csv.write_text("\n".join(bad_lines) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_parsed_database(raw_db_path, sel_csv, t / "bad_out.sqlite3")
            self.assertFalse((t / "bad_out.sqlite3").exists())

    def test_readonly_open_never_creates_empty_sqlite_on_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            missing_raw = t / "nonexistent/raw.sqlite3"
            missing_parsed = t / "nonexistent/parsed.sqlite3"
            with self.assertRaises(FileNotFoundError):
                RawArchiveDB(missing_raw, read_only=True)
            self.assertFalse(missing_raw.exists())
            self.assertFalse(missing_raw.parent.exists())

            with self.assertRaises(FileNotFoundError):
                diff_list_runs(missing_raw, "r1", "r2")
            self.assertFalse(missing_raw.exists())

            with self.assertRaises(FileNotFoundError):
                export_public_dataset(missing_parsed, t / "out.json.gz")
            self.assertFalse(missing_parsed.exists())


if __name__ == "__main__":
    unittest.main()
