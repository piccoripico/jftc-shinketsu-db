import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jftc_shinketsu_db.list_parser import parse_list_page
from jftc_shinketsu_db.raw_db import RawArchiveDB

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


class TestCLIEndToEnd(unittest.TestCase):
    def _run_cli(self, module: str, args: list[str]) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}{os.pathsep}{REPO_ROOT}"
        return subprocess.run(
            [sys.executable, "-m", module, *args],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )

    def test_cli_generate_build_and_diff_and_unparseable_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db_path = t / "snk-raw.sqlite3"
            db = RawArchiveDB(raw_db_path)
            db.init_schema()

            raw_list = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
            bad_date_html = raw_list.replace("令和08年06月25日".encode("utf-8"), "令和08年02月30日".encode("utf-8"), 1)
            parsed_bad = parse_list_page(bad_date_html)

            for rid, html_b, parsed in [
                ("run_1", raw_list, parse_list_page(raw_list)),
                ("run_2", bad_date_html, parsed_bad),
            ]:
                db.start_run(rid, "list_probe", "2026-12-22T00:00:00Z", "ua", 2.5, 4.0, "{}")
                db.store_search_page(
                    rid, "search_type=2", 1, 10, "POST", "https://snk.jftc.go.jp/DC004",
                    "{}", 200, "2026-12-22T00:00:00Z", parsed, html_b, "text/html"
                )
                db.finish_run(rid, "completed", "2026-12-22T00:01:00Z")
            db.close()

            sel_csv = t / "selected.csv"
            r1 = self._run_cli("scripts.generate_selected", [
                "--raw-db", str(raw_db_path),
                "--run-id", "run_2",
                "--output", str(sel_csv),
                "--reason", "cli_test",
            ])
            self.assertEqual(r1.returncode, 0, r1.stderr)

            parsed_db = t / "snk-parsed.sqlite3"
            pub_gz = t / "out/jftc-shinketsu-public.json.gz"
            r2 = self._run_cli("scripts.build_parsed_db", [
                "--raw-db", str(raw_db_path),
                "--selected", str(sel_csv),
                "--output", str(parsed_db),
                "--built-at-utc", "2026-12-22T05:00:00Z",
                "--public-json", str(pub_gz),
            ])
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertTrue(pub_gz.exists())

            conn = sqlite3.connect(parsed_db)
            anomalies = set(conn.execute("SELECT document_key, anomaly_code FROM document_anomalies").fetchall())
            self.assertIn(("R080625R08J03000001K", "unparseable_disposition_date"), anomalies)
            iso_val = conn.execute(
                "SELECT disposition_date_iso FROM documents WHERE document_key = 'R080625R08J03000001K'"
            ).fetchone()[0]
            self.assertIsNone(iso_val)
            conn.close()

            diff_dir = t / "diff"
            r3 = self._run_cli("scripts.diff_runs", [
                "--raw-db", str(raw_db_path),
                "--prev-run", "run_1",
                "--curr-run", "run_2",
                "--output-dir", str(diff_dir),
            ])
            self.assertEqual(r3.returncode, 0, r3.stderr)
            diff_summary = json.loads((diff_dir / "diff_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(diff_summary["changed_document_keys"], ["R080625R08J03000001K"])
            self.assertEqual(diff_summary["added_count"], 0)
            self.assertEqual(diff_summary["removed_count"], 0)


if __name__ == "__main__":
    unittest.main()
