"""CLI: Run full post-Stage-B read-only audit and exit 0 on GO, 1 on NO-GO."""

from __future__ import annotations

import argparse
import json
import sys

from jftc_shinketsu_db._io_utils import atomic_write_text
from jftc_shinketsu_db.audit import run_full_audit


def main() -> None:
    parser = argparse.ArgumentParser(description="Full read-only audit for jftc-shinketsu-db")
    parser.add_argument("--raw-db", required=True, help="Path to snk-raw.sqlite3")
    parser.add_argument("--parsed-db", required=True, help="Path to snk-parsed.sqlite3")
    parser.add_argument("--list-run-id", required=True, help="Stage A list_full run_id")
    parser.add_argument("--detail-run-id", default=None, help="Optional Stage B detail_stage_b run_id")
    parser.add_argument("--public-json", default=None, help="Optional path to jftc-shinketsu-public.json.gz")
    parser.add_argument("--output-json", default=None, help="Optional path to write full JSON audit report")
    args = parser.parse_args()

    report = run_full_audit(
        raw_db_path=args.raw_db,
        parsed_db_path=args.parsed_db,
        list_run_id=args.list_run_id,
        detail_run_id=args.detail_run_id,
        public_json_gz=args.public_json,
    )
    if args.output_json:
        atomic_write_text(args.output_json, json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    print(f"AUDIT STATUS: {report['status']}")
    if report["blocking_issues"]:
        print("BLOCKING ISSUES:")
        for issue in report["blocking_issues"]:
            print(f"  - {issue}")
    sa = report["stage_a"]
    sb = report["stage_b"]
    pd = report["parsed_db"]
    ah = report["ah_pairs"]
    dl = report["dc005_dl_area"]
    print(
        f"Stage A: pages={sa.get('page_count')} distinct_docs={sa.get('distinct_document_key_count')} "
        f"raw_fk_errors={sa.get('raw_fk_errors')}"
    )
    print(
        f"Stage B: fetched={sb.get('fetched_document_key_count')}/{sb.get('target_document_key_count')} "
        f"ok={sb.get('ok_detail_count')} redirected={sb.get('redirected_to_list_count')} "
        f"missing={sb.get('missing_document_key_count')}"
    )
    print(
        f"Parsed DB: docs={pd.get('document_count')} detail_bodies={pd.get('detail_body_count')} "
        f"parsed_fk_errors={pd.get('parsed_fk_errors')} anomalies={pd.get('anomaly_counts')}"
    )
    print(
        f"A/H pairs: total={ah['total_pairs']} meta_match={ah['meta_exact_match']} "
        f"body_match={ah['body_sha_exact_match']}/{ah['both_have_body_count']} "
        f"body_mismatch={ah['body_sha_mismatch_count']} a_only={ah['a_only_count']}"
    )
    print(
        f"DC005 dl_area: checked={dl['checked_detail_docs']} with_links={dl['docs_with_dl_area_links']} "
        f"dc005_only={dl['dc005_only_link_doc_count']} dc004_only={dl['dc004_only_link_doc_count']}"
    )
    print(f"Public boundary: {report['public_boundary']}")
    sys.exit(0 if report["status"] == "GO" else 1)


if __name__ == "__main__":
    main()
