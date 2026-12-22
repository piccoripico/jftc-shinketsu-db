# jftc-shinketsu-db

[日本語](README.md) | English

A structured, canonicalized dataset of bibliographic metadata and applied statutory provisions from the Japan Fair Trade Commission (JFTC) "Shinketsu Database" (審決等データベース, `https://snk.jftc.go.jp/`), together with deterministic parsers, an instrument catalog, primary-evidence correction definitions, and audit tools.

## Release Data (GitHub Releases)

The following two files are distributed via GitHub Releases (`schema_version: 3`). Refer to the release notes and `manifest.json` for record counts and checksums of each release.

- `jftc-shinketsu-public.json.gz`: Bibliographic metadata, applied statutory provisions structured into three layers (`applied_provisions_citations`), the instrument catalog (`law_catalog`), the three summary fields from the search results list (summary of disposition / 処分の概要, summary of case / 事案の概要, and remarks on related decisions / 備考(関係審決)), official detail URLs, and attached PDF links
- `manifest.json`: Record count, byte sizes, `sha256` (gzip), and `json_sha256` (decompressed UTF-8 JSON)

## Key Files
- [`docs/SPEC.en.md`](docs/SPEC.en.md): Data structure and processing specification
- [`docs/sources.en.md`](docs/sources.en.md): Sources and licensing
- `config/instruments.json`: Instrument catalog (statutes, rules, and Japan Fair Trade Commission notices)
- `corrections/records.json` / `corrections/provisions.json`: Record-level and provision-level corrections and exclusions backed by primary evidence
- `sql/snk_raw_schema.sql` / `sql/snk_parsed_schema.sql`: SQLite schemas

## Setup and Testing

Python 3.10 or later is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
python -m unittest discover -s tests -v
```

## Local Rebuild and Audit

From a two-layer SQLite archive (`snk-raw.sqlite3`), you can deterministically regenerate the parsed SQLite database, public release JSON, and audit report offline.

```powershell
python -m scripts.generate_selected --raw-db data/raw/snk-raw.sqlite3 --run-id <LIST_RUN_ID> --detail-run-id <DETAIL_RUN_ID> --output data/work/selected.csv
python -m scripts.build_parsed_db --raw-db data/raw/snk-raw.sqlite3 --selected data/work/selected.csv --output data/work/snk-parsed.sqlite3 --public-json data/work/jftc-shinketsu-public.json.gz --corrections corrections/records.json --provision-corrections corrections/provisions.json
python -m scripts.audit_full --raw-db data/raw/snk-raw.sqlite3 --parsed-db data/work/snk-parsed.sqlite3 --list-run-id <LIST_RUN_ID> --detail-run-id <DETAIL_RUN_ID> --public-json data/work/jftc-shinketsu-public.json.gz --output-json data/work/audit_report.json
python -m scripts.diff_runs --raw-db data/raw/snk-raw.sqlite3 --prev-run <PREV_RUN_ID> --curr-run <CURR_RUN_ID> --output-dir data/work/diff
```

## Sources and Licensing

Code and documentation are licensed under the [MIT License](LICENSE), and originally authored data (`config/instruments.json` and `corrections/*.json`) are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source material (the Japan Fair Trade Commission "Shinketsu Database") is used in compliance with the [Public Data License (Version 1.0)](https://www.jftc.go.jp/kiyaku/) (PDL 1.0), with attribution and a statement of modification. See [`docs/sources.en.md`](docs/sources.en.md) for details.
