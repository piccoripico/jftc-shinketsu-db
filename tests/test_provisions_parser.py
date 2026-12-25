import gzip
import json
import tempfile
import unittest
from pathlib import Path

from jftc_shinketsu_db.audit import run_full_audit
from jftc_shinketsu_db.builder import build_parsed_database, generate_selected_csv
from jftc_shinketsu_db.list_parser import parse_list_page
from jftc_shinketsu_db.provisions_parser import parse_applied_provisions
from jftc_shinketsu_db.public_export import export_public_dataset
from jftc_shinketsu_db.raw_db import RawArchiveDB

FIXTURES = Path(__file__).parent / "fixtures"


class TestProvisionsParser(unittest.TestCase):
    def test_standard_nested_parenthetical_and_old_qualifier(self):
        # Nested 3-level brackets: 独禁法66条2項(独禁法19条〔2条9項5号〕，独禁法20条の6)
        refs = parse_applied_provisions(
            "独禁法66条2項(独禁法19条〔2条9項5号〕，独禁法20条の6)",
            disposition_date_iso="2021-03-03",
        )
        self.assertEqual(len(refs), 4)
        self.assertEqual(refs[0]["citation_role"], "primary")
        self.assertIsNone(refs[0]["parent_reference_index"])
        self.assertEqual(refs[0]["layer_1_cited_law"]["law_key"], ["JP_ENACTMENT", "S22_ACT_54"])
        self.assertEqual(refs[0]["layer_3_provision"]["path"], [{"Article": {"Num": "66"}}, {"Paragraph": {"Num": "2"}}])

        self.assertEqual(refs[1]["citation_role"], "parenthetical")
        self.assertEqual(refs[1]["parent_reference_index"], 0)
        self.assertEqual(refs[1]["layer_3_provision"]["path"], [{"Article": {"Num": "19"}}])

        self.assertEqual(refs[2]["citation_role"], "parenthetical")
        self.assertEqual(refs[2]["parent_reference_index"], 1)
        self.assertEqual(refs[2]["layer_1_cited_law"]["law_key"], ["JP_ENACTMENT", "S22_ACT_54"])
        self.assertEqual(
            refs[2]["layer_3_provision"]["path"],
            [{"Article": {"Num": "2"}}, {"Paragraph": {"Num": "9"}}, {"Item": {"Num": "5"}}],
        )

        self.assertEqual(refs[3]["citation_role"], "parenthetical")
        self.assertEqual(refs[3]["parent_reference_index"], 0)
        self.assertEqual(refs[3]["layer_3_provision"]["path"], [{"Article": {"Num": "20_6"}}])

    def test_layer2_version_qualifier_preserved_and_not_collapsed(self):
        refs = parse_applied_provisions("独禁法旧70条の7", disposition_date_iso="2015-07-27")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["layer_1_cited_law"]["law_key"], ["JP_ENACTMENT", "S22_ACT_54"])
        self.assertEqual(refs[0]["layer_2_version_qualifier"], {"qualifier_text": "旧", "qualifying_laws": []})
        self.assertEqual(refs[0]["layer_3_provision"]["path"], [{"Article": {"Num": "70_7"}}])

        refs2 = parse_applied_provisions(
            "独禁法19条（一般指定12項，平成21年改正前の一般指定13項）",
            disposition_date_iso="2010-12-01",
        )
        self.assertEqual(len(refs2), 3)
        self.assertEqual(refs2[1]["layer_1_cited_law"]["law_key"], ["JFTC_NOTICE", "S57_15"])
        self.assertIsNone(refs2[1]["layer_2_version_qualifier"])
        self.assertEqual(refs2[2]["layer_1_cited_law"]["law_key"], ["JFTC_NOTICE", "S57_15"])
        self.assertEqual(
            refs2[2]["layer_2_version_qualifier"],
            {"qualifier_text": "平成21年改正前", "qualifying_laws": []},
        )

    def test_date_based_multi_version_resolution_and_concatenated_instruments(self):
        # Pre-1982 一般指定 -> S28_11; post-1982 -> S57_15
        r_old = parse_applied_provisions("独禁法19条（一般指定の7該当）", disposition_date_iso="1979-12-20")
        self.assertEqual(r_old[1]["layer_1_cited_law"]["law_key"], ["JFTC_NOTICE", "S28_11"])
        self.assertEqual(r_old[1]["layer_3_provision"]["path"], [{"Paragraph": {"Num": "7"}}])

        r_new = parse_applied_provisions("独禁法19条、一般指定12項", disposition_date_iso="2024-01-09")
        self.assertEqual(r_new[1]["layer_1_cited_law"]["law_key"], ["JFTC_NOTICE", "S57_15"])
        self.assertEqual(r_new[1]["layer_3_provision"]["path"], [{"Paragraph": {"Num": "12"}}])

        # Concatenated instruments without delimiter + bare provision before new instrument
        r_cat = parse_applied_provisions(
            "独禁法第3条後段、第4条第1項第1号、第2号、第3号事業者団体法第5条第1項第1号、第4号",
            disposition_date_iso="1950-09-26",
        )
        law_keys = [x["layer_1_cited_law"]["law_key"] for x in r_cat]
        self.assertEqual(
            law_keys,
            [
                ["JP_ENACTMENT", "S22_ACT_54"],
                ["JP_ENACTMENT", "S22_ACT_54"],
                ["JP_ENACTMENT", "S22_ACT_54"],
                ["JP_ENACTMENT", "S22_ACT_54"],
                ["JP_ENACTMENT", "S23_ACT_191"],
                ["JP_ENACTMENT", "S23_ACT_191"],
            ],
        )
        self.assertTrue(all("unstructured" not in (x["layer_3_provision"] or {}) for x in r_cat))

    def test_range_and_shorthand_items_and_no_typo_guessing(self):
        r_rng = parse_applied_provisions(
            "事業者団体法第4条第1項第1号乃至第9号、第5条第1項第13・14号",
            disposition_date_iso="1950-11-14",
        )
        self.assertEqual(len(r_rng), 3)
        self.assertIn("range", r_rng[0]["layer_3_provision"])
        self.assertEqual(
            r_rng[1]["layer_3_provision"]["path"],
            [{"Article": {"Num": "5"}}, {"Paragraph": {"Num": "1"}}, {"Item": {"Num": "13"}}],
        )
        self.assertEqual(
            r_rng[2]["layer_3_provision"]["path"],
            [{"Article": {"Num": "5"}}, {"Paragraph": {"Num": "1"}}, {"Item": {"Num": "14"}}],
        )

        # Common parser must NOT guess typos like 独禁法7条2 or 景表法4条1項1項 or 独禁法2条3条
        for raw_typo in ("独禁法7条2", "景表法4条1項1項", "独禁法2条3条"):
            rt = parse_applied_provisions(raw_typo, disposition_date_iso="2020-01-01")
            self.assertEqual(len(rt), 1)
            self.assertIn("unstructured", rt[0]["layer_3_provision"], f"Must not guess {raw_typo}")

        # Empty / non-statutory literals -> empty citations list
        for empty_lit in ("", ".", "111", "適用法条なし"):
            self.assertEqual(parse_applied_provisions(empty_lit, disposition_date_iso="2000-01-01"), [])

    def test_public_export_includes_law_catalog_citations_and_provision_corrections(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw_db_path = t / "snk-raw.sqlite3"
            db = RawArchiveDB(raw_db_path)
            db.init_schema()
            list_rid = "20261221T043723Z_list_full"
            db.start_run(list_rid, "list_full", "2026-12-21T04:37:23Z", "ua", 2.5, 4.0, "{}")
            raw_r = (FIXTURES / "synthetic_dc004_list_page1.html").read_bytes()
            parsed_r = parse_list_page(raw_r)
            db.store_search_page(
                list_rid, "search_type=2;freeword=;par_page=50", 1, 10,
                "POST", "https://snk.jftc.go.jp/DC004", "{}",
                200, "2026-12-21T04:38:00Z", parsed_r, raw_r, "text/html; charset=UTF-8",
            )
            db.finish_run(list_rid, "completed", "2026-12-21T04:39:00Z", "complete")
            db.close()

            sel_csv = t / "selected.csv"
            generate_selected_csv(raw_db_path, list_rid, sel_csv)
            parsed_db = t / "snk-parsed.sqlite3"
            build_parsed_database(raw_db_path, sel_csv, parsed_db, built_at_utc="2026-12-22T00:00:00Z")

            # Add one provision correction for R080625R08J03000001K ('7条の2第1項' -> AMA)
            pcorr = t / "prov_corr.json"
            pcorr.write_text(
                json.dumps(
                    {
                        "schema_version": 2,
                        "records": [
                            {
                                "document_key": "R080625R08J03000001K",
                                "expected_applied_provisions_raw": "7条の2第1項",
                                "correction_reason": "reference_identified_from_court_record",
                                "citations": [
                                    {
                                        "reference_index": 0,
                                        "citation_role": "primary",
                                        "parent_reference_index": None,
                                        "source_text": {"law_designation": [], "qualifier": [], "provision": ["7条の2第1項"]},
                                        "layer_1_cited_law": {
                                            "citation_text": "7条の2第1項",
                                            "law_key": ["JP_ENACTMENT", "S22_ACT_54"],
                                        },
                                        "layer_2_version_qualifier": None,
                                        "layer_3_provision": {
                                            "path": [{"Article": {"Num": "7_2"}}, {"Paragraph": {"Num": "1"}}]
                                        },
                                    }
                                ],
                                "evidence": "DC005 confirmed AMA 7-2(1)",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            pub_gz = t / "out/jftc-shinketsu-public.json.gz"
            manifest = export_public_dataset(
                parsed_db, pub_gz, exported_at_utc="2026-12-22T00:00:00Z", provision_corrections_path=pcorr
            )
            self.assertEqual(manifest["schema_version"], 4)
            payload = json.loads(gzip.decompress(pub_gz.read_bytes()).decode("utf-8"))
            self.assertEqual(payload["schema_version"], 4)
            self.assertIn("law_catalog", payload)
            cat_keys = {tuple(x["law_key"]) for x in payload["law_catalog"]}
            self.assertIn(("JP_ENACTMENT", "S22_ACT_54"), cat_keys)
            self.assertIn(("JFTC_NOTICE", "S57_15"), cat_keys)
            self.assertEqual(payload["public_export_summary"]["provision_corrected_document_count"], 1)

            by_id = {d["document_key"]: d for d in payload["documents"]}
            c0 = by_id["R080625R08J03000001K"]["applied_provisions_citations"][0]
            self.assertEqual(c0["layer_1_cited_law"]["law_key"], ["JP_ENACTMENT", "S22_ACT_54"])
            self.assertEqual(c0["correction_reasons"], ["reference_identified_from_court_record"])

            # Audit must verify law_catalog referential integrity and pass GO
            report = run_full_audit(raw_db_path, parsed_db, list_rid, public_json_gz=pub_gz)
            self.assertEqual(report["status"], "GO")
            self.assertTrue(report["public_boundary"]["law_catalog_verified"])

            # Tamper law_catalog to drop a referenced key -> audit MUST return NO-GO
            payload["law_catalog"] = []
            tampered_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            tampered_gz = gzip.compress(tampered_bytes, compresslevel=9, mtime=0)
            pub_gz.write_bytes(tampered_gz)
            import hashlib
            manifest["payload"]["gzip_bytes"] = len(tampered_gz)
            manifest["payload"]["json_bytes"] = len(tampered_bytes)
            manifest["payload"]["sha256"] = hashlib.sha256(tampered_gz).hexdigest()
            manifest["payload"]["json_sha256"] = hashlib.sha256(tampered_bytes).hexdigest()
            (pub_gz.parent / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

            report_bad = run_full_audit(raw_db_path, parsed_db, list_rid, public_json_gz=pub_gz)
            self.assertEqual(report_bad["status"], "NO-GO")
            self.assertFalse(report_bad["public_boundary"]["law_catalog_verified"])


if __name__ == "__main__":
    unittest.main()
