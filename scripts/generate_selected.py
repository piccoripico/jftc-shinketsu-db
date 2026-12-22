"""CLI: Generate selected.csv from a completed list run in snk-raw.sqlite3."""

from __future__ import annotations

import argparse
from jftc_shinketsu_db.builder import generate_selected_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate selected.csv manifest")
    parser.add_argument("--raw-db", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--detail-run-id", default=None, help="Optional completed Stage B run_id to pin detail fetches")
    parser.add_argument("--output", required=True)
    parser.add_argument("--reason", default="initial_capture")
    args = parser.parse_args()

    count = generate_selected_csv(
        args.raw_db,
        args.run_id,
        args.output,
        selection_reason=args.reason,
        detail_run_id=args.detail_run_id,
    )
    print(f"Wrote {count} rows to {args.output}")


if __name__ == "__main__":
    main()
