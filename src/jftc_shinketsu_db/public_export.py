"""Deterministic canonical public dataset exporter (strictly excludes DC005 body text)."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from ._io_utils import atomic_write_bytes, atomic_write_text, connect_sqlite_readonly, utc_now
from .corrections import (
    ProvisionCorrection,
    RecordCorrection,
    apply_provision_correction,
    load_provision_corrections,
    load_record_corrections,
    verify_expected_before,
)
from .list_parser import DC005_URL_PREFIX, SNK_HOST_PREFIX, is_valid_document_key
from .provisions_parser import load_instrument_catalog, parse_applied_provisions

PUBLIC_SCHEMA_VERSION = 4
PUBLIC_SOURCE_LICENSE_NOTE = "公共データ利用規約（第1.0版）（PDL 1.0）準拠・出典および加工表示付き"
PUBLIC_DOCUMENT_KEYS = frozenset(
    {
        "document_key",
        "alternate_document_keys",
        "status",
        "detail_url",
        "case_title_raw",
        "category_raw",
        "category",
        "decision_subtype_raw",
        "issuing_body_kind",
        "issuing_body_raw",
        "case_number_raw",
        "disposition_date_raw",
        "disposition_date_iso",
        "applied_provisions_raw",
        "applied_provisions_citations",
        "disposition_summary_raw",
        "case_summary_raw",
        "related_remarks_raw",
        "attachments",
        "has_pdf",
        "has_detail_body",
        "correction_reasons",
    }
)

_AH_META_COMPARE_FIELDS = (
    "case_title_raw",
    "category_raw",
    "issuing_body_raw",
    "case_number_raw",
    "disposition_date_raw",
    "applied_provisions_raw",
    "disposition_summary_raw",
    "case_summary_raw",
    "related_remarks_raw",
)


def _is_exact_ah_duplicate(a_rec: dict[str, Any], h_rec: dict[str, Any]) -> bool:
    """Return True only when metadata, 0-PDF-on-A, and DC005 body_sha256 all match strictly."""
    if a_rec["attachments"]:
        return False
    for field in _AH_META_COMPARE_FIELDS:
        if (a_rec.get(field) or "") != (h_rec.get(field) or ""):
            return False
    return a_rec["_body_sha256"] == h_rec["_body_sha256"]


def export_public_dataset(
    parsed_db_path: Path | str,
    output_json_gz: Path | str,
    exported_at_utc: Optional[str] = None,
    corrections_path: Optional[Path | str] = None,
    provision_corrections_path: Optional[Path | str] = None,
    instruments_path: Optional[Path | str] = None,
) -> dict[str, Any]:
    """Export canonical public fields + law_catalog + 3-layer citations to deterministic gzipped JSON."""
    out_gz = Path(output_json_gz)
    timestamp = exported_at_utc or utc_now()
    instrument_catalog = load_instrument_catalog(instruments_path)
    valid_law_keys = set(instrument_catalog.keys())

    rules: dict[str, RecordCorrection] = (
        load_record_corrections(corrections_path) if corrections_path is not None else {}
    )
    prov_rules: dict[str, ProvisionCorrection] = (
        load_provision_corrections(provision_corrections_path, valid_law_keys=valid_law_keys)
        if provision_corrections_path is not None
        else {}
    )

    conn = connect_sqlite_readonly(parsed_db_path)
    try:
        att_rows = conn.execute(
            """
            SELECT document_key, attachment_kind, url_raw, size_text_raw
            FROM document_attachments
            ORDER BY document_key ASC, attachment_ordinal ASC
            """
        ).fetchall()
        att_by_doc: dict[str, list[dict[str, Optional[str]]]] = {}
        for document_key, kind, url, size_txt in att_rows:
            url_str = str(url)
            if not url_str.startswith(SNK_HOST_PREFIX):
                raise ValueError(f"Unexpected attachment URL host for {document_key}: {url_str!r}")
            att_by_doc.setdefault(str(document_key), []).append(
                {
                    "attachment_kind": str(kind),
                    "url": url_str,
                    "size_text_raw": size_txt,
                }
            )

        # Read ONLY public columns + has_detail_body + body_sha256 hash (NEVER body_text_raw)
        doc_rows = conn.execute(
            """
            SELECT
                d.document_key,
                d.status,
                d.detail_url,
                d.case_title_raw,
                d.category_raw,
                d.decision_subtype_raw,
                d.issuing_body_kind,
                d.issuing_body_raw,
                d.case_number_raw,
                d.disposition_date_raw,
                d.disposition_date_iso,
                d.applied_provisions_raw,
                d.disposition_summary_raw,
                d.case_summary_raw,
                d.related_remarks_raw,
                d.has_detail_body,
                b.body_sha256
            FROM documents d
            LEFT JOIN document_detail_bodies b ON b.document_key = d.document_key
            ORDER BY d.document_key ASC
            """
        ).fetchall()
    finally:
        conn.close()

    source_records: dict[str, dict[str, Any]] = {}
    for r in doc_rows:
        document_key = str(r[0])
        if not is_valid_document_key(document_key):
            raise ValueError(f"Invalid document_key in parsed DB: {document_key!r}")
        detail_url = str(r[2])
        expected_url = f"{DC005_URL_PREFIX}{document_key}"
        if detail_url != expected_url:
            raise ValueError(
                f"detail_url mismatch for document_key={document_key}: "
                f"expected={expected_url!r}, actual={detail_url!r}"
            )
        source_records[document_key] = {
            "document_key": document_key,
            "status": r[1],
            "detail_url": detail_url,
            "case_title_raw": r[3],
            "category_raw": r[4],
            "decision_subtype_raw": r[5],
            "issuing_body_kind": r[6],
            "issuing_body_raw": r[7],
            "case_number_raw": r[8],
            "disposition_date_raw": r[9],
            "disposition_date_iso": r[10],
            "applied_provisions_raw": r[11],
            "disposition_summary_raw": r[12],
            "case_summary_raw": r[13],
            "related_remarks_raw": r[14],
            "attachments": att_by_doc.get(document_key, []),
            "has_detail_body": bool(r[15]),
            "_body_sha256": r[16],
        }

    missing_rule_keys = sorted(k for k in rules if k not in source_records)
    if missing_rule_keys:
        raise ValueError(f"Unused correction rules (document_keys not found in parsed DB): {missing_rule_keys}")

    # Step 1: Apply explicit exclusions
    excluded_keys: set[str] = set()
    used_rules: set[str] = set()
    for document_key, rule in sorted(rules.items()):
        if rule.action == "exclude":
            verify_expected_before(rule, source_records[document_key])
            excluded_keys.add(document_key)
            used_rules.add(document_key)

    remaining = {k: rec for k, rec in source_records.items() if k not in excluded_keys}

    # Step 2: Merge exact-match A/H duplicate pairs into canonical H record
    merged_a_keys: set[str] = set()
    alternates_by_h: dict[str, list[str]] = {}
    for document_key in sorted(remaining.keys()):
        if len(document_key) >= 2 and document_key[0] == "A":
            h_key = "H" + document_key[1:]
            if h_key in remaining and _is_exact_ah_duplicate(remaining[document_key], remaining[h_key]):
                merged_a_keys.add(document_key)
                alternates_by_h.setdefault(h_key, []).append(document_key)

    # Step 3: Build canonical document list, parse citations, apply record & provision corrections
    documents: list[dict[str, Any]] = []
    corrected_count = 0
    provision_corrected_count = 0
    documents_with_pdf_count = 0
    documents_with_detail_body_count = 0
    used_prov_rules: set[str] = set()
    referenced_law_keys: set[tuple[str, str]] = set()
    total_citations = 0
    unresolved_law_citations = 0
    unstructured_provision_citations = 0

    for document_key in sorted(remaining.keys()):
        if document_key in merged_a_keys:
            continue
        rec = remaining[document_key]
        eff_category = rec["category_raw"]
        eff_issuing_kind = rec["issuing_body_kind"]
        reasons: list[str] = []

        rule = rules.get(document_key)
        if rule is not None and rule.action == "correct":
            verify_expected_before(rule, rec)
            if "category" in rule.corrected:
                eff_category = rule.corrected["category"]
            if "issuing_body_kind" in rule.corrected:
                eff_issuing_kind = rule.corrected["issuing_body_kind"]
            reasons.append(rule.correction_reason)
            used_rules.add(document_key)
            corrected_count += 1

        p_rule = prov_rules.get(document_key)
        if p_rule is not None:
            citations = apply_provision_correction(p_rule, rec["applied_provisions_raw"])
            used_prov_rules.add(document_key)
            provision_corrected_count += 1
        else:
            citations = parse_applied_provisions(
                rec["applied_provisions_raw"],
                disposition_date_iso=rec["disposition_date_iso"],
            )

        for cit in citations:
            total_citations += 1
            lk = cit["layer_1_cited_law"]["law_key"]
            if lk is None:
                unresolved_law_citations += 1
            else:
                k_tuple = (lk[0], lk[1])
                if k_tuple not in instrument_catalog:
                    raise ValueError(f"Citation in {document_key} references unknown law_key={lk!r}")
                referenced_law_keys.add(k_tuple)
            l3 = cit.get("layer_3_provision")
            if isinstance(l3, dict) and "unstructured" in l3:
                unstructured_provision_citations += 1

        has_pdf = len(rec["attachments"]) > 0
        has_detail_body = bool(rec["has_detail_body"])
        if has_pdf:
            documents_with_pdf_count += 1
        if has_detail_body:
            documents_with_detail_body_count += 1

        documents.append(
            {
                "document_key": rec["document_key"],
                "alternate_document_keys": sorted(alternates_by_h.get(document_key, [])),
                "status": rec["status"],
                "detail_url": rec["detail_url"],
                "case_title_raw": rec["case_title_raw"],
                "category_raw": rec["category_raw"],
                "category": eff_category,
                "decision_subtype_raw": rec["decision_subtype_raw"],
                "issuing_body_kind": eff_issuing_kind,
                "issuing_body_raw": rec["issuing_body_raw"],
                "case_number_raw": rec["case_number_raw"],
                "disposition_date_raw": rec["disposition_date_raw"],
                "disposition_date_iso": rec["disposition_date_iso"],
                "applied_provisions_raw": rec["applied_provisions_raw"],
                "applied_provisions_citations": citations,
                "disposition_summary_raw": rec["disposition_summary_raw"],
                "case_summary_raw": rec["case_summary_raw"],
                "related_remarks_raw": rec["related_remarks_raw"],
                "attachments": rec["attachments"],
                "has_pdf": has_pdf,
                "has_detail_body": has_detail_body,
                "correction_reasons": sorted(set(reasons)),
            }
        )

    unused_rules = sorted(set(rules.keys()) - used_rules)
    if unused_rules:
        raise ValueError(f"Unused correction rules (targeted document_keys merged/unapplied): {unused_rules}")
    unused_prov_rules = sorted(set(prov_rules.keys()) - used_prov_rules)
    if unused_prov_rules:
        raise ValueError(
            f"Unused provision correction rules (document_keys absent or excluded/merged): {unused_prov_rules}"
        )

    law_catalog = [instrument_catalog[k] for k in sorted(referenced_law_keys)]

    payload_obj = {
        "schema_version": PUBLIC_SCHEMA_VERSION,
        "exported_at_utc": timestamp,
        "source": {
            "title": "公正取引委員会審決等データベース",
            "provider": "公正取引委員会",
            "source_url": "https://snk.jftc.go.jp/",
            "terms_url": "https://www.jftc.go.jp/kiyaku/",
            "license_note": PUBLIC_SOURCE_LICENSE_NOTE,
        },
        "public_export_summary": {
            "source_document_count": len(source_records),
            "excluded_document_count": len(excluded_keys),
            "merged_exact_ah_duplicate_count": len(merged_a_keys),
            "exported_document_count": len(documents),
            "corrected_document_count": corrected_count,
            "provision_corrected_document_count": provision_corrected_count,
            "documents_with_pdf_count": documents_with_pdf_count,
            "documents_with_detail_body_count": documents_with_detail_body_count,
            "law_catalog_count": len(law_catalog),
            "total_citation_count": total_citations,
            "unresolved_law_citation_count": unresolved_law_citations,
            "unstructured_provision_citation_count": unstructured_provision_citations,
        },
        "law_catalog": law_catalog,
        "documents": documents,
    }
    json_bytes = (json.dumps(payload_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    gz_bytes = gzip.compress(json_bytes, compresslevel=9, mtime=0)
    atomic_write_bytes(out_gz, gz_bytes)

    manifest = {
        "schema_version": PUBLIC_SCHEMA_VERSION,
        "exported_at_utc": timestamp,
        "document_count": len(documents),
        "payload": {
            "file": out_gz.name,
            "gzip_bytes": len(gz_bytes),
            "json_bytes": len(json_bytes),
            "sha256": hashlib.sha256(gz_bytes).hexdigest(),
            "json_sha256": hashlib.sha256(json_bytes).hexdigest(),
        },
    }
    manifest_path = out_gz.parent / "manifest.json"
    atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest
