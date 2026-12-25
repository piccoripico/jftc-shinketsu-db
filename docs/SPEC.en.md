# jftc-shinketsu-db Design and Data Specification (v2.0.0)

[日本語](SPEC.md) | English

## 1. Overview
This document specifies how bibliographic metadata and applied statutory provisions from the Japan Fair Trade Commission (JFTC) "Shinketsu Database" (`https://snk.jftc.go.jp/`) are deterministically parsed and canonicalized from a non-destructive two-layer SQLite architecture, and how the public release dataset (`jftc-shinketsu-public.json.gz` and `manifest.json`) is generated and verified. For sources and licensing, see [`README.en.md`](../README.en.md).

## 2. Data Architecture and Safety Contracts
1. **Raw database (`snk-raw.sqlite3`)**: Defined by `sql/snk_raw_schema.sql`. Stores raw HTML byte sequences in gzip-compressed form, keyed by their decompressed SHA-256 hash.
2. **Selection manifest (`selected.csv`)**: Pins the adopted snapshot for each `document_key`. The column order is `document_key,status,list_run_id,list_query_key,list_page_no,list_row_position,list_payload_sha256,detail_fetch_id,detail_payload_sha256,selection_reason`.
   - `generate_selected_csv` pre-validates that each target `run_id` exists in `crawl_runs` and has `status = 'completed'`.
   - `build_parsed_database` rejects rows where only one of `detail_fetch_id` or `detail_payload_sha256` is present by raising `ValueError`.
3. **Parsed database (`snk-parsed.sqlite3`)**: Defined by `sql/snk_parsed_schema.sql`. Rebuilt cleanly offline from `snk-raw.sqlite3` and `selected.csv` alone on every run without modifying any raw source values.
4. **Read-only opening**: All read operations (`builder`, `public_export`, `diff_audit`, `audit`) open SQLite databases using read-only URIs (`mode=ro`) and halt with `FileNotFoundError` when given a non-existent path without creating an empty file.
5. **Atomic writes**: All output artifacts are written to a temporary file in the same directory and moved into place via `os.replace`; on failure, the temporary file is deleted.

## 3. HTML Parsing Contract (Fail-Fast)
- **Extraction and normalization of `document_key`**: Extracted from the trailing path segment of the detail URL (`https://snk.jftc.go.jp/DC005/{document_key}`), normalizing hex digits of percent-encoding to uppercase. `document_key` is a project identifier derived from the legacy system (`JDSWeb`) URL query parameter `documentKey` and is not an official UI field label on the current website. Any value failing `^(?:[A-Za-z0-9_]|%[0-9A-F]{2})+$` or containing double-encoding (`%25`) raises `ParseError`.
- **List page (`DC004`)**: Validates `p.counts`, `div.sResBox`, `li.pagination__item--current`, and exact `document_key` agreement between `a.subject` and `a.detail`, halting with `ParseError` on any violation. Japanese era dates (Reiwa, Heisei, Showa) are converted to `YYYY-MM-DD` with calendar-validity verification; unconvertible dates are recorded as `NULL` together with an anomaly flag.
- **Detail page (`DC005`)**: Performs `<title>` redirect detection and validates the presence of `h2.h_title`, `div.h_cont`, `h2`, and body text, halting with `DetailParseError` on any violation. Extracts `h3` (decision subtype) and the body hash (`body_sha256`).

## 4. Public Release JSON, Canonicalization, and Correction Specification (`schema_version: 4`)
Inputs are `snk-parsed.sqlite3` (read-only) and the correction definitions (`corrections/records.json` and `corrections/provisions.json`, both correction `schema_version: 2`). Detail body text is never exported; only `body_sha256` is referenced to verify exact equivalence of `A`/`H` duplicate pairs.

### Canonicalization and Correction Pipeline
1. **Explicit exclusions (`action: "exclude"`)**: Excludes test data records (`test01`, 2 records) listed in `corrections/records.json` after verifying `expected_before` (reason: `test_record_excluded`).
2. **Exact-match `A`/`H` deduplication**: Merges an `A`-prefixed and `H`-prefixed pair only when all three criteria hold: **(a) all nine bibliographic and list-summary fields match identically, (b) the `A` record has zero attached PDFs, and (c) both records have identical `body_sha256` values (or both lack fetched detail bodies)**. When satisfied, the `H` record is kept as canonical with `alternate_document_keys: ["A..."]`, and the `A` record is omitted. Pairs not meeting all criteria are not merged, and standalone `A` records without a corresponding `H` record are retained.
3. **Explicit corrections (`action: "correct"`)**: Verifies `expected_before` and applies `category`, `issuing_body_kind`, and `correction_reasons` (while preserving raw `category_raw` and `issuing_body_raw`).
4. **Fail-Fast validation**: Halts with `ValueError` if any target `document_key` is absent, any `expected_before` value mismatches, or any correction rule goes unused. Allowed reasons are `test_record_excluded`, `category_corrected_from_dc005`, and `issuing_body_kind_confirmed_from_dc005`.

### Identifier, URL, Observability Flag, and External Referencing Contracts
- **`document_key` contract**: Every `document_key` and every element of `alternate_document_keys` must match `^(?:[A-Za-z0-9_]|%[0-9A-F]{2})+$` and must not contain `%25` (double-encoding). `document_key` must be unique across all exported records and disjoint from all `alternate_document_keys`.
- **URL consistency and external referencing**: `document_key` is already normalized as a URL path segment (e.g., `R011112R0%EF%BC%91G05000626K`). Because every record satisfies exact equality `detail_url` == `https://snk.jftc.go.jp/DC005/{document_key}`, external clients must not apply additional encoding (which would introduce `%25`) when constructing detail URLs. Every `url` in `attachments` must reside under `https://snk.jftc.go.jp/`. External datasets combining identifiers from multiple databases are recommended to name the field `jftc_document_key`.
- **Observability flags**: `has_pdf` is a boolean strictly equal to `len(attachments) > 0`, and `has_detail_body` is a boolean indicating whether detail-page (`DC005`) text exists in the archive (the body text itself is never exported). This lets downstream consumers programmatically distinguish PDF-less records whose full text is still available via the detail URL.

### Output Structure
- **Record fields (fixed allowlist, 22 fields)**: `document_key`, `alternate_document_keys`, `status`, `detail_url`, `case_title_raw`, `category_raw`, `category`, `decision_subtype_raw`, `issuing_body_kind`, `issuing_body_raw`, `case_number_raw`, `disposition_date_raw`, `disposition_date_iso`, `applied_provisions_raw`, `applied_provisions_citations`, `disposition_summary_raw`, `case_summary_raw`, `related_remarks_raw`, `attachments`, `has_pdf`, `has_detail_body`, `correction_reasons`
- **Summary statistics (`public_export_summary`)**: `source_document_count`, `excluded_document_count`, `merged_exact_ah_duplicate_count`, `exported_document_count`, `corrected_document_count`, `provision_corrected_document_count`, `documents_with_pdf_count`, `documents_with_detail_body_count`, `law_catalog_count`, `total_citation_count`, `unresolved_law_citation_count`, `unstructured_provision_citation_count`
- **Verification manifest (`manifest.json`)**: Contains `schema_version` (`4`), `exported_at_utc`, `document_count`, and `payload` (`file`, `gzip_bytes`, `json_bytes`, `sha256`, `json_sha256`). Even across different `zlib` implementations, byte-for-byte identity of the decompressed UTF-8 JSON can be verified via `json_sha256`. External projects can also use `manifest.json` to pin a referenced release.

## 5. Applied Provisions Parser and Instrument Catalog
- **Instrument catalog (`config/instruments.json`)**: Defines canonical titles, enactment numbers (`law_number`), and promulgation dates for all 54 instruments (34 statutes, cabinet orders, and JFTC rules under `["JP_ENACTMENT", "<ID>"]`, and 20 JFTC notices under `["JFTC_NOTICE", "<ID>"]`).
- **Three-layer citation model (`applied_provisions_citations`)**: Stores citations in source order with `reference_index`, `citation_role` (`primary` / `parenthetical`), `parent_reference_index`, `source_text`, `layer_1_cited_law`, `layer_2_version_qualifier`, `layer_3_provision` (`path`, `sentence_parts`, `range`, or `unstructured`), and `correction_reasons` when corrected.
- **No-guessing principle**: The general parser does not automatically guess or silently rewrite typos or ambiguous abbreviations (such as `景表法4条1項1項` or `独禁法7条2`). Only corrections verified against primary decision texts are registered in `corrections/provisions.json` with pre-change value checks; any mismatch, unknown `law_key`, or unused rule halts execution with `ValueError`.
- **Top-level `law_catalog`**: Includes only the instruments actually referenced within the exported JSON, sorted in ascending order of `law_key` without duplicates.

## 6. Anomaly Recording, Diff Audit, and Full Audit
- **Anomaly recording**: Non-destructively records `suspected_test_data`, `duplicate_a_h_pair`, `category_court_mismatch`, and `unparseable_disposition_date` in the `document_anomalies` table of `snk-parsed.sqlite3`.
- **Diff audit (`scripts/diff_runs.py`)**: Verifies that both compared runs have status `completed` and outputs additions, modifications, and removals.
- **Full audit (`scripts/audit_full.py`)**: Audits the raw DB, parsed DB, `A`/`H` pairs, attachment links, and public release JSON together in read-only mode. When `--public-json` is specified, it mandatorily verifies `manifest.json` consistency, exact record-key allowlist compliance, `document_key` format/uniqueness/disjointness, exact `detail_url` match and attachment URL host prefix, `has_pdf` and `has_detail_body` consistency, arithmetic consistency of summary counts, absence of detail body excerpts, and 100% referential integrity of `law_catalog`.

## 7. Verification and Go/No-Go Criteria (v2.0.0)
A build is judged **GO** only when all of the following conditions are satisfied:
1. All unit, integration, and contract tests pass.
2. Running CLI builds from identical inputs in two independent empty directories yields byte-identical release `json.gz` files and decompressed JSON (`json_sha256`).
3. A build failure leaves no incomplete output database behind, and read-only operations never create an empty database at a non-existent path.
4. `PRAGMA foreign_key_check` returns 0 rows on both `snk-raw.sqlite3` and `snk-parsed.sqlite3`.
5. Integrity validation of `config/instruments.json`, `corrections/records.json`, and `corrections/provisions.json`, correction application, `A`/`H` canonicalization, and `document_key` / `detail_url` / `has_pdf` / `has_detail_body` contracts all operate properly.
6. `scripts/audit_full.py` returns `GO` (exit code `0`) on valid data and `NO-GO` (exit code `1`) on missing details, body text leakage, manifest tampering, or `document_key`/`detail_url`/`has_pdf` inconsistencies.
7. Documentation, `LICENSE`, `pyproject.toml`, and `.gitignore` are consistent with the code and schemas, with no stale version references or provisional wording remaining.
