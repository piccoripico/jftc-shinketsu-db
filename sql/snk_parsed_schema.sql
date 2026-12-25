-- jftc-shinketsu-db: Parsed Structured Schema (snk-parsed.sqlite3)
-- Deterministically rebuilt offline from snk-raw.sqlite3 + selected.csv.
-- Public export reads public tables only and strictly excludes document_detail_bodies.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS build_metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    document_key                   TEXT PRIMARY KEY,
    status                   TEXT NOT NULL CHECK (status IN ('active', 'removed_from_index')),
    detail_url               TEXT NOT NULL,
    list_run_id              TEXT NOT NULL,
    list_payload_sha256      TEXT NOT NULL,
    list_fetched_at_utc      TEXT NOT NULL,
    detail_payload_sha256    TEXT,
    detail_fetched_at_utc    TEXT,

    case_title_raw           TEXT NOT NULL,
    category_raw             TEXT NOT NULL,
    category_css_class       TEXT,
    decision_subtype_raw     TEXT,
    issuing_body_kind        TEXT NOT NULL CHECK (issuing_body_kind IN ('jftc', 'court', 'unknown')),
    issuing_body_raw         TEXT NOT NULL,
    case_number_raw          TEXT,
    disposition_date_raw     TEXT,
    disposition_date_iso     TEXT,
    applied_provisions_raw   TEXT,

    disposition_summary_raw  TEXT,
    case_summary_raw         TEXT,
    related_remarks_raw      TEXT,
    has_detail_body          INTEGER NOT NULL CHECK (has_detail_body IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_documents_date_iso
    ON documents(disposition_date_iso);
CREATE INDEX IF NOT EXISTS idx_documents_category
    ON documents(category_raw, issuing_body_kind);
CREATE INDEX IF NOT EXISTS idx_documents_case_number
    ON documents(case_number_raw);

CREATE TABLE IF NOT EXISTS document_raw_fields (
    document_key        TEXT NOT NULL REFERENCES documents(document_key) ON DELETE CASCADE,
    source_screen TEXT NOT NULL CHECK (source_screen IN ('DC004_dl', 'DC004_ac_in')),
    field_ordinal INTEGER NOT NULL CHECK (field_ordinal >= 1),
    label_raw     TEXT NOT NULL,
    value_raw     TEXT NOT NULL,
    PRIMARY KEY (document_key, source_screen, field_ordinal)
);

CREATE TABLE IF NOT EXISTS document_attachments (
    document_key             TEXT NOT NULL REFERENCES documents(document_key) ON DELETE CASCADE,
    attachment_ordinal INTEGER NOT NULL CHECK (attachment_ordinal >= 1),
    attachment_kind    TEXT NOT NULL CHECK (attachment_kind IN ('main_pdf', 'other')),
    url_raw            TEXT NOT NULL,
    size_text_raw      TEXT,
    PRIMARY KEY (document_key, attachment_ordinal)
);

-- Non-public full text from DC005 (NEVER included in public export)
CREATE TABLE IF NOT EXISTS document_detail_bodies (
    document_key                        TEXT PRIMARY KEY REFERENCES documents(document_key) ON DELETE CASCADE,
    detail_title_raw              TEXT NOT NULL,
    detail_applied_provisions_raw TEXT,
    detail_case_number_raw        TEXT,
    decision_subtype_raw          TEXT,
    body_text_raw                 TEXT NOT NULL,
    body_sha256                   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_anomalies (
    document_key       TEXT NOT NULL REFERENCES documents(document_key) ON DELETE CASCADE,
    anomaly_code TEXT NOT NULL,
    detail_text  TEXT NOT NULL,
    PRIMARY KEY (document_key, anomaly_code)
);
