# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Section properties: ``w:sectPr`` -> section metadata.

DOCX pagination is renderer-dependent, so sections are preserved as
*metadata* (page size, orientation, margins, title-page flag) rather
than ``Page`` records — no invented bounding boxes. Explicit page
breaks are flagged on the following item via ``page_break_before``.
"""

from __future__ import annotations

from typing import Any

from docx.oxml.ns import qn

from udr_core.parsers.docx.ooxml import SECTION_PROPS

_TWIPS_PER_POINT = 20.0


def iter_section_props(document_element: Any) -> list[Any]:
    """Yield ``w:sectPr`` elements in document order.

    Section breaks live either in a paragraph's ``w:pPr`` (the section
    ends at that paragraph) or as the body's final ``w:sectPr``.
    """
    found: list[Any] = []
    body = document_element.body
    for child in body:
        if child.tag == qn("w:p"):
            p_pr = child.find(qn("w:pPr"))
            if p_pr is not None:
                sect = p_pr.find(SECTION_PROPS)
                if sect is not None:
                    found.append(sect)
        elif child.tag == SECTION_PROPS:
            found.append(child)
        elif child.tag == qn("w:sdt"):
            content = child.find(qn("w:sdtContent"))
            if content is not None:
                for sub in content:
                    if sub.tag == qn("w:p"):
                        p_pr = sub.find(qn("w:pPr"))
                        if p_pr is not None:
                            sect = p_pr.find(SECTION_PROPS)
                            if sect is not None:
                                found.append(sect)
                    elif sub.tag == SECTION_PROPS:
                        found.append(sub)
    return found


def section_metadata(sect_pr: Any, index: int) -> dict[str, Any]:
    """Extract page geometry from one ``w:sectPr`` (twips -> points)."""
    meta: dict[str, Any] = {"index": index}

    pg_sz = sect_pr.find(qn("w:pgSz"))
    if pg_sz is not None:
        width = _twips_to_pt(pg_sz.get(qn("w:w")))
        height = _twips_to_pt(pg_sz.get(qn("w:h")))
        orient = pg_sz.get(qn("w:orient"))
        if width is not None:
            meta["page_width_pt"] = width
        if height is not None:
            meta["page_height_pt"] = height
        if orient in ("portrait", "landscape"):
            meta["orientation"] = orient
        elif width is not None and height is not None:
            meta["orientation"] = (
                "landscape" if width > height else "portrait"
            )

    pg_mar = sect_pr.find(qn("w:pgMar"))
    if pg_mar is not None:
        margins = {
            side: _twips_to_pt(pg_mar.get(qn(f"w:{side}")))
            for side in ("top", "right", "bottom", "left", "header", "footer", "gutter")
        }
        meta["margins_pt"] = {k: v for k, v in margins.items() if v is not None}

    meta["title_page"] = sect_pr.find(qn("w:titlePg")) is not None
    return meta


def _twips_to_pt(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return int(value) / _TWIPS_PER_POINT
    except ValueError:
        return None
