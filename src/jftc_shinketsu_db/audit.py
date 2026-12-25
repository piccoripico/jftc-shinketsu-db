"""Full post-Stage-B build and data quality auditor (strictly read-only)."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from lxml import html

from ._io_utils import connect_sqlite_readonly
from .list_parser import DC005_URL_PREFIX, SNK_HOST_PREFIX, is_valid_document_key
from .public_export import PUBLIC_DOCUMENT_KEYS, PUBLIC_SCHEMA_VERSION
from .raw_db import RawArchiveDB


def _audit_stage_a(raw_conn: sqlite3.Connection, list_run_id: str) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    run_row = raw_conn.execute(
        "SELECT mode, status, notes FROM crawl_runs WHERE run_id = ?",
        (list_run_id,),
    ).fetchone()
    if run_row is None:
        return {"run_id": list_run_id, "found": False}, [f"Stage A run_id not found: {list_run_id}"]

    page_stats = raw_conn.execute(
        """
        SELECT COUNT(*), COUNT(DISTINCT payload_sha256), COALESCE(SUM(row_count_parsed), 0),
               MIN(total_hits_reported), MAX(total_hits_reported)
        FROM search_pages
        WHERE run_id = ?
        """,
        (list_run_id,),
    ).fetchone()
    row_stats = raw_conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT document_key) FROM search_index_rows WHERE run_id = ?",
        (list_run_id,),
    ).fetchone()
    fk_errors = len(raw_conn.execute("PRAGMA foreign_key_check").fetchall())

    page_cnt, distinct_sha, sum_rows, min_hits, max_hits = page_stats
    row_cnt, distinct_docs = row_stats

    if run_row[1] != "completed":
        issues.append(f"Stage A status is not completed: {run_row[1]}")
    if page_cnt == 0 or page_cnt != distinct_sha:
        issues.append(f"Stage A duplicate/missing page HTML: pages={page_cnt}, distinct_sha={distinct_sha}")
    if min_hits != max_hits or sum_rows != max_hits:
        issues.append(
            f"Stage A row count mismatch: sum_rows={sum_rows}, hits_range=({min_hits}, {max_hits})"
        )
    if row_cnt != distinct_docs:
        issues.append(f"Stage A duplicate document_key in list run: rows={row_cnt}, distinct={distinct_docs}")
    if fk_errors != 0:
        issues.append(f"Raw DB foreign_key_check errors: {fk_errors}")

    return (
        {
            "run_id": list_run_id,
            "mode": run_row[0],
            "status": run_row[1],
            "notes": run_row[2],
            "page_count": int(page_cnt),
            "distinct_payload_sha256_count": int(distinct_sha),
            "sum_rows_parsed": int(sum_rows),
            "min_total_hits_reported": int(min_hits) if min_hits is not None else None,
            "max_total_hits_reported": int(max_hits) if max_hits is not None else None,
            "index_row_count": int(row_cnt),
            "distinct_document_key_count": int(distinct_docs),
            "raw_fk_errors": fk_errors,
        },
        issues,
    )


def _audit_stage_b(
    raw_conn: sqlite3.Connection,
    list_run_id: str,
    detail_run_id: Optional[str],
) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    target_keys = {
        str(r[0])
        for r in raw_conn.execute(
            "SELECT DISTINCT document_key FROM search_index_rows WHERE run_id = ?",
            (list_run_id,),
        ).fetchall()
    }

    if detail_run_id:
        run_row = raw_conn.execute(
            "SELECT mode, status, notes FROM crawl_runs WHERE run_id = ?",
            (detail_run_id,),
        ).fetchone()
        if run_row is None:
            return {"run_id": detail_run_id, "found": False}, [
                f"Stage B detail_run_id not found: {detail_run_id}"
            ]
        fetch_rows = raw_conn.execute(
            """
            SELECT document_key, http_status, is_redirected_to_list
            FROM detail_fetches
            WHERE run_id = ?
            ORDER BY fetched_at_utc DESC, detail_fetch_id DESC
            """,
            (detail_run_id,),
        ).fetchall()
        run_meta = {"run_id": detail_run_id, "mode": run_row[0], "status": run_row[1], "notes": run_row[2]}
    else:
        fetch_rows = raw_conn.execute(
            """
            SELECT document_key, http_status, is_redirected_to_list
            FROM detail_fetches
            ORDER BY fetched_at_utc DESC, detail_fetch_id DESC
            """
        ).fetchall()
        run_meta = {"run_id": None, "mode": "all_detail_fetches", "status": None, "notes": None}

    latest_by_doc: dict[str, tuple[int, int]] = {}
    for document_key, status, is_redir in fetch_rows:
        k = str(document_key)
        if k in target_keys and k not in latest_by_doc:
            latest_by_doc[k] = (int(status), int(is_redir))

    ok_docs = [k for k, (st, redir) in latest_by_doc.items() if st == 200 and redir == 0]
    redirected_docs = sorted(k for k, (st, redir) in latest_by_doc.items() if st == 200 and redir == 1)
    non_200_docs = sorted(k for k, (st, _redir) in latest_by_doc.items() if st != 200)
    missing_docs = sorted(target_keys - set(latest_by_doc.keys()))

    if detail_run_id is not None:
        if run_meta["status"] != "completed":
            issues.append(f"Stage B status is not completed: {run_meta['status']}")
        if missing_docs:
            issues.append(f"Stage B missing detail fetches: {len(missing_docs)} document_keys")
        if non_200_docs:
            issues.append(f"Stage B non-200 detail fetches: {len(non_200_docs)} document_keys")

    return (
        {
            **run_meta,
            "target_document_key_count": len(target_keys),
            "fetched_document_key_count": len(latest_by_doc),
            "ok_detail_count": len(ok_docs),
            "redirected_to_list_count": len(redirected_docs),
            "redirected_document_keys_sample": redirected_docs[:20],
            "non_200_count": len(non_200_docs),
            "non_200_document_keys_sample": non_200_docs[:20],
            "missing_document_key_count": len(missing_docs),
            "missing_document_keys_sample": missing_docs[:20],
        },
        issues,
    )


def _audit_parsed_db(parsed_conn: sqlite3.Connection) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    fk_errors = len(parsed_conn.execute("PRAGMA foreign_key_check").fetchall())
    if fk_errors != 0:
        issues.append(f"Parsed DB foreign_key_check errors: {fk_errors}")

    build_meta = dict(
        parsed_conn.execute("SELECT key, value FROM build_metadata ORDER BY key").fetchall()
    )
    doc_count = int(parsed_conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
    detail_body_count = int(
        parsed_conn.execute("SELECT COUNT(*) FROM document_detail_bodies").fetchone()[0]
    )

    cat_breakdown = [
        {"category_raw": r[0], "issuing_body_kind": r[1], "count": int(r[2])}
        for r in parsed_conn.execute(
            """
            SELECT category_raw, issuing_body_kind, COUNT(*)
            FROM documents
            GROUP BY category_raw, issuing_body_kind
            ORDER BY COUNT(*) DESC, category_raw ASC
            """
        ).fetchall()
    ]
    subtype_breakdown = [
        {"decision_subtype_raw": r[0], "count": int(r[1])}
        for r in parsed_conn.execute(
            """
            SELECT COALESCE(decision_subtype_raw, ''), COUNT(*)
            FROM documents
            GROUP BY COALESCE(decision_subtype_raw, '')
            ORDER BY COUNT(*) DESC, COALESCE(decision_subtype_raw, '') ASC
            """
        ).fetchall()
    ]
    anomaly_counts = {
        str(r[0]): int(r[1])
        for r in parsed_conn.execute(
            "SELECT anomaly_code, COUNT(*) FROM document_anomalies GROUP BY anomaly_code ORDER BY anomaly_code"
        ).fetchall()
    }
    mismatch_reconciliation = [
        {
            "document_key": r[0],
            "category_raw": r[1],
            "issuing_body_raw": r[2],
            "case_number_raw": r[3],
            "disposition_date_iso": r[4],
            "decision_subtype_raw": r[5],
        }
        for r in parsed_conn.execute(
            """
            SELECT d.document_key, d.category_raw, d.issuing_body_raw, d.case_number_raw,
                   d.disposition_date_iso, d.decision_subtype_raw
            FROM document_anomalies a
            JOIN documents d ON a.document_key = d.document_key
            WHERE a.anomaly_code = 'category_court_mismatch'
            ORDER BY d.document_key ASC
            """
        ).fetchall()
    ]

    return (
        {
            "parsed_fk_errors": fk_errors,
            "build_metadata": build_meta,
            "document_count": doc_count,
            "detail_body_count": detail_body_count,
            "category_x_issuing_body_kind": cat_breakdown,
            "decision_subtype_distribution": subtype_breakdown,
            "anomaly_counts": anomaly_counts,
            "category_court_mismatch_reconciliation": mismatch_reconciliation,
        },
        issues,
    )


def _audit_ah_pairs(parsed_conn: sqlite3.Connection) -> dict[str, Any]:
    pair_rows = parsed_conn.execute(
        """
        SELECT
            a.document_key,
            h.document_key,
            CASE WHEN a.case_title_raw = h.case_title_raw
                  AND COALESCE(a.case_number_raw, '') = COALESCE(h.case_number_raw, '')
                  AND COALESCE(a.disposition_date_raw, '') = COALESCE(h.disposition_date_raw, '')
                  AND COALESCE(a.applied_provisions_raw, '') = COALESCE(h.applied_provisions_raw, '')
                  AND COALESCE(a.disposition_summary_raw, '') = COALESCE(h.disposition_summary_raw, '')
                  AND COALESCE(a.case_summary_raw, '') = COALESCE(h.case_summary_raw, '')
                  AND COALESCE(a.related_remarks_raw, '') = COALESCE(h.related_remarks_raw, '')
                  AND a.category_raw = h.category_raw
                  AND a.issuing_body_raw = h.issuing_body_raw
                 THEN 1 ELSE 0 END AS meta_match,
            ba.body_sha256,
            bh.body_sha256,
            EXISTS(SELECT 1 FROM document_attachments x WHERE x.document_key = a.document_key) AS a_has_pdf,
            EXISTS(SELECT 1 FROM document_attachments x WHERE x.document_key = h.document_key) AS h_has_pdf
        FROM documents a
        JOIN documents h ON substr(a.document_key, 2) = substr(h.document_key, 2)
        LEFT JOIN document_detail_bodies ba ON ba.document_key = a.document_key
        LEFT JOIN document_detail_bodies bh ON bh.document_key = h.document_key
        WHERE substr(a.document_key, 1, 1) = 'A' AND substr(h.document_key, 1, 1) = 'H'
        ORDER BY a.document_key ASC
        """
    ).fetchall()

    meta_exact = 0
    both_have_body = 0
    body_exact = 0
    a_has_pdf = 0
    h_has_pdf = 0
    body_mismatches: list[dict[str, Any]] = []
    one_side_missing_body: list[dict[str, Any]] = []

    for a_key, h_key, m_match, sha_a, sha_h, a_pdf, h_pdf in pair_rows:
        meta_exact += int(m_match)
        a_has_pdf += int(a_pdf)
        h_has_pdf += int(h_pdf)
        if sha_a is not None and sha_h is not None:
            both_have_body += 1
            if sha_a == sha_h:
                body_exact += 1
            else:
                body_mismatches.append(
                    {
                        "a_document_key": a_key,
                        "h_document_key": h_key,
                        "a_body_sha256": sha_a,
                        "h_body_sha256": sha_h,
                    }
                )
        elif sha_a is not None or sha_h is not None:
            one_side_missing_body.append(
                {
                    "a_document_key": a_key,
                    "h_document_key": h_key,
                    "a_body_sha256": sha_a,
                    "h_body_sha256": sha_h,
                }
            )

    a_only_rows = parsed_conn.execute(
        """
        SELECT a.document_key, a.disposition_date_iso, a.case_number_raw, a.case_title_raw,
               EXISTS(
                   SELECT 1 FROM documents h
                   WHERE substr(h.document_key, 1, 1) = 'H'
                     AND h.disposition_date_iso = a.disposition_date_iso
                     AND COALESCE(h.case_number_raw, '') = COALESCE(a.case_number_raw, '')
                     AND COALESCE(a.case_number_raw, '') != ''
               ) AS has_same_date_case_h
        FROM documents a
        WHERE substr(a.document_key, 1, 1) = 'A'
          AND NOT EXISTS (SELECT 1 FROM documents h WHERE h.document_key = 'H' || substr(a.document_key, 2))
        ORDER BY a.document_key ASC
        """
    ).fetchall()

    return {
        "total_pairs": len(pair_rows),
        "meta_exact_match": meta_exact,
        "both_have_body_count": both_have_body,
        "body_sha_exact_match": body_exact,
        "body_sha_mismatch_count": len(body_mismatches),
        "body_sha_mismatch_pairs": body_mismatches[:50],
        "one_side_missing_body_count": len(one_side_missing_body),
        "one_side_missing_body_pairs": one_side_missing_body[:50],
        "a_has_pdf_count": a_has_pdf,
        "h_has_pdf_count": h_has_pdf,
        "a_only_count": len(a_only_rows),
        "a_only_records": [
            {
                "document_key": r[0],
                "disposition_date_iso": r[1],
                "case_number_raw": r[2],
                "case_title_raw": r[3],
                "has_same_date_case_h": bool(r[4]),
            }
            for r in a_only_rows
        ],
    }


def _audit_dc005_dl_area(raw_db: RawArchiveDB, parsed_conn: sqlite3.Connection) -> dict[str, Any]:
    att_rows = parsed_conn.execute("SELECT document_key, url_raw FROM document_attachments").fetchall()
    att_by_doc: dict[str, set[str]] = {}
    for document_key, url in att_rows:
        att_by_doc.setdefault(str(document_key), set()).add(str(url).strip())

    detail_docs = parsed_conn.execute(
        """
        SELECT document_key, detail_payload_sha256
        FROM documents
        WHERE detail_payload_sha256 IS NOT NULL
        ORDER BY document_key ASC
        """
    ).fetchall()

    checked = 0
    with_dl_links = 0
    dc005_only_samples: list[dict[str, Any]] = []
    dc004_only_count = 0

    for document_key, payload_sha in detail_docs:
        checked += 1
        raw_bytes = raw_db.load_raw_payload(str(payload_sha))
        tree = html.fromstring(raw_bytes.decode("utf-8"))
        dl_links = {
            href.strip()
            for href in tree.xpath('//div[contains(@class, "dl_area")]//a/@href')
            if href and href.strip()
        }
        if dl_links:
            with_dl_links += 1
        dc004_links = att_by_doc.get(str(document_key), set())
        only_in_dc005 = sorted(dl_links - dc004_links)
        only_in_dc004 = sorted(dc004_links - dl_links)
        if only_in_dc005:
            dc005_only_samples.append({"document_key": str(document_key), "urls": only_in_dc005})
        if only_in_dc004:
            dc004_only_count += 1

    return {
        "checked_detail_docs": checked,
        "docs_with_dl_area_links": with_dl_links,
        "dc005_only_link_doc_count": len(dc005_only_samples),
        "dc005_only_link_samples": dc005_only_samples[:20],
        "dc004_only_link_doc_count": dc004_only_count,
    }


def _audit_public_boundary(
    parsed_conn: sqlite3.Connection,
    public_json_gz: Path,
) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    if not public_json_gz.is_file():
        return {"checked": False, "passed": False}, [f"Public JSON not found: {public_json_gz}"]

    gz_bytes = public_json_gz.read_bytes()
    json_bytes = gzip.decompress(gz_bytes)
    payload_text = json_bytes.decode("utf-8")
    payload = json.loads(payload_text)
    pub_docs = payload.get("documents", [])
    summary = payload.get("public_export_summary") or {}
    parsed_body_flags = {
        str(r[0]): bool(r[1])
        for r in parsed_conn.execute("SELECT document_key, has_detail_body FROM documents").fetchall()
    }
    parsed_doc_count = len(parsed_body_flags)

    # 1. Manifest verification
    manifest_ok = True
    manifest_path = public_json_gz.parent / "manifest.json"
    if not manifest_path.is_file():
        manifest_ok = False
        issues.append(f"manifest.json not found alongside {public_json_gz}")
    else:
        mf = json.loads(manifest_path.read_text(encoding="utf-8"))
        mp = mf.get("payload") or {}
        if mf.get("schema_version") != PUBLIC_SCHEMA_VERSION:
            manifest_ok = False
            issues.append(f"manifest schema_version mismatch: {mf.get('schema_version')}")
        if mf.get("document_count") != len(pub_docs):
            manifest_ok = False
            issues.append(f"manifest document_count mismatch: {mf.get('document_count')} vs {len(pub_docs)}")
        if mp.get("file") != public_json_gz.name:
            manifest_ok = False
            issues.append(f"manifest payload.file mismatch: {mp.get('file')} vs {public_json_gz.name}")
        if mp.get("gzip_bytes") != len(gz_bytes):
            manifest_ok = False
            issues.append(f"manifest gzip_bytes mismatch: {mp.get('gzip_bytes')} vs {len(gz_bytes)}")
        if mp.get("json_bytes") != len(json_bytes):
            manifest_ok = False
            issues.append(f"manifest json_bytes mismatch: {mp.get('json_bytes')} vs {len(json_bytes)}")
        if mp.get("sha256") != hashlib.sha256(gz_bytes).hexdigest():
            manifest_ok = False
            issues.append("manifest payload.sha256 mismatch")
        if mp.get("json_sha256") != hashlib.sha256(json_bytes).hexdigest():
            manifest_ok = False
            issues.append("manifest payload.json_sha256 mismatch")

    # 2. Summary reconciliation
    src_cnt = summary.get("source_document_count")
    excl_cnt = summary.get("excluded_document_count", 0)
    merged_cnt = summary.get("merged_exact_ah_duplicate_count", 0)
    exp_cnt = summary.get("exported_document_count")
    summary_ok = (
        payload.get("schema_version") == PUBLIC_SCHEMA_VERSION
        and src_cnt == parsed_doc_count
        and exp_cnt == len(pub_docs)
        and (src_cnt - excl_cnt - merged_cnt) == len(pub_docs)
    )
    if not summary_ok:
        issues.append(
            f"Public export summary mismatch: parsed={parsed_doc_count}, summary={summary}, actual_docs={len(pub_docs)}"
        )

    # 3. Strict field allowlist + identifier/URL/observability flag verification across 100% of documents
    unexpected_keys: set[str] = set()
    missing_keys: set[str] = set()
    has_body_key = False
    identifier_and_url_ok = True
    observability_flags_ok = True
    seen_primary_keys: set[str] = set()
    seen_alt_keys: set[str] = set()
    actual_with_pdf = 0
    actual_with_detail_body = 0

    for d in pub_docs:
        dkeys = set(d.keys())
        if "body_text_raw" in dkeys:
            has_body_key = True
        unexpected_keys.update(dkeys - PUBLIC_DOCUMENT_KEYS)
        missing_keys.update(PUBLIC_DOCUMENT_KEYS - dkeys)

        dk = d.get("document_key")
        if not isinstance(dk, str) or not is_valid_document_key(dk):
            identifier_and_url_ok = False
            issues.append(f"Invalid document_key in public JSON: {dk!r}")
        else:
            if dk in seen_primary_keys:
                identifier_and_url_ok = False
                issues.append(f"Duplicate document_key in public JSON: {dk!r}")
            seen_primary_keys.add(dk)

            expected_url = f"{DC005_URL_PREFIX}{dk}"
            if d.get("detail_url") != expected_url:
                identifier_and_url_ok = False
                issues.append(
                    f"detail_url mismatch for {dk}: expected={expected_url!r}, actual={d.get('detail_url')!r}"
                )

        alts = d.get("alternate_document_keys")
        if not isinstance(alts, list):
            identifier_and_url_ok = False
            issues.append(f"{dk}: alternate_document_keys is not a list")
        else:
            for ak in alts:
                if not isinstance(ak, str) or not is_valid_document_key(ak):
                    identifier_and_url_ok = False
                    issues.append(f"{dk}: invalid alternate_document_key={ak!r}")
                elif ak in seen_alt_keys:
                    identifier_and_url_ok = False
                    issues.append(f"Duplicate alternate_document_key={ak!r}")
                else:
                    seen_alt_keys.add(ak)

        atts = d.get("attachments")
        if not isinstance(atts, list):
            identifier_and_url_ok = False
            observability_flags_ok = False
            issues.append(f"{dk}: attachments is not a list")
        else:
            for att in atts:
                aurl = att.get("url") if isinstance(att, dict) else None
                if not isinstance(aurl, str) or not aurl.startswith(SNK_HOST_PREFIX):
                    identifier_and_url_ok = False
                    issues.append(f"{dk}: invalid attachment URL={aurl!r}")

            has_pdf = d.get("has_pdf")
            if type(has_pdf) is not bool or has_pdf != (len(atts) > 0):
                observability_flags_ok = False
                issues.append(f"{dk}: has_pdf={has_pdf!r} inconsistent with attachments count={len(atts)}")
            elif has_pdf:
                actual_with_pdf += 1

        has_detail_body = d.get("has_detail_body")
        if type(has_detail_body) is not bool:
            observability_flags_ok = False
            issues.append(f"{dk}: has_detail_body is not bool: {has_detail_body!r}")
        else:
            if isinstance(dk, str) and dk in parsed_body_flags and has_detail_body != parsed_body_flags[dk]:
                observability_flags_ok = False
                issues.append(
                    f"{dk}: has_detail_body={has_detail_body!r} mismatches parsed DB={parsed_body_flags[dk]!r}"
                )
            if has_detail_body:
                actual_with_detail_body += 1

    overlap_keys = seen_primary_keys & seen_alt_keys
    if overlap_keys:
        identifier_and_url_ok = False
        issues.append(f"document_key overlaps with alternate_document_keys: {sorted(overlap_keys)[:10]}")

    if (
        summary.get("documents_with_pdf_count") != actual_with_pdf
        or summary.get("documents_with_detail_body_count") != actual_with_detail_body
    ):
        observability_flags_ok = False
        issues.append(
            f"Observability summary count mismatch: summary=({summary.get('documents_with_pdf_count')}, "
            f"{summary.get('documents_with_detail_body_count')}), actual=({actual_with_pdf}, {actual_with_detail_body})"
        )

    if has_body_key:
        issues.append("Public JSON contains forbidden 'body_text_raw' field")
    if unexpected_keys:
        issues.append(f"Public JSON documents contain non-whitelisted keys: {sorted(unexpected_keys)}")
    if missing_keys:
        issues.append(f"Public JSON documents missing required keys: {sorted(missing_keys)}")

    # 3.5. Law catalog referential integrity & citation audit
    law_catalog = payload.get("law_catalog")
    law_catalog_ok = isinstance(law_catalog, list)
    catalog_keys: set[tuple[str, str]] = set()
    if law_catalog_ok:
        for entry in law_catalog:
            lk = entry.get("law_key") if isinstance(entry, dict) else None
            if not isinstance(lk, list) or len(lk) != 2:
                law_catalog_ok = False
                issues.append(f"Invalid law_catalog entry: {entry!r}")
                continue
            kt = (str(lk[0]), str(lk[1]))
            if kt in catalog_keys:
                law_catalog_ok = False
                issues.append(f"Duplicate law_key in law_catalog: {lk!r}")
            catalog_keys.add(kt)
    else:
        issues.append("Public JSON missing law_catalog list")

    dangling_keys: set[tuple[str, str]] = set()
    unresolved_law_samples: list[dict[str, Any]] = []
    unstructured_prov_samples: list[dict[str, Any]] = []
    actual_total_cits = 0
    actual_unres_cits = 0
    actual_unstr_cits = 0

    for d in pub_docs:
        cits = d.get("applied_provisions_citations")
        if not isinstance(cits, list):
            law_catalog_ok = False
            issues.append(f"document_key={d.get('document_key')}: applied_provisions_citations is not a list")
            continue
        for cit in cits:
            actual_total_cits += 1
            lk = (cit.get("layer_1_cited_law") or {}).get("law_key")
            if lk is None:
                actual_unres_cits += 1
                if len(unresolved_law_samples) < 30:
                    unresolved_law_samples.append(
                        {
                            "document_key": d.get("document_key"),
                            "applied_provisions_raw": d.get("applied_provisions_raw"),
                            "citation_text": (cit.get("layer_1_cited_law") or {}).get("citation_text"),
                        }
                    )
            else:
                kt = (str(lk[0]), str(lk[1]))
                if kt not in catalog_keys:
                    dangling_keys.add(kt)
            l3 = cit.get("layer_3_provision")
            if isinstance(l3, dict) and "unstructured" in l3:
                actual_unstr_cits += 1
                if len(unstructured_prov_samples) < 30:
                    unstructured_prov_samples.append(
                        {
                            "document_key": d.get("document_key"),
                            "applied_provisions_raw": d.get("applied_provisions_raw"),
                            "unstructured_raw": l3["unstructured"].get("raw"),
                        }
                    )

    if dangling_keys:
        law_catalog_ok = False
        issues.append(f"Citations reference law_keys absent from law_catalog: {sorted(dangling_keys)[:10]}")
    if (
        summary.get("law_catalog_count") != len(catalog_keys)
        or summary.get("total_citation_count") != actual_total_cits
        or summary.get("unresolved_law_citation_count") != actual_unres_cits
        or summary.get("unstructured_provision_citation_count") != actual_unstr_cits
    ):
        law_catalog_ok = False
        issues.append(
            f"Citation summary mismatch: summary={summary}, "
            f"actual=(catalog={len(catalog_keys)}, total={actual_total_cits}, unres={actual_unres_cits}, unstr={actual_unstr_cits})"
        )

    # 4. Sampled DC005 body text non-leakage check
    body_rows = parsed_conn.execute(
        """
        SELECT b.document_key, b.body_text_raw,
               COALESCE(d.disposition_summary_raw, '') || COALESCE(d.case_summary_raw, '') || COALESCE(d.related_remarks_raw, '')
        FROM document_detail_bodies b
        JOIN documents d ON d.document_key = b.document_key
        WHERE length(b.body_text_raw) >= 120
        ORDER BY b.document_key ASC
        LIMIT 20
        """
    ).fetchall()

    leaked_body_keys: list[str] = []
    for document_key, body_text, summaries in body_rows:
        mid = len(body_text) // 2
        probe = body_text[mid : mid + 40].strip()
        if len(probe) >= 20 and probe not in summaries and probe in payload_text:
            leaked_body_keys.append(str(document_key))

    if leaked_body_keys:
        issues.append(f"Public JSON leaked DC005 body snippets for: {leaked_body_keys[:5]}")

    passed = (
        manifest_ok
        and summary_ok
        and identifier_and_url_ok
        and observability_flags_ok
        and law_catalog_ok
        and (not has_body_key)
        and (not unexpected_keys)
        and (not missing_keys)
        and (not leaked_body_keys)
    )
    return (
        {
            "checked": True,
            "passed": passed,
            "manifest_verified": manifest_ok,
            "summary_verified": summary_ok,
            "identifier_and_url_verified": identifier_and_url_ok,
            "observability_flags_verified": observability_flags_ok,
            "law_catalog_verified": law_catalog_ok,
            "unresolved_law_samples": unresolved_law_samples,
            "unstructured_provision_samples": unstructured_prov_samples,
            "public_document_count": len(pub_docs),
            "parsed_document_count": parsed_doc_count,
            "public_export_summary": summary,
            "has_forbidden_body_key": has_body_key,
            "unexpected_keys": sorted(unexpected_keys),
            "missing_keys": sorted(missing_keys),
            "leaked_body_sample_document_keys": leaked_body_keys,
        },
        issues,
    )


def run_full_audit(
    raw_db_path: Path | str,
    parsed_db_path: Path | str,
    list_run_id: str,
    detail_run_id: Optional[str] = None,
    public_json_gz: Optional[Path | str] = None,
) -> dict[str, Any]:
    """Run comprehensive read-only audit across snk-raw.sqlite3, snk-parsed.sqlite3, and public export."""
    raw_db = RawArchiveDB(raw_db_path, read_only=True)
    parsed_conn = connect_sqlite_readonly(parsed_db_path)
    try:
        blocking_issues: list[str] = []

        stage_a, issues_a = _audit_stage_a(raw_db.conn, list_run_id)
        blocking_issues.extend(issues_a)

        stage_b, issues_b = _audit_stage_b(raw_db.conn, list_run_id, detail_run_id)
        blocking_issues.extend(issues_b)

        parsed_info, issues_p = _audit_parsed_db(parsed_conn)
        blocking_issues.extend(issues_p)

        ah_pairs = _audit_ah_pairs(parsed_conn)
        dl_area = _audit_dc005_dl_area(raw_db, parsed_conn)

        if public_json_gz is not None:
            public_boundary, issues_pub = _audit_public_boundary(parsed_conn, Path(public_json_gz))
            blocking_issues.extend(issues_pub)
        else:
            public_boundary = {"checked": False, "passed": None}

        return {
            "status": "GO" if not blocking_issues else "NO-GO",
            "blocking_issues": blocking_issues,
            "stage_a": stage_a,
            "stage_b": stage_b,
            "parsed_db": parsed_info,
            "ah_pairs": ah_pairs,
            "dc005_dl_area": dl_area,
            "public_boundary": public_boundary,
        }
    finally:
        parsed_conn.close()
        raw_db.close()
