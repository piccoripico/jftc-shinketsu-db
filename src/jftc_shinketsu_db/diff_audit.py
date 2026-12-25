"""List-run diff audit (added / removed review queue / changed)."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path

from ._io_utils import atomic_write_text
from .raw_db import RawArchiveDB


@dataclass(frozen=True)
class ListRunDiff:
    prev_run_id: str
    curr_run_id: str
    prev_doc_count: int
    curr_doc_count: int
    added_document_keys: list[str]
    removed_document_keys: list[str]
    changed_document_keys: list[str]


def _load_run_doc_hashes(raw_db: RawArchiveDB, run_id: str) -> dict[str, str]:
    raw_db.require_completed_run(run_id, expected_modes=("list_full", "list_probe"))
    rows = raw_db.conn.execute(
        """
        SELECT document_key, row_text_sha256
        FROM search_index_rows
        WHERE run_id = ?
        ORDER BY document_key ASC, query_key ASC, page_no ASC, row_position ASC
        """,
        (run_id,),
    ).fetchall()
    result: dict[str, str] = {}
    for document_key, row_hash in rows:
        if document_key not in result:
            result[document_key] = row_hash
    return result


def diff_list_runs(raw_db_path: Path | str, prev_run_id: str, curr_run_id: str) -> ListRunDiff:
    raw_db = RawArchiveDB(raw_db_path, read_only=True)
    try:
        prev_map = _load_run_doc_hashes(raw_db, prev_run_id)
        curr_map = _load_run_doc_hashes(raw_db, curr_run_id)
    finally:
        raw_db.close()

    prev_ids = set(prev_map.keys())
    curr_ids = set(curr_map.keys())
    added = sorted(curr_ids - prev_ids)
    removed = sorted(prev_ids - curr_ids)
    changed = sorted(d for d in (prev_ids & curr_ids) if prev_map[d] != curr_map[d])

    return ListRunDiff(
        prev_run_id=prev_run_id,
        curr_run_id=curr_run_id,
        prev_doc_count=len(prev_map),
        curr_doc_count=len(curr_map),
        added_document_keys=added,
        removed_document_keys=removed,
        changed_document_keys=changed,
    )


def write_diff_reports(diff: ListRunDiff, output_dir: Path | str) -> None:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    summary = {
        "prev_run_id": diff.prev_run_id,
        "curr_run_id": diff.curr_run_id,
        "prev_doc_count": diff.prev_doc_count,
        "curr_doc_count": diff.curr_doc_count,
        "added_count": len(diff.added_document_keys),
        "removed_count": len(diff.removed_document_keys),
        "changed_count": len(diff.changed_document_keys),
        "added_document_keys": diff.added_document_keys,
        "removed_document_keys": diff.removed_document_keys,
        "changed_document_keys": diff.changed_document_keys,
    }
    atomic_write_text(
        out / "diff_summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
    )

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["document_key", "prev_run_id", "curr_run_id", "review_status", "notes"])
    for document_key in diff.removed_document_keys:
        writer.writerow([document_key, diff.prev_run_id, diff.curr_run_id, "pending_review", ""])
    atomic_write_text(out / "removed_review_queue.csv", buf.getvalue())
