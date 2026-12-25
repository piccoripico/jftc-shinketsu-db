"""Manifest generation (selected.csv) and deterministic offline parsed DB builder."""

from __future__ import annotations

import csv
import hashlib
import io
import os
import sqlite3
from pathlib import Path
from typing import Optional

from . import __version__
from ._io_utils import atomic_write_text, utc_now
from .detail_parser import ParsedDetailPage, parse_detail_page
from .list_parser import ListRow, ParsedListPage, parse_list_page
from .raw_db import RawArchiveDB

_PARSED_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "snk_parsed_schema.sql"
_SELECTED_COLUMNS = [
    "document_key",
    "status",
    "list_run_id",
    "list_query_key",
    "list_page_no",
    "list_row_position",
    "list_payload_sha256",
    "detail_fetch_id",
    "detail_payload_sha256",
    "selection_reason",
]
_JFTC_ONLY_CATEGORIES = {"審決", "課徴金納付命令", "排除措置命令", "排除命令"}


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def generate_selected_csv(
    raw_db_path: Path | str,
    list_run_id: str,
    output_csv: Path | str,
    selection_reason: str = "initial_capture",
    detail_run_id: Optional[str] = None,
) -> int:
    """Generate deterministic selected.csv from a completed list run and valid detail fetches."""
    raw_db = RawArchiveDB(raw_db_path, read_only=True)
    try:
        raw_db.require_completed_run(list_run_id, expected_modes=("list_full", "list_probe"))
        if detail_run_id is not None:
            raw_db.require_completed_run(detail_run_id, expected_modes=("detail_stage_b", "detail_refresh"))

        rows = raw_db.conn.execute(
            """
            SELECT
                r.document_key,
                r.run_id,
                r.query_key,
                r.page_no,
                r.row_position,
                p.payload_sha256
            FROM search_index_rows AS r
            JOIN search_pages AS p
              ON r.run_id = p.run_id
             AND r.query_key = p.query_key
             AND r.page_no = p.page_no
            WHERE r.run_id = ?
            ORDER BY r.document_key ASC, r.query_key ASC, r.page_no ASC, r.row_position ASC
            """,
            (list_run_id,),
        ).fetchall()
        if not rows:
            raise ValueError(f"No search_index_rows found for completed list_run_id={list_run_id!r}")

        chosen_list: dict[str, tuple[str, str, int, int, str]] = {}
        for document_key, run_id, qkey, page_no, row_pos, payload_sha in rows:
            if document_key not in chosen_list:
                chosen_list[document_key] = (run_id, qkey, int(page_no), int(row_pos), payload_sha)

        if detail_run_id is not None:
            detail_rows = raw_db.conn.execute(
                """
                SELECT document_key, detail_fetch_id, payload_sha256
                FROM detail_fetches
                WHERE run_id = ? AND http_status = 200 AND is_redirected_to_list = 0
                ORDER BY document_key ASC, fetched_at_utc DESC, detail_fetch_id DESC
                """,
                (detail_run_id,),
            ).fetchall()
        else:
            detail_rows = raw_db.conn.execute(
                """
                SELECT document_key, detail_fetch_id, payload_sha256
                FROM detail_fetches
                WHERE http_status = 200 AND is_redirected_to_list = 0
                ORDER BY document_key ASC, fetched_at_utc DESC, detail_fetch_id DESC
                """
            ).fetchall()

        latest_detail: dict[str, tuple[int, str]] = {}
        for document_key, fetch_id, d_sha in detail_rows:
            if document_key not in latest_detail:
                latest_detail[document_key] = (int(fetch_id), d_sha)

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=_SELECTED_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for document_key in sorted(chosen_list.keys()):
            run_id, qkey, page_no, row_pos, list_sha = chosen_list[document_key]
            det = latest_detail.get(document_key)
            writer.writerow(
                {
                    "document_key": document_key,
                    "status": "active",
                    "list_run_id": run_id,
                    "list_query_key": qkey,
                    "list_page_no": page_no,
                    "list_row_position": row_pos,
                    "list_payload_sha256": list_sha,
                    "detail_fetch_id": det[0] if det else "",
                    "detail_payload_sha256": det[1] if det else "",
                    "selection_reason": selection_reason,
                }
            )
        atomic_write_text(output_csv, buf.getvalue())
        return len(chosen_list)
    finally:
        raw_db.close()


def _detect_and_store_anomalies(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT document_key, case_title_raw, category_raw, issuing_body_raw, issuing_body_kind,
               disposition_date_raw, disposition_date_iso, applied_provisions_raw
        FROM documents
        ORDER BY document_key ASC
        """
    ).fetchall()

    document_keys = {r[0] for r in rows}
    anomalies: list[tuple[str, str, str]] = []

    for (
        document_key,
        title,
        category,
        issuing_body,
        issuing_kind,
        date_raw,
        date_iso,
        provisions_raw,
    ) in rows:
        if title.lower().startswith("test") or (provisions_raw or "").strip() == "111":
            anomalies.append(
                (document_key, "suspected_test_data", f"title={title!r}, provisions={provisions_raw!r}")
            )

        if len(document_key) >= 2 and document_key[0] in ("A", "H"):
            counterpart = ("H" if document_key[0] == "A" else "A") + document_key[1:]
            if counterpart in document_keys:
                anomalies.append(
                    (document_key, "duplicate_a_h_pair", f"counterpart={counterpart}")
                )

        if issuing_kind == "court" and category in _JFTC_ONLY_CATEGORIES:
            anomalies.append(
                (document_key, "category_court_mismatch", f"category={category!r}, issuing_body={issuing_body!r}")
            )
        elif category == "判決" and not issuing_body:
            anomalies.append(
                (document_key, "category_court_mismatch", "category='判決' with empty issuing_body_raw")
            )

        if date_raw and date_raw.strip() and date_iso is None:
            anomalies.append(
                (document_key, "unparseable_disposition_date", f"disposition_date_raw={date_raw!r}")
            )

    conn.executemany(
        "INSERT INTO document_anomalies (document_key, anomaly_code, detail_text) VALUES (?, ?, ?)",
        anomalies,
    )


def _insert_document_records(
    out_conn: sqlite3.Connection,
    document_key: str,
    status: str,
    list_run_id: str,
    list_sha: str,
    list_fetched_at: str,
    list_row: ListRow,
    detail_sha: Optional[str],
    detail_fetched_at: Optional[str],
    parsed_detail: Optional[ParsedDetailPage],
) -> None:
    decision_subtype = parsed_detail.decision_subtype_raw if parsed_detail is not None else None
    out_conn.execute(
        """
        INSERT INTO documents (
            document_key, status, detail_url, list_run_id, list_payload_sha256, list_fetched_at_utc,
            detail_payload_sha256, detail_fetched_at_utc,
            case_title_raw, category_raw, category_css_class, decision_subtype_raw,
            issuing_body_kind, issuing_body_raw, case_number_raw,
            disposition_date_raw, disposition_date_iso, applied_provisions_raw,
            disposition_summary_raw, case_summary_raw, related_remarks_raw, has_detail_body
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            document_key,
            status,
            list_row.detail_url_raw,
            list_run_id,
            list_sha,
            list_fetched_at,
            detail_sha,
            detail_fetched_at,
            list_row.case_title_raw,
            list_row.category_raw,
            list_row.category_css_class,
            decision_subtype,
            list_row.issuing_body_kind,
            list_row.issuing_body_raw,
            list_row.case_number_raw,
            list_row.disposition_date_raw,
            list_row.disposition_date_iso,
            list_row.applied_provisions_raw,
            list_row.disposition_summary_raw,
            list_row.case_summary_raw,
            list_row.related_remarks_raw,
            1 if parsed_detail is not None else 0,
        ),
    )

    for ord_i, (label, val) in enumerate(list_row.dl_fields, start=1):
        out_conn.execute(
            "INSERT INTO document_raw_fields VALUES (?, 'DC004_dl', ?, ?, ?)",
            (document_key, ord_i, label, val),
        )
    for ord_i, (label, val) in enumerate(list_row.ac_fields, start=1):
        out_conn.execute(
            "INSERT INTO document_raw_fields VALUES (?, 'DC004_ac_in', ?, ?, ?)",
            (document_key, ord_i, label, val),
        )
    for ord_i, att in enumerate(list_row.attachments, start=1):
        out_conn.execute(
            "INSERT INTO document_attachments VALUES (?, ?, ?, ?, ?)",
            (document_key, ord_i, att.attachment_kind, att.url_raw, att.size_text_raw),
        )
    if parsed_detail is not None:
        out_conn.execute(
            """
            INSERT INTO document_detail_bodies (
                document_key, detail_title_raw, detail_applied_provisions_raw,
                detail_case_number_raw, decision_subtype_raw, body_text_raw, body_sha256
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_key,
                parsed_detail.detail_title_raw,
                parsed_detail.detail_applied_provisions_raw,
                parsed_detail.detail_case_number_raw,
                parsed_detail.decision_subtype_raw,
                parsed_detail.body_text_raw,
                parsed_detail.body_sha256,
            ),
        )


def build_parsed_database(
    raw_db_path: Path | str,
    selected_csv_path: Path | str,
    output_db_path: Path | str,
    built_at_utc: Optional[str] = None,
) -> dict[str, int]:
    """Atomically build a clean snk-parsed.sqlite3 strictly from snk-raw.sqlite3 + selected.csv."""
    raw_path = Path(raw_db_path)
    sel_path = Path(selected_csv_path)
    out_path = Path(output_db_path)

    if not raw_path.is_file():
        raise FileNotFoundError(f"Raw archive DB not found: {raw_path}")
    if not sel_path.is_file():
        raise FileNotFoundError(f"selected.csv not found: {sel_path}")
    if out_path.exists():
        raise FileExistsError(f"Output DB already exists (clean build required): {out_path}")

    with sel_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != _SELECTED_COLUMNS:
            raise ValueError(f"Invalid selected.csv columns: {reader.fieldnames}")
        manifest_rows = sorted(reader, key=lambda r: r["document_key"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(f".{out_path.name}.tmp.{os.getpid()}")
    if tmp_path.exists():
        tmp_path.unlink()

    timestamp = built_at_utc or utc_now()
    raw_db = RawArchiveDB(raw_path, read_only=True)
    out_conn: Optional[sqlite3.Connection] = None
    try:
        out_conn = sqlite3.connect(tmp_path)
        out_conn.execute("PRAGMA foreign_keys = ON")
        out_conn.executescript(_PARSED_SCHEMA_PATH.read_text(encoding="utf-8"))

        parsed_page_cache: dict[str, ParsedListPage] = {}
        active_count = 0
        detail_count = 0

        for m in manifest_rows:
            document_key = m["document_key"]
            status = m["status"]
            list_run_id = m["list_run_id"]
            list_qkey = m["list_query_key"]
            list_page_no = int(m["list_page_no"])
            list_row_pos = int(m["list_row_position"])
            list_sha = m["list_payload_sha256"]

            sp = raw_db.conn.execute(
                """
                SELECT fetched_at_utc, payload_sha256
                FROM search_pages
                WHERE run_id = ? AND query_key = ? AND page_no = ?
                """,
                (list_run_id, list_qkey, list_page_no),
            ).fetchone()
            if sp is None or sp[1] != list_sha:
                raise ValueError(f"selected.csv mismatch for document_key={document_key}: search_page not found or sha mismatch")
            list_fetched_at = sp[0]

            if list_sha not in parsed_page_cache:
                parsed_page_cache[list_sha] = parse_list_page(raw_db.load_raw_payload(list_sha))
            parsed_page = parsed_page_cache[list_sha]

            if list_row_pos < 1 or list_row_pos > len(parsed_page.rows):
                raise ValueError(f"document_key={document_key}: invalid list_row_position={list_row_pos}")
            list_row = parsed_page.rows[list_row_pos - 1]
            if list_row.document_key != document_key:
                raise ValueError(
                    f"document_key mismatch at ({list_run_id}, {list_qkey}, p{list_page_no}, row{list_row_pos}): "
                    f"expected {document_key}, got {list_row.document_key}"
                )

            detail_sha = (m["detail_payload_sha256"] or "").strip() or None
            detail_fetch_id_str = (m["detail_fetch_id"] or "").strip()
            if bool(detail_sha) != bool(detail_fetch_id_str):
                raise ValueError(
                    f"Inconsistent detail columns in selected.csv for document_key={document_key}: "
                    f"detail_fetch_id={detail_fetch_id_str!r}, detail_payload_sha256={detail_sha!r}"
                )

            detail_fetched_at: Optional[str] = None
            parsed_detail: Optional[ParsedDetailPage] = None
            if detail_sha:
                if not detail_fetch_id_str.isdigit():
                    raise ValueError(f"Invalid detail_fetch_id={detail_fetch_id_str!r} for document_key={document_key}")
                df = raw_db.conn.execute(
                    """
                    SELECT fetched_at_utc, payload_sha256, document_key, is_redirected_to_list
                    FROM detail_fetches
                    WHERE detail_fetch_id = ?
                    """,
                    (int(detail_fetch_id_str),),
                ).fetchone()
                if df is None or df[1] != detail_sha or df[2] != document_key or df[3] != 0:
                    raise ValueError(f"Invalid detail_fetch reference in selected.csv for document_key={document_key}")
                detail_fetched_at = df[0]
                parsed_detail = parse_detail_page(raw_db.load_raw_payload(detail_sha), expected_document_key=document_key)
                detail_count += 1

            _insert_document_records(
                out_conn=out_conn,
                document_key=document_key,
                status=status,
                list_run_id=list_run_id,
                list_sha=list_sha,
                list_fetched_at=list_fetched_at,
                list_row=list_row,
                detail_sha=detail_sha,
                detail_fetched_at=detail_fetched_at,
                parsed_detail=parsed_detail,
            )
            if status == "active":
                active_count += 1

        _detect_and_store_anomalies(out_conn)
        anomaly_count = out_conn.execute("SELECT COUNT(*) FROM document_anomalies").fetchone()[0]

        meta = {
            "schema_version": "2",
            "parser_version": __version__,
            "built_at_utc": timestamp,
            "raw_db_sha256": _file_sha256(raw_path),
            "selected_csv_sha256": _file_sha256(sel_path),
            "document_count": str(len(manifest_rows)),
            "active_doc_count": str(active_count),
            "detail_body_count": str(detail_count),
            "anomaly_count": str(anomaly_count),
        }
        out_conn.executemany("INSERT INTO build_metadata (key, value) VALUES (?, ?)", meta.items())
        out_conn.commit()
        out_conn.close()
        out_conn = None

        os.replace(tmp_path, out_path)
        return {
            "document_count": len(manifest_rows),
            "active_doc_count": active_count,
            "detail_body_count": detail_count,
            "anomaly_count": anomaly_count,
        }
    except BaseException:
        if out_conn is not None:
            out_conn.close()
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    finally:
        raw_db.close()
