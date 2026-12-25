"""SQLite raw archive store (snk-raw.sqlite3) with gzip + SHA-256 deduplication."""

from __future__ import annotations

import gzip
import hashlib
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

from ._io_utils import connect_sqlite_readonly
from .list_parser import ParsedListPage

_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "snk_raw_schema.sql"


class RawArchiveDB:
    def __init__(self, db_path: Path | str, read_only: bool = False) -> None:
        self.db_path = Path(db_path)
        self.read_only = read_only
        if read_only:
            self.conn = connect_sqlite_readonly(self.db_path)
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(self.db_path)
        self.conn.execute("PRAGMA foreign_keys = ON")

    def init_schema(self) -> None:
        if self.read_only:
            raise RuntimeError("Cannot initialize schema on a read-only RawArchiveDB")
        schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        self.conn.executescript(schema_sql)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def require_completed_run(
        self,
        run_id: str,
        expected_modes: Optional[Iterable[str]] = None,
    ) -> tuple[str, str]:
        """Verify run_id exists in crawl_runs with status='completed' (and optional mode check)."""
        row = self.conn.execute(
            "SELECT mode, status FROM crawl_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"crawl_runs entry not found for run_id={run_id!r}")
        mode, status = str(row[0]), str(row[1])
        if status != "completed":
            raise ValueError(f"crawl_runs run_id={run_id!r} is not completed (status={status!r})")
        if expected_modes is not None:
            allowed = set(expected_modes)
            if mode not in allowed:
                raise ValueError(
                    f"crawl_runs run_id={run_id!r} has unexpected mode={mode!r} (expected one of {sorted(allowed)})"
                )
        return mode, status

    def start_run(
        self,
        run_id: str,
        mode: str,
        started_at_utc: str,
        user_agent: str,
        interval_min_sec: float,
        interval_max_sec: float,
        target_scope: str,
        notes: Optional[str] = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO crawl_runs (
                run_id, mode, started_at_utc, status, user_agent,
                interval_min_sec, interval_max_sec, target_scope, notes
            ) VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status = 'running',
                finished_at_utc = NULL
            """,
            (
                run_id,
                mode,
                started_at_utc,
                user_agent,
                interval_min_sec,
                interval_max_sec,
                target_scope,
                notes,
            ),
        )
        self.conn.commit()

    def finish_run(
        self,
        run_id: str,
        status: str,
        finished_at_utc: Optional[str],
        notes: Optional[str] = None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE crawl_runs
            SET status = ?, finished_at_utc = ?, notes = COALESCE(?, notes)
            WHERE run_id = ?
            """,
            (status, finished_at_utc, notes, run_id),
        )
        self.conn.commit()

    def store_raw_payload(
        self,
        raw_bytes: bytes,
        content_type: Optional[str],
        seen_at_utc: str,
        declared_encoding: str = "utf-8",
    ) -> str:
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        existing = self.conn.execute(
            "SELECT 1 FROM raw_payloads WHERE sha256 = ?",
            (sha256,),
        ).fetchone()
        if existing is None:
            compressed = gzip.compress(raw_bytes, compresslevel=6, mtime=0)
            self.conn.execute(
                """
                INSERT INTO raw_payloads (
                    sha256, byte_length, content_type, declared_encoding, gzip_blob, first_seen_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sha256, len(raw_bytes), content_type, declared_encoding, compressed, seen_at_utc),
            )
        return sha256

    def load_raw_payload(self, sha256: str) -> bytes:
        row = self.conn.execute(
            "SELECT gzip_blob, byte_length FROM raw_payloads WHERE sha256 = ?",
            (sha256,),
        ).fetchone()
        if row is None:
            raise KeyError(f"raw_payloads missing sha256={sha256}")
        raw_bytes = gzip.decompress(row[0])
        if len(raw_bytes) != row[1] or hashlib.sha256(raw_bytes).hexdigest() != sha256:
            raise ValueError(f"Integrity check failed for payload sha256={sha256}")
        return raw_bytes

    def get_fetched_page_numbers(self, run_id: str, query_key: str) -> set[int]:
        rows = self.conn.execute(
            "SELECT page_no FROM search_pages WHERE run_id = ? AND query_key = ?",
            (run_id, query_key),
        ).fetchall()
        return {int(r[0]) for r in rows}

    def get_list_run_document_keys(self, list_run_id: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT document_key FROM search_index_rows WHERE run_id = ? ORDER BY document_key ASC",
            (list_run_id,),
        ).fetchall()
        if not rows:
            raise ValueError(f"No search_index_rows found for list_run_id={list_run_id!r}")
        return [str(r[0]) for r in rows]

    def get_fetched_detail_document_keys(self, run_id: str) -> set[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT document_key FROM detail_fetches WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        return {str(r[0]) for r in rows}

    def store_search_page(
        self,
        run_id: str,
        query_key: str,
        page_no: int,
        per_page: int,
        request_method: str,
        request_url: str,
        request_body_json: Optional[str],
        http_status: int,
        fetched_at_utc: str,
        parsed_page: ParsedListPage,
        raw_bytes: bytes,
        content_type: Optional[str],
    ) -> str:
        payload_sha256 = self.store_raw_payload(raw_bytes, content_type, fetched_at_utc)
        self.conn.execute(
            """
            INSERT INTO search_pages (
                run_id, query_key, page_no, per_page, request_method, request_url,
                request_body_json, http_status, fetched_at_utc,
                total_hits_reported, last_page_reported, row_count_parsed, payload_sha256
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                query_key,
                page_no,
                per_page,
                request_method,
                request_url,
                request_body_json,
                http_status,
                fetched_at_utc,
                parsed_page.total_hits_reported,
                parsed_page.last_page_reported,
                len(parsed_page.rows),
                payload_sha256,
            ),
        )
        for r in parsed_page.rows:
            first_pdf = r.attachments[0] if r.attachments else None
            self.conn.execute(
                """
                INSERT INTO search_index_rows (
                    run_id, query_key, page_no, row_position, display_ordinal,
                    document_key, detail_url_raw, case_title_raw, category_raw, category_css_class,
                    issuing_body_raw, case_number_raw, disposition_date_raw, applied_provisions_raw,
                    pdf_url_raw, pdf_size_raw, disposition_summary_raw, case_summary_raw,
                    related_remarks_raw, row_text_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    query_key,
                    page_no,
                    r.row_position,
                    r.display_ordinal,
                    r.document_key,
                    r.detail_url_raw,
                    r.case_title_raw,
                    r.category_raw,
                    r.category_css_class,
                    r.issuing_body_raw,
                    r.case_number_raw,
                    r.disposition_date_raw,
                    r.applied_provisions_raw,
                    first_pdf.url_raw if first_pdf else None,
                    first_pdf.size_text_raw if first_pdf else None,
                    r.disposition_summary_raw,
                    r.case_summary_raw,
                    r.related_remarks_raw,
                    r.row_text_sha256,
                ),
            )
        self.conn.commit()
        return payload_sha256

    def store_detail_fetch(
        self,
        run_id: str,
        document_key: str,
        request_url: str,
        final_url: str,
        http_status: int,
        is_redirected_to_list: bool,
        fetched_at_utc: str,
        raw_bytes: bytes,
        content_type: Optional[str],
    ) -> tuple[int, str]:
        payload_sha256 = self.store_raw_payload(raw_bytes, content_type, fetched_at_utc)
        cur = self.conn.execute(
            """
            INSERT INTO detail_fetches (
                run_id, document_key, request_url, final_url, http_status,
                is_redirected_to_list, fetched_at_utc, payload_sha256
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                document_key,
                request_url,
                final_url,
                http_status,
                1 if is_redirected_to_list else 0,
                fetched_at_utc,
                payload_sha256,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid), payload_sha256
