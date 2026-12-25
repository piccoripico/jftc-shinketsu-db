"""Fail-fast parser for JFTC Shinketsu DB search result list pages (DC004)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Optional

from lxml import etree, html

from ._html_text import extract_block_body_after_heading
from .dates import parse_wareki_to_iso

DC005_URL_PREFIX = "https://snk.jftc.go.jp/DC005/"
SNK_HOST_PREFIX = "https://snk.jftc.go.jp/"
DOCUMENT_KEY_RE = re.compile(r"^(?:[A-Za-z0-9_]|%[0-9A-F]{2})+$")
_PCT_HEX_RE = re.compile(r"%[0-9a-fA-F]{2}")

_COUNTS_RE = re.compile(r"検索結果[：:]\s*(\d+)\s*件")
_DETAIL_ONCLICK_RE = re.compile(r"detail\(\s*'([^']+)'\s*\)")
_PAGE_CHANGE_RE = re.compile(r"page_change\(\s*(\d+)\s*\)")
_COURT_KEYWORDS = ("裁判所", "地裁", "高裁", "最高裁", "簡裁", "家裁")
_JFTC_CATEGORIES = {"審決", "課徴金納付命令", "排除措置命令", "排除命令"}
_COURT_CASE_MARKERS = (
    "(行", "（行", "(ネ)", "（ネ）", "(ワ)", "（ワ）", "(オ)", "（オ）",
    "(受)", "（受）", "(ク)", "（ク）", "(許)", "（許）", "(ラ)", "（ラ）",
)


class ParseError(ValueError):
    """Raised when DC004 HTML violates expected structure."""


def is_valid_document_key(value: str) -> bool:
    """Return True iff value conforms to canonical document_key contract (uppercase %XX, no %25)."""
    if not isinstance(value, str) or not value:
        return False
    if "%25" in value:
        return False
    return DOCUMENT_KEY_RE.fullmatch(value) is not None


def normalize_document_key(raw_key: str) -> str:
    """Normalize percent-encoding hex digits to uppercase and validate document_key."""
    normalized = _PCT_HEX_RE.sub(lambda m: m.group(0).upper(), raw_key.strip())
    if not is_valid_document_key(normalized):
        raise ParseError(f"Invalid document_key: {raw_key!r}")
    return normalized


@dataclass(frozen=True)
class AttachmentItem:
    attachment_kind: str
    url_raw: str
    size_text_raw: Optional[str]


@dataclass(frozen=True)
class ListRow:
    row_position: int
    display_ordinal: Optional[int]
    document_key: str
    detail_url_raw: str
    case_title_raw: str
    category_raw: str
    category_css_class: Optional[str]
    issuing_body_raw: str
    issuing_body_kind: str
    case_number_raw: Optional[str]
    disposition_date_raw: Optional[str]
    disposition_date_iso: Optional[str]
    applied_provisions_raw: Optional[str]
    disposition_summary_raw: Optional[str]
    case_summary_raw: Optional[str]
    related_remarks_raw: Optional[str]
    attachments: tuple[AttachmentItem, ...]
    dl_fields: tuple[tuple[str, str], ...]
    ac_fields: tuple[tuple[str, str], ...]
    row_text_sha256: str


@dataclass(frozen=True)
class ParsedListPage:
    total_hits_reported: int
    current_page_reported: int
    last_page_reported: int
    per_page: int
    rows: tuple[ListRow, ...]


def _extract_document_key(onclick: Optional[str]) -> tuple[str, str]:
    if not onclick:
        raise ParseError("Missing onclick attribute for detail link")
    m = _DETAIL_ONCLICK_RE.search(onclick)
    if not m:
        raise ParseError(f"Unexpected detail onclick format: {onclick!r}")
    url = m.group(1).strip()
    if not url.startswith(DC005_URL_PREFIX):
        raise ParseError(f"Unexpected detail URL prefix: {url!r}")
    raw_key = url[len(DC005_URL_PREFIX):].rstrip("/")
    if not raw_key or "/" in raw_key:
        raise ParseError(f"Could not extract document_key from detail URL: {url!r}")
    document_key = normalize_document_key(raw_key)
    canonical_url = f"{DC005_URL_PREFIX}{document_key}"
    return document_key, canonical_url


def _strip_leading_colon(text: str) -> str:
    s = text.strip()
    if s.startswith("：") or s.startswith(":"):
        return s[1:].strip()
    return s


def classify_issuing_body(issuing_body_raw: str, category_raw: str, case_number_raw: Optional[str]) -> str:
    if any(k in issuing_body_raw for k in _COURT_KEYWORDS):
        return "court"
    if not issuing_body_raw:
        if category_raw in _JFTC_CATEGORIES:
            return "jftc"
        if category_raw == "決定":
            if case_number_raw and any(m in case_number_raw for m in _COURT_CASE_MARKERS):
                return "court"
            return "jftc"
    return "unknown"


def _compute_row_sha256(
    document_key: str,
    case_title_raw: str,
    category_raw: str,
    issuing_body_raw: str,
    dl_fields: tuple[tuple[str, str], ...],
    ac_fields: tuple[tuple[str, str], ...],
    attachments: tuple[AttachmentItem, ...],
) -> str:
    canonical = {
        "document_key": document_key,
        "case_title_raw": case_title_raw,
        "category_raw": category_raw,
        "issuing_body_raw": issuing_body_raw,
        "dl_fields": list(dl_fields),
        "ac_fields": list(ac_fields),
        "attachments": [(a.url_raw, a.size_text_raw) for a in attachments],
    }
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _parse_current_page(doc: html.HtmlElement) -> int:
    pag_divs = doc.xpath('//div[contains(@class, "pagination")]')
    if not pag_divs:
        return 1
    cur_nodes = pag_divs[0].xpath('.//li[contains(@class, "pagination__item--current")]')
    if not cur_nodes:
        raise ParseError("Pagination block present but missing li.pagination__item--current")
    cur_text = "".join(cur_nodes[0].itertext()).strip()
    if not cur_text.isdigit() or int(cur_text) < 1:
        raise ParseError(f"Unrecognized current page text: {cur_text!r}")
    return int(cur_text)


def _parse_list_row(pos: int, box: html.HtmlElement) -> ListRow:
    num_texts = box.xpath('.//p[contains(@class, "num")]/text()')
    num_str = num_texts[0].strip() if num_texts else ""
    display_ordinal = int(num_str) if num_str.isdigit() else None

    subj_links = box.xpath('.//a[contains(@class, "subject")]')
    if not subj_links:
        raise ParseError(f"Row {pos}: missing a.subject element")
    document_key, detail_url = _extract_document_key(subj_links[0].get("onclick"))

    detail_links = box.xpath('.//div[contains(@class, "sResR")]//a[contains(@class, "detail")]')
    if detail_links:
        detail_key, _ = _extract_document_key(detail_links[0].get("onclick"))
        if detail_key != document_key:
            raise ParseError(
                f"Row {pos}: document_key mismatch between a.subject ({document_key}) and a.detail ({detail_key})"
            )

    case_title_raw = "".join(subj_links[0].itertext()).strip()
    if not case_title_raw:
        raise ParseError(f"Row {pos} ({document_key}): empty case_title_raw")

    cat_spans = box.xpath('.//div[contains(@class, "sResL_cont")]//h3/span')
    if not cat_spans:
        raise ParseError(f"Row {pos} ({document_key}): missing category span in h3")
    category_raw = "".join(cat_spans[0].itertext()).strip()
    raw_cls = cat_spans[0].get("class")
    category_css_class = " ".join(raw_cls.split()) if raw_cls and raw_cls.strip() else None

    court_ps = box.xpath('.//div[contains(@class, "sResL_cont")]/p')
    issuing_body_raw = "".join(court_ps[0].itertext()).strip() if court_ps else ""

    dl_fields_list: list[tuple[str, str]] = []
    dl_map: dict[str, str] = {}
    dls = box.xpath('.//div[contains(@class, "sResL_cont")]/dl')
    if dls:
        children = [c for c in dls[0] if isinstance(c.tag, str)]
        idx = 0
        while idx < len(children):
            if children[idx].tag.lower() == "dt" and idx + 1 < len(children) and children[idx + 1].tag.lower() == "dd":
                label = "".join(children[idx].itertext()).strip()
                val = _strip_leading_colon("".join(children[idx + 1].itertext()))
                dl_fields_list.append((label, val))
                if label not in dl_map:
                    dl_map[label] = val
                idx += 2
            else:
                idx += 1

    case_number_raw = dl_map.get("事件番号")
    disposition_date_raw = dl_map.get("処分年月日")
    applied_provisions_raw = dl_map.get("適用法条")
    disposition_date_iso = parse_wareki_to_iso(disposition_date_raw)

    att_list: list[AttachmentItem] = []
    for a in box.xpath('.//a[contains(@class, "pdf_dl")]'):
        href = (a.get("href") or "").strip()
        if not href:
            continue
        size_txt = "".join(a.itertext()).strip() or None
        att_list.append(AttachmentItem(attachment_kind="main_pdf", url_raw=href, size_text_raw=size_txt))

    ac_fields_list: list[tuple[str, str]] = []
    ac_map: dict[str, str] = {}
    for blk in box.xpath('.//div[contains(@class, "ac_in")]//div[contains(@class, "block")]'):
        h4s = blk.xpath("./h4")
        if not h4s:
            continue
        label = "".join(h4s[0].itertext()).strip()
        body = extract_block_body_after_heading(blk, "h4")
        ac_fields_list.append((label, body))
        if label not in ac_map:
            ac_map[label] = body

    issuing_body_kind = classify_issuing_body(issuing_body_raw, category_raw, case_number_raw)
    dl_fields = tuple(dl_fields_list)
    ac_fields = tuple(ac_fields_list)
    attachments = tuple(att_list)
    row_hash = _compute_row_sha256(
        document_key=document_key,
        case_title_raw=case_title_raw,
        category_raw=category_raw,
        issuing_body_raw=issuing_body_raw,
        dl_fields=dl_fields,
        ac_fields=ac_fields,
        attachments=attachments,
    )

    return ListRow(
        row_position=pos,
        display_ordinal=display_ordinal,
        document_key=document_key,
        detail_url_raw=detail_url,
        case_title_raw=case_title_raw,
        category_raw=category_raw,
        category_css_class=category_css_class,
        issuing_body_raw=issuing_body_raw,
        issuing_body_kind=issuing_body_kind,
        case_number_raw=case_number_raw,
        disposition_date_raw=disposition_date_raw,
        disposition_date_iso=disposition_date_iso,
        applied_provisions_raw=applied_provisions_raw,
        disposition_summary_raw=ac_map.get("処分の概要"),
        case_summary_raw=ac_map.get("事案の概要"),
        related_remarks_raw=ac_map.get("備考(関係審決)"),
        attachments=attachments,
        dl_fields=dl_fields,
        ac_fields=ac_fields,
        row_text_sha256=row_hash,
    )


def parse_list_page(raw_bytes: bytes) -> ParsedListPage:
    """Parse a DC004 search result HTML page strictly according to SPEC.md."""
    try:
        doc = html.fromstring(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
        raise ParseError(f"Failed to decode/parse DC004 HTML: {exc}") from exc

    counts_nodes = doc.xpath('//p[contains(@class, "counts")]')
    if not counts_nodes:
        raise ParseError("Missing p.counts element in DC004 HTML")
    counts_text = "".join(counts_nodes[0].itertext()).strip()
    m_cnt = _COUNTS_RE.search(counts_text)
    if not m_cnt:
        raise ParseError(f"Unrecognized counts text: {counts_text!r}")
    total_hits = int(m_cnt.group(1))

    current_page = _parse_current_page(doc)

    page_nums: list[int] = [current_page]
    for el in doc.xpath('//*[@onclick]'):
        oc = el.get("onclick") or ""
        pm = _PAGE_CHANGE_RE.search(oc)
        if pm:
            page_nums.append(int(pm.group(1)))
    last_page = max(page_nums)

    par_page_vals = doc.xpath('//form[@id="search_form"]//input[@name="par_page"]/@value')
    per_page = int(par_page_vals[0]) if par_page_vals and par_page_vals[0].isdigit() else 10

    boxes = doc.xpath('//div[contains(@class, "sResBox")]')
    if total_hits > 0 and not boxes:
        raise ParseError(f"Reported {total_hits} hits but found 0 div.sResBox elements")

    rows = tuple(_parse_list_row(pos, box) for pos, box in enumerate(boxes, start=1))
    return ParsedListPage(
        total_hits_reported=total_hits,
        current_page_reported=current_page,
        last_page_reported=last_page,
        per_page=per_page,
        rows=rows,
    )
