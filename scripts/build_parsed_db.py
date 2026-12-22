"""CLI: Offline deterministic build of snk-parsed.sqlite3 and optional canonical public JSON export."""

from __future__ import annotations

import argparse
import json
from jftc_shinketsu_db.builder import build_parsed_database
from jftc_shinketsu_db.public_export import export_public_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Build snk-parsed.sqlite3 from raw archive + selected.csv")
    parser.add_argument("--raw-db", required=True)
    parser.add_argument("--selected", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--built-at-utc", default=None)
    parser.add_argument("--public-json", default=None, help="Optional output path for jftc-shinketsu-public.json.gz")
    parser.add_argument(
        "--corrections",
        default=None,
        help="Optional path to corrections/records.json applied during public export",
    )
    parser.add_argument(
        "--provision-corrections",
        default=None,
        help="Optional path to corrections/provisions.json applied during public export",
    )
    args = parser.parse_args()

    stats = build_parsed_database(args.raw_db, args.selected, args.output, built_at_utc=args.built_at_utc)
    print("Build stats:", json.dumps(stats, ensure_ascii=False))
    if args.public_json:
        manifest = export_public_dataset(
            args.output,
            args.public_json,
            exported_at_utc=args.built_at_utc,
            corrections_path=args.corrections,
            provision_corrections_path=args.provision_corrections,
        )
        print("Public manifest:", json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
