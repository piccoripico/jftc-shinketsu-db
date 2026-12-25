"""Fail-fast parser for JFTC Shinketsu DB detail/body pages (DC005)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Optional

from lxml import etree, html

from ._html_text import extract_text_with_breaks


class DetailParseError(ValueError):
    """Raised when DC005 HTML is invalid or redirected back to list screen."""


@dataclass(frozen=True)
class ParsedDetailPage:
    detail_title_raw: str
    detail_applied_provisions_raw: Optional[str]
    detail_case_number_raw: Optional[str]
    decision_subtype_raw: Optional[str]
    body_text_raw: str
    body_sha256: str


def parse_detail_page(raw_bytes: bytes, expected_document_key: str) -> ParsedDetailPage:
    """Parse DC005 HTML strictly; fail fast if redirected to DC004 or missing structure."""
    try:
        doc = html.fromstring(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
        raise DetailParseError(f"{expected_document_key}: failed to decode/parse HTML: {exc}") from exc

    titles = doc.xpath("//title/text()")
    title_str = "".join(titles).strip()
    if "検索結果一覧表示画面" in title_str:
        raise DetailParseError(f"{expected_document_key}: redirected to DC004 list screen")

    if not doc.xpath('//h2[contains(@class, "h_title")]'):
        raise DetailParseError(f"{expected_document_key}: missing h2.h_title")

    h_conts = doc.xpath('//div[contains(@class, "h_cont")]')
    if not h_conts:
        raise DetailParseError(f"{expected_document_key}: missing div.h_cont")
    hc = h_conts[0]

    h2s = hc.xpath("./h2")
    if not h2s:
        raise DetailParseError(f"{expected_document_key}: missing title h2 inside div.h_cont")
    detail_title = "".join(h2s[0].itertext()).strip()
    if not detail_title:
        raise DetailParseError(f"{expected_document_key}: empty title h2 inside div.h_cont")

    divs = [c for c in hc if isinstance(c.tag, str) and c.tag.lower() == "div"]
    if not divs:
        raise DetailParseError(f"{expected_document_key}: no content div blocks inside div.h_cont")

    subtype_idx: Optional[int] = None
    decision_subtype: Optional[str] = None
    for idx, d in enumerate(divs):
        h3s = d.xpath("./h3")
        if h3s:
            subtype_idx = idx
            decision_subtype = "".join(h3s[0].itertext()).strip() or None
            break

    applied_provisions: Optional[str] = None
    case_number: Optional[str] = None
    body_parts: list[str] = []

    if subtype_idx is not None:
        meta_divs = divs[:subtype_idx]
        if len(meta_divs) >= 1:
            applied_provisions = extract_text_with_breaks(meta_divs[0]) or None
        if len(meta_divs) >= 2:
            case_number = extract_text_with_breaks(meta_divs[1]) or None
        body_source_divs = divs[subtype_idx + 1 :]
    else:
        body_source_divs = divs

    for d in body_source_divs:
        txt = extract_text_with_breaks(d)
        if txt:
            body_parts.append(txt)

    body_text = "\n\n".join(body_parts)
    if not body_text:
        raise DetailParseError(f"{expected_document_key}: empty detail body text")

    body_sha256 = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
    return ParsedDetailPage(
        detail_title_raw=detail_title,
        detail_applied_provisions_raw=applied_provisions,
        detail_case_number_raw=case_number,
        decision_subtype_raw=decision_subtype,
        body_text_raw=body_text,
        body_sha256=body_sha256,
    )
