"""CLI: Compare two list crawl runs for update auditing."""

from __future__ import annotations

import argparse
from jftc_shinketsu_db.diff_audit import diff_list_runs, write_diff_reports


def main() -> None:
    parser = argparse.ArgumentParser(description="Diff two Stage A list runs")
    parser.add_argument("--raw-db", required=True)
    parser.add_argument("--prev-run", required=True)
    parser.add_argument("--curr-run", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    diff = diff_list_runs(args.raw_db, args.prev_run, args.curr_run)
    write_diff_reports(diff, args.output_dir)
    print(
        f"Diff prev={diff.prev_doc_count} curr={diff.curr_doc_count} "
        f"added={len(diff.added_document_keys)} removed={len(diff.removed_document_keys)} changed={len(diff.changed_document_keys)}"
    )


if __name__ == "__main__":
    main()
