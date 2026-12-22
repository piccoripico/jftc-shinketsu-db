"""Shared HTML text extraction helpers preserving <br> line breaks."""

from __future__ import annotations

from lxml import html


def extract_text_with_breaks(element: html.HtmlElement) -> str:
    """Extract text from an element, converting <br> tags into newlines."""
    parts: list[str] = []

    def _walk(node: html.HtmlElement) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            tag = child.tag if isinstance(child.tag, str) else ""
            if tag.lower() == "br":
                parts.append("\n")
            else:
                _walk(child)
            if child.tail:
                parts.append(child.tail)

    _walk(element)
    text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n")
    return text.strip(" \t\n")


def extract_block_body_after_heading(block: html.HtmlElement, heading_tag: str = "h4") -> str:
    """Extract text inside a div.block after its heading element, preserving heading.tail."""
    parts: list[str] = []
    seen_heading = False
    for child in block:
        tag = child.tag if isinstance(child.tag, str) else ""
        if not seen_heading and tag.lower() == heading_tag.lower():
            seen_heading = True
            if child.tail:
                parts.append(child.tail)
            continue
        if not seen_heading:
            continue
        if tag.lower() == "br":
            parts.append("\n")
        else:
            parts.append(extract_text_with_breaks(child))
        if child.tail:
            parts.append(child.tail)

    text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n")
    return text.strip(" \t\n")
