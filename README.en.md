# jftc-shinketsu-db

[日本語](README.md) | English

A structured, canonicalized dataset of bibliographic metadata and applied statutory provisions from the Japan Fair Trade Commission (JFTC) "Shinketsu Database" (審決等データベース, `https://snk.jftc.go.jp/`), together with deterministic parsers, an instrument catalog, primary-evidence correction definitions, and audit tools.

## Release Data (GitHub Releases)

The following two files are distributed via GitHub Releases (`schema_version: 4`). Refer to the release notes and `manifest.json` for record counts and checksums of each release.

- `jftc-shinketsu-public.json.gz`: Document keys (`document_key`), bibliographic metadata, applied statutory provisions structured into three layers (`applied_provisions_citations`), the instrument catalog (`law_catalog`), the three summary fields from the search results list (summary of disposition / 処分の概要, summary of case / 事案の概要, and remarks on related decisions / 備考(関係審決)), official detail URLs, attached PDF links, and observability flags (`has_pdf`, `has_detail_body`)
- `manifest.json`: Record count, byte sizes, `sha256` (gzip), and `json_sha256` (decompressed UTF-8 JSON)

## Key Files
- [`docs/SPEC.en.md`](docs/SPEC.en.md): Data structure, processing specification, and external referencing contracts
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

| Category | Scope | License / Terms |
|---|---|---|
| Code & documentation | Parsers, builders, audit tools, tests, SQL schemas, documentation | [MIT License](LICENSE) (Copyright (c) 2026 piccoripico) |
| Originally authored data & processing | `config/instruments.json`, `corrections/records.json`, `corrections/provisions.json`, processed/corrected portions of the distributed dataset | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Distributed dataset (source-derived portion) | `jftc-shinketsu-public.json.gz`, `manifest.json` | [Japan Fair Trade Commission Website Usage Guide](https://www.jftc.go.jp/kiyaku/) (based on Public Data License v1.0 / PDL 1.0) |

- **Source material**: Created by processing data from the Japan Fair Trade Commission "Shinketsu Database" (`https://snk.jftc.go.jp/`; not an official JFTC publication).
- **Modifications**: Extracts bibliographic metadata, applied statutory provisions (structured into three layers), official URLs, attached PDF links, observability flags (`has_pdf`, `has_detail_body`), and the three list-summary fields, applying exact-match deduplication and corrections backed by primary evidence (attribution and modification notice are also recorded in `source` inside the distributed JSON).
- **Attribution in downstream use**: When referencing the distributed dataset from another dataset or project, attribute both the underlying source (PDL 1.0) and the processed/corrected portions of this project (CC BY 4.0).
