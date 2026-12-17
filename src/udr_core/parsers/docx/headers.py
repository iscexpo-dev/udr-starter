# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Header/footer furniture and footnote/endnote conversion.

Headers and footers are emitted only for *explicit* references on each
``w:sectPr`` — sections without references inherit the previous
section's parts, so nothing is duplicated. Each distinct
``(part, variant)`` pair is emitted once with ``header``/``footer``
layers. Footnote/endnote parts become ``role="footnote"`` items at the
end of the body; comment parts become ``udr.docx:comment`` extensions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from docx.oxml.ns import qn

from udr_core.models.elements import TextItem
from udr_core.parsers.docx.numbering import Numbering
from udr_core.parsers.docx.ooxml import SDT, SDT_CONTENT, TBL, P
from udr_core.parsers.docx.paragraphs import convert_paragraph
from udr_core.parsers.docx.sections import iter_section_props
from udr_core.parsers.docx.styles import StyleMap
from udr_core.parsers.docx.tables import convert_table

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State


def convert_headers_footers(
    document: Any,
    state: _State,
    *,
    style_map: StyleMap,
    numbering: Numbering,
) -> None:
    """Emit furniture items for every explicit header/footer reference."""
    emitted: set[tuple[str, str]] = set()
    for sect_index, sect_pr in enumerate(iter_section_props(document.element)):
        for ref in sect_pr:
            if ref.tag not in (qn("w:headerReference"), qn("w:footerReference")):
                continue
            kind = "header" if "header" in ref.tag else "footer"
            variant = ref.get(qn("w:type"), "default")
            rel_id = ref.get(qn("r:id"))
            if not rel_id:
                continue
            try:
                rel = document.part.rels[rel_id]
            except (KeyError, TypeError):
                state.warn(
                    "missing-relationship",
                    f"{kind} reference {rel_id!r} not found",
                )
                continue
            part = rel.target_part
            partname = str(getattr(part, "partname", rel_id))
            key = (partname, f"{kind}:{variant}")
            if key in emitted:
                continue
            emitted.add(key)
            _convert_furniture_part(
                part,
                kind=kind,
                variant=variant,
                section_index=sect_index,
                state=state,
                style_map=style_map,
                numbering=numbering,
            )


def _convert_furniture_part(
    part: Any,
    *,
    kind: str,
    variant: str,
    section_index: int,
    state: _State,
    style_map: StyleMap,
    numbering: Numbering,
) -> None:
    layer = kind
    part_name = str(getattr(part, "partname", "word/document.xml"))
    root = getattr(part, "element", part)
    for child in root:
        if child.tag == P:
            result = convert_paragraph(
                child,
                part=part,
                state=state,
                style_map=style_map,
                numbering=numbering,
                layer=layer,
                allow_sections=False,
                part_name=part_name,
            )
            if result.item is not None:
                state.furniture.append(result.item.id)
        elif child.tag == TBL:
            item, nested = convert_table(
                child,
                part=part,
                state=state,
                style_map=style_map,
                numbering=numbering,
                part_name=part_name,
                table_index=None,
                layer=layer,
            )
            if item is not None:
                state.furniture.append(item.id)
            for extra in nested:
                state.furniture.append(extra.id)
        elif child.tag == SDT:
            content = child.find(SDT_CONTENT)
            if content is not None:
                # Structured document tags in furniture: recurse one level.
                for sub in content:
                    if sub.tag == P:
                        result = convert_paragraph(
                            sub,
                            part=part,
                            state=state,
                            style_map=style_map,
                            numbering=numbering,
                            layer=layer,
                            allow_sections=False,
                            part_name=part_name,
                        )
                        if result.item is not None:
                            state.furniture.append(result.item.id)
                    elif sub.tag == TBL:
                        item, nested = convert_table(
                            sub,
                            part=part,
                            state=state,
                            style_map=style_map,
                            numbering=numbering,
                            part_name=part_name,
                            table_index=None,
                            layer=layer,
                        )
                        if item is not None:
                            state.furniture.append(item.id)
                        for extra in nested:
                            state.furniture.append(extra.id)


def part_root(part: Any) -> Any | None:
    """Return the lxml root for an XML part.

    python-docx has no dedicated part classes for footnotes/comments, so
    after (re)loading they arrive as generic blob ``Part``s — parse the
    blob ourselves in that case.
    """
    element = getattr(part, "element", None)
    if element is not None:
        return element
    blob = getattr(part, "blob", None)
    if blob:
        from docx.oxml import parse_xml

        try:
            return parse_xml(blob)
        except Exception:
            return None
    return None


def convert_notes(
    document: Any,
    state: _State,
    *,
    kind: str,
) -> None:
    """Convert ``word/footnotes.xml``/``word/endnotes.xml`` parts."""
    partname = f"/word/{kind}s.xml"
    part = _find_part(document, partname)
    if part is None:
        return
    root = part_root(part)
    if root is None:
        return
    note_tag = qn(f"w:{kind}")
    for note in root.findall(note_tag):
        note_id = note.get(qn("w:id"))
        if note_id in (None, "-1", "0"):
            continue  # separators/continuations carry no content
        labels = (
            state.footnote_labels if kind == "footnote" else state.endnote_labels
        )
        labels[note_id] = note_id
        for child in note:
            if child.tag != P:
                continue
            result = convert_paragraph(
                child,
                part=part,
                state=state,
                style_map=state.style_map,
                numbering=state.numbering,
                layer="body",
                allow_sections=False,
                part_name=str(getattr(part, "partname", partname)),
            )
            item = result.item
            if item is None:
                continue
            if isinstance(item, TextItem):
                item.role = "footnote"
            item.metadata = {
                **item.metadata,
                "note_kind": kind,
                "note_id": note_id,
            }
            state.body.append(item.id)


def _find_part(document: Any, partname: str) -> Any | None:
    package = getattr(getattr(document, "part", None), "package", None)
    if package is None:
        return None
    for part in getattr(package, "parts", []):
        if str(getattr(part, "partname", "")) == partname:
            return part
    return None
