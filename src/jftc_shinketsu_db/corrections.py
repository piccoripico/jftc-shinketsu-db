"""Strict loaders and validators for record-level and provision-level corrections."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .list_parser import is_valid_document_key

CORRECTIONS_SCHEMA_VERSION = 2

_ALLOWED_ACTIONS = {"exclude", "correct"}
_ALLOWED_RECORD_REASONS = {
    "test_record_excluded",
    "category_corrected_from_dc005",
    "issuing_body_kind_confirmed_from_dc005",
}
_ALLOWED_PROVISION_REASONS = {
    "reference_identified_from_court_record",
    "provision_address_misread",
    "citation_boundary_misread",
    "law_period_mismatch",
    "non_statutory_reference",
    "law_or_provision_not_uniquely_identified",
}
_ALLOWED_BEFORE_FIELDS = {
    "case_title_raw",
    "category_raw",
    "issuing_body_raw",
    "issuing_body_kind",
    "decision_subtype_raw",
    "applied_provisions_raw",
}
_ALLOWED_CORRECTED_FIELDS = {"category", "issuing_body_kind"}
_ALLOWED_CATEGORIES = {"審決", "決定", "課徴金納付命令", "判決", "排除命令", "排除措置命令"}
_ALLOWED_ISSUING_KINDS = {"jftc", "court", "unknown"}


@dataclass(frozen=True)
class RecordCorrection:
    document_key: str
    action: str
    correction_reason: str
    expected_before: dict[str, Optional[str]]
    corrected: dict[str, str]
    evidence: str


@dataclass(frozen=True)
class ProvisionCorrection:
    document_key: str
    expected_applied_provisions_raw: str
    correction_reason: str
    citations: list[dict[str, Any]]
    evidence: str


def load_record_corrections(path: Path | str) -> dict[str, RecordCorrection]:
    """Load and strictly validate corrections/records.json."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Corrections file not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != CORRECTIONS_SCHEMA_VERSION:
        raise ValueError(f"Invalid corrections schema_version in {file_path}")
    raw_records = data.get("records")
    if not isinstance(raw_records, list):
        raise ValueError(f"corrections 'records' must be a list in {file_path}")

    rules: dict[str, RecordCorrection] = {}
    for idx, entry in enumerate(raw_records):
        if not isinstance(entry, dict):
            raise ValueError(f"Correction entry #{idx} must be an object")
        document_key = entry.get("document_key")
        action = entry.get("action")
        reason = entry.get("correction_reason")
        before = entry.get("expected_before")
        corrected = entry.get("corrected", {})
        evidence = entry.get("evidence")

        if not isinstance(document_key, str) or not is_valid_document_key(document_key):
            raise ValueError(f"Correction entry #{idx}: invalid or missing document_key={document_key!r}")
        if document_key in rules:
            raise ValueError(f"Duplicate correction rule for document_key={document_key!r}")
        if action not in _ALLOWED_ACTIONS:
            raise ValueError(f"{document_key}: invalid action={action!r}")
        if reason not in _ALLOWED_RECORD_REASONS:
            raise ValueError(f"{document_key}: invalid correction_reason={reason!r}")
        if not isinstance(before, dict) or not before:
            raise ValueError(f"{document_key}: expected_before must be a non-empty object")
        unknown_before = set(before.keys()) - _ALLOWED_BEFORE_FIELDS
        if unknown_before:
            raise ValueError(f"{document_key}: unknown expected_before fields: {sorted(unknown_before)}")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError(f"{document_key}: missing non-empty evidence")

        if action == "exclude":
            if corrected:
                raise ValueError(f"{document_key}: exclude rule must not specify 'corrected'")
            corrected_clean: dict[str, str] = {}
        else:
            if not isinstance(corrected, dict) or not corrected:
                raise ValueError(f"{document_key}: correct rule must specify non-empty 'corrected'")
            unknown_corr = set(corrected.keys()) - _ALLOWED_CORRECTED_FIELDS
            if unknown_corr:
                raise ValueError(f"{document_key}: unknown corrected fields: {sorted(unknown_corr)}")
            if "category" in corrected and corrected["category"] not in _ALLOWED_CATEGORIES:
                raise ValueError(f"{document_key}: invalid corrected category={corrected['category']!r}")
            if "issuing_body_kind" in corrected and corrected["issuing_body_kind"] not in _ALLOWED_ISSUING_KINDS:
                raise ValueError(
                    f"{document_key}: invalid corrected issuing_body_kind={corrected['issuing_body_kind']!r}"
                )
            corrected_clean = {str(k): str(v) for k, v in corrected.items()}

        rules[document_key] = RecordCorrection(
            document_key=document_key,
            action=action,
            correction_reason=reason,
            expected_before={str(k): (None if v is None else str(v)) for k, v in before.items()},
            corrected=corrected_clean,
            evidence=evidence.strip(),
        )
    return rules


def load_provision_corrections(
    path: Path | str,
    valid_law_keys: Optional[set[tuple[str, str]]] = None,
) -> dict[str, ProvisionCorrection]:
    """Load and strictly validate corrections/provisions.json."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Provision corrections file not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != CORRECTIONS_SCHEMA_VERSION:
        raise ValueError(f"Invalid provision corrections schema_version in {file_path}")
    raw_records = data.get("records")
    if not isinstance(raw_records, list):
        raise ValueError(f"provision corrections 'records' must be a list in {file_path}")

    rules: dict[str, ProvisionCorrection] = {}
    for idx, entry in enumerate(raw_records):
        if not isinstance(entry, dict):
            raise ValueError(f"Provision correction #{idx} must be an object")
        document_key = entry.get("document_key")
        expected_raw = entry.get("expected_applied_provisions_raw")
        reason = entry.get("correction_reason")
        citations = entry.get("citations")
        evidence = entry.get("evidence")

        if not isinstance(document_key, str) or not is_valid_document_key(document_key):
            raise ValueError(f"Provision correction #{idx}: invalid or missing document_key={document_key!r}")
        if document_key in rules:
            raise ValueError(f"Duplicate provision correction for document_key={document_key!r}")
        if not isinstance(expected_raw, str):
            raise ValueError(f"{document_key}: expected_applied_provisions_raw must be a string")
        if reason not in _ALLOWED_PROVISION_REASONS:
            raise ValueError(f"{document_key}: invalid provision correction_reason={reason!r}")
        if not isinstance(citations, list):
            raise ValueError(f"{document_key}: citations must be a list")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError(f"{document_key}: missing non-empty evidence")

        for c_idx, cit in enumerate(citations):
            if not isinstance(cit, dict):
                raise ValueError(f"{document_key}: citation #{c_idx} must be an object")
            if cit.get("reference_index") != c_idx:
                raise ValueError(f"{document_key}: citation #{c_idx} reference_index mismatch")
            if cit.get("citation_role") not in ("primary", "parenthetical"):
                raise ValueError(f"{document_key}: citation #{c_idx} invalid citation_role")
            l1 = cit.get("layer_1_cited_law")
            if not isinstance(l1, dict) or "law_key" not in l1 or "citation_text" not in l1:
                raise ValueError(f"{document_key}: citation #{c_idx} invalid layer_1_cited_law")
            lk = l1["law_key"]
            if lk is not None:
                if not isinstance(lk, list) or len(lk) != 2:
                    raise ValueError(f"{document_key}: citation #{c_idx} invalid law_key={lk!r}")
                if valid_law_keys is not None and (lk[0], lk[1]) not in valid_law_keys:
                    raise ValueError(f"{document_key}: citation #{c_idx} unknown law_key={lk!r}")

        rules[document_key] = ProvisionCorrection(
            document_key=document_key,
            expected_applied_provisions_raw=expected_raw,
            correction_reason=reason,
            citations=citations,
            evidence=evidence.strip(),
        )
    return rules


def apply_provision_correction(
    rule: ProvisionCorrection,
    actual_applied_provisions_raw: Optional[str],
) -> list[dict[str, Any]]:
    """Verify expected_applied_provisions_raw and return corrected citations annotated with reason."""
    actual = actual_applied_provisions_raw or ""
    if actual != rule.expected_applied_provisions_raw:
        raise ValueError(
            f"Provision correction precondition mismatch for document_key={rule.document_key}: "
            f"expected={rule.expected_applied_provisions_raw!r}, actual={actual!r}"
        )
    out: list[dict[str, Any]] = []
    for cit in rule.citations:
        c = copy.deepcopy(cit)
        c["correction_reasons"] = [rule.correction_reason]
        out.append(c)
    return out


def verify_expected_before(rule: RecordCorrection, record: dict[str, Any]) -> None:
    """Fail fast if current source record values do not match expected_before."""
    for field, expected_val in rule.expected_before.items():
        actual_val = record.get(field)
        if actual_val != expected_val:
            raise ValueError(
                f"Correction precondition mismatch for document_key={rule.document_key} field={field!r}: "
                f"expected={expected_val!r}, actual={actual_val!r}"
            )
