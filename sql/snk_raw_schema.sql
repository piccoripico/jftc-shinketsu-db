-- jftc-shinketsu-db: Raw Archive Schema (snk-raw.sqlite3)
-- Non-public local archive. Preserves exact raw HTTP response bytes with gzip + SHA-256 deduplication.

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS crawl_runs (
    run_id           TEXT PRIMARY KEY,
    mode             TEXT NOT NULL CHECK (mode IN ('list_full', 'list_probe', 'detail_stage_b', 'detail_refresh')),
    started_at_utc   TEXT NOT NULL,
    finished_at_utc  TEXT,
    status           TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'aborted')),
    user_agent       TEXT NOT NULL,
    interval_min_sec REAL NOT NULL CHECK (interval_min_sec >= 0),
    interval_max_sec REAL NOT NULL CHECK (interval_max_sec >= interval_min_sec),
    target_scope     TEXT NOT NULL,
    notes            TEXT
);

CREATE TABLE IF NOT EXISTS raw_payloads (
    sha256            TEXT PRIMARY KEY,
    byte_length       INTEGER NOT NULL CHECK (byte_length >= 0),
    content_type      TEXT,
    declared_encoding TEXT,
    gzip_blob         BLOB NOT NULL,
    first_seen_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_pages (
    search_page_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT NOT NULL REFERENCES crawl_runs(run_id),
    query_key           TEXT NOT NULL,
    page_no             INTEGER NOT NULL CHECK (page_no >= 1),
    per_page            INTEGER NOT NULL CHECK (per_page IN (10, 30, 50)),
    request_method      TEXT NOT NULL CHECK (request_method IN ('GET', 'POST')),
    request_url         TEXT NOT NULL,
    request_body_json   TEXT,
    http_status         INTEGER NOT NULL,
    fetched_at_utc      TEXT NOT NULL,
    total_hits_reported INTEGER NOT NULL CHECK (total_hits_reported >= 0),
    last_page_reported  INTEGER NOT NULL CHECK (last_page_reported >= 1),
    row_count_parsed    INTEGER NOT NULL CHECK (row_count_parsed >= 0),
    payload_sha256      TEXT NOT NULL REFERENCES raw_payloads(sha256),
    UNIQUE (run_id, query_key, page_no)
);

CREATE TABLE IF NOT EXISTS search_index_rows (
    run_id                  TEXT NOT NULL REFERENCES crawl_runs(run_id),
    query_key               TEXT NOT NULL,
    page_no                 INTEGER NOT NULL,
    row_position            INTEGER NOT NULL CHECK (row_position >= 1),
    display_ordinal         INTEGER,
    document_key            TEXT NOT NULL,
    detail_url_raw          TEXT NOT NULL,
    case_title_raw          TEXT NOT NULL,
    category_raw            TEXT NOT NULL,
    category_css_class      TEXT,
    issuing_body_raw        TEXT NOT NULL,
    case_number_raw         TEXT,
    disposition_date_raw    TEXT,
    applied_provisions_raw  TEXT,
    pdf_url_raw             TEXT,
    pdf_size_raw            TEXT,
    disposition_summary_raw TEXT,
    case_summary_raw        TEXT,
    related_remarks_raw     TEXT,
    row_text_sha256         TEXT NOT NULL,
    PRIMARY KEY (run_id, query_key, page_no, row_position),
    FOREIGN KEY (run_id, query_key, page_no)
        REFERENCES search_pages(run_id, query_key, page_no)
);

CREATE INDEX IF NOT EXISTS idx_search_index_rows_run_key
    ON search_index_rows(run_id, document_key);
CREATE INDEX IF NOT EXISTS idx_search_index_rows_key
    ON search_index_rows(document_key);

CREATE TABLE IF NOT EXISTS detail_fetches (
    detail_fetch_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id                TEXT NOT NULL REFERENCES crawl_runs(run_id),
    document_key          TEXT NOT NULL,
    request_url           TEXT NOT NULL,
    final_url             TEXT NOT NULL,
    http_status           INTEGER NOT NULL,
    is_redirected_to_list INTEGER NOT NULL CHECK (is_redirected_to_list IN (0, 1)),
    fetched_at_utc        TEXT NOT NULL,
    payload_sha256        TEXT NOT NULL REFERENCES raw_payloads(sha256)
);

CREATE INDEX IF NOT EXISTS idx_detail_fetches_key_time
    ON detail_fetches(document_key, fetched_at_utc);
CREATE INDEX IF NOT EXISTS idx_detail_fetches_run
    ON detail_fetches(run_id);
