# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Paragraph conversion: ``w:p`` -> ``TextItem``/``SectionItem``.

Returns a ``ParaResult`` so the block driver can handle section
hierarchy, list grouping, and page-break propagation without this
module knowing about document-level state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from docx.oxml.ns import qn

from udr_core.models.elements import (
    DocumentItem,
    SectionItem,
    TextItem,
)
from udr_core.parsers.docx.inline import InlineResult, paragraph_inline
from udr_core.parsers.docx.numbering import (
    ListLevel,
    Numbering,
    _ListCounters,
    is_ordered,
    list_info,
)
from udr_core.parsers.docx.ooxml import PPR
from udr_core.parsers.docx.styles import StyleMap, paragraph_heading_level

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State


@dataclass
class ParaResult:
    """Outcome of converting one ``w:p`` element."""

    item: DocumentItem | None = None
    # List membership (``None`` num_id => not a list paragraph).
    num_id: int | None = None
    ilvl: int = 0
    ordered: bool = True
    marker: str | None = None
    counters: _ListCounters | None = None
    levels: dict[int, ListLevel] = field(default_factory=dict)
    page_break: bool = False
    comment_ids: list[str] = field(default_factory=list)
    inline: InlineResult | None = None


def convert_paragraph(
    p_element: Any,
    *,
    part: Any,
    state: _State,
    style_map: StyleMap,
    numbering: Numbering,
    layer: str = "body",
    allow_sections: bool = True,
    part_name: str = "word/document.xml",
    paragraph_index: int | None = None,
) -> ParaResult:
    """Convert one paragraph element; ``item`` may be ``None``."""
    inline = paragraph_inline(p_element, part=part, state=state)
    result = ParaResult(
        inline=inline,
        page_break=inline.page_break,
        comment_ids=list(inline.comment_ids),
    )
    if not inline.text.strip() and not inline.runs:
        return result

    level, _style_name, role = paragraph_heading_level(p_element, style_map)

    info = list_info(p_element, numbering)
    if info is not None:
        num_id, ilvl, counters = info
        result.num_id = num_id
        result.ilvl = ilvl
        result.counters = counters
        result.levels = counters.levels
        result.ordered = is_ordered(counters.levels, ilvl)
        result.marker = counters.marker(ilvl)

    is_list = result.num_id is not None
    is_heading = level is not None and not is_list

    if layer != "body":
        # Furniture and notes never create section hierarchies.
        is_heading = False
        if role == "other":
            role = "paragraph"

    metadata: dict[str, Any] = {}
    if paragraph_index is not None:
        metadata["paragraph_index"] = paragraph_index
    if result.marker:
        metadata["list_marker"] = result.marker
    if is_list:
        metadata["num_id"] = result.num_id
        metadata["ilvl"] = result.ilvl

    if is_heading and allow_sections:
        item: DocumentItem = SectionItem(
            level=level or 1,
            title=inline.text.strip() or None,
            title_runs=inline.runs,
            layer=layer,
            metadata=metadata,
        )
    elif is_list:
        item = TextItem(
            text=inline.text,
            role="list_item",
            runs=inline.runs,
            layer=layer,
            metadata=metadata,
        )
    else:
        if level is not None:
            # Heading outside a section context (furniture, notes):
            # keep the semantic level on a plain text item.
            item = TextItem(
                text=inline.text,
                role="heading",
                heading_level=level,
                runs=inline.runs,
                layer=layer,
                metadata=metadata,
            )
        else:
            item = TextItem(
                text=inline.text,
                role=role,
                runs=inline.runs,
                layer=layer,
                metadata=metadata,
            )

    result.item = _finish_item(item, p_element, part_name, state)
    return result


def _finish_item(
    item: DocumentItem, p_element: Any, part_name: str, state: _State
) -> DocumentItem:
    from udr_core.parsers.docx import provenance

    item.provenance.append(
        provenance.record(
            state.source_id,
            state.extractor,
            state.extractor_version,
        )
    )
    item.metadata = {
        **item.metadata,
        **provenance.location_metadata(part_name),
    }
    state.items.append(item)
    return item


def paragraph_has_sectpr(p_element: Any) -> bool:
    """True when the paragraph mark carries a section break."""
    p_pr = p_element.find(PPR)
    return p_pr is not None and p_pr.find(qn("w:sectPr")) is not None
