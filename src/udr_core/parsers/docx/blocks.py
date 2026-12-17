# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Block-level driver: ``word/document.xml`` body -> UDR items.

Preserves document order — ``w:p`` and ``w:tbl`` children are consumed
interleaved exactly as they appear (structured document tags are
unwrapped one level). Headings build a ``SectionItem`` stack, list
paragraphs build nested ``GroupItem(role=list)`` hierarchies keyed by
``numId``/``ilvl``, and explicit page breaks flag the next placed item.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from docx.oxml.ns import qn

from udr_core.models.elements import (
    DocumentItem,
    GroupItem,
    SectionItem,
    TextItem,
)
from udr_core.parsers.docx import provenance
from udr_core.parsers.docx.extensions import DOCX_PLUGIN, DOCX_PLUGIN_VERSION
from udr_core.parsers.docx.numbering import ListLevel
from udr_core.parsers.docx.ooxml import (
    SDT,
    SDT_CONTENT,
    TBL,
    P,
)
from udr_core.parsers.docx.paragraphs import (
    ParaResult,
    convert_paragraph,
    paragraph_has_sectpr,
)
from udr_core.parsers.docx.tables import convert_table

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State


@dataclass
class _ListContext:
    """Open list groups for one ``numId``: stack of (ilvl, group)."""

    stack: list[tuple[int, GroupItem]] = field(default_factory=list)


def convert_body(document: Any, state: _State) -> None:
    """Convert the document body in order; fills ``state`` roots."""
    body = document.element.body
    paragraph_index = 0
    table_index = 0

    for kind, element in _iter_body_blocks(body):
        if kind == "p":
            paragraph_index += 1
            if paragraph_index > state.options.max_paragraphs:
                state.warn(
                    "paragraph-limit",
                    f"Stopped after {state.options.max_paragraphs} paragraphs",
                )
                break
            if paragraph_has_sectpr(element):
                state.section_breaks.append(paragraph_index)
            result = convert_paragraph(
                element,
                part=document.part,
                state=state,
                style_map=state.style_map,
                numbering=state.numbering,
                layer="body",
                allow_sections=True,
                part_name="word/document.xml",
                paragraph_index=paragraph_index,
            )
            _report_unsupported(result, state)
            for comment_id in result.comment_ids:
                state.comment_anchors[comment_id] = paragraph_index
            _dispatch(result, state, paragraph_index)
            if result.page_break:
                state.pending_page_break = True
        elif kind == "tbl":
            table_index += 1
            item, nested = convert_table(
                element,
                part=document.part,
                state=state,
                style_map=state.style_map,
                numbering=state.numbering,
                part_name="word/document.xml",
                table_index=table_index,
            )
            _close_lists(state)
            if item is not None:
                _place(item, state)
            for extra in nested:
                _place(extra, state)
        elif kind == "sectPr":
            continue  # recorded via sections.iter_section_props
        elif kind == "altChunk":
            state.warn("unsupported", "w:altChunk content was skipped")


def _iter_body_blocks(parent: Any) -> Iterator[tuple[str, Any]]:
    """Yield ``(kind, element)`` for body-level blocks in order."""
    for child in parent:
        tag = child.tag
        if tag == P:
            yield ("p", child)
        elif tag == TBL:
            yield ("tbl", child)
        elif tag == qn("w:sectPr"):
            yield ("sectPr", child)
        elif tag == qn("w:altChunk"):
            yield ("altChunk", child)
        elif tag == SDT:
            content = child.find(SDT_CONTENT)
            if content is not None:
                yield from _iter_body_blocks(content)


def _report_unsupported(result: ParaResult, state: _State) -> None:
    if result.inline is None:
        return
    for kind in result.inline.unsupported:
        state.warn_once(f"unsupported-{kind}", f"Unsupported inline feature: {kind}")


def _dispatch(result: ParaResult, state: _State, paragraph_index: int) -> None:
    item = result.item
    if item is None:
        return  # empty paragraph: does not interrupt open lists
    if result.num_id is not None and isinstance(item, TextItem):
        _place_list_item(result, item, state)
        return
    _close_lists(state)
    if isinstance(item, SectionItem):
        # Pop sections at the same or deeper level before placing.
        while (
            state.section_stack
            and state.section_stack[-1].level >= item.level
        ):
            state.section_stack.pop()
    _place(item, state)
    if isinstance(item, SectionItem):
        state.section_stack.append(item)


def _place(item: DocumentItem, state: _State) -> None:
    if state.pending_page_break:
        item.metadata = {**item.metadata, "page_break_before": True}
        state.pending_page_break = False
    if item.layer != "body":
        state.furniture.append(item.id)
    elif state.section_stack:
        state.section_stack[-1].children.append(item.id)
    else:
        state.body.append(item.id)


def _place_list_item(
    result: ParaResult, item: TextItem, state: _State
) -> None:
    num_id = result.num_id
    ilvl = result.ilvl
    if num_id is None:
        return
    ctx = state.open_lists.get(num_id)
    if ctx is None:
        ctx = _ListContext()
        state.open_lists[num_id] = ctx

    # Pop deeper levels, then open any missing intermediate levels.
    while ctx.stack and ctx.stack[-1][0] > ilvl:
        ctx.stack.pop()
    if not ctx.stack or ctx.stack[-1][0] < ilvl:
        start = ctx.stack[-1][0] + 1 if ctx.stack else 0
        for level in range(start, ilvl + 1):
            group = _new_list_group(
                num_id=num_id,
                level=level,
                levels=result.levels,
                ordered=result.ordered,
                state=state,
            )
            parent = ctx.stack[-1][1] if ctx.stack else None
            if parent is not None:
                parent.children.append(group.id)
            else:
                _place(group, state)
            ctx.stack.append((level, group))
    ctx.stack[-1][1].children.append(item.id)


def _new_list_group(
    *,
    num_id: int,
    level: int,
    levels: dict[int, ListLevel],
    ordered: bool,
    state: _State,
) -> GroupItem:
    level_info = levels.get(level)
    metadata: dict[str, Any] = {
        "num_id": num_id,
        "ilvl": level,
        "list_style": "ordered" if ordered else "bullet",
    }
    if level_info is not None and level_info.num_fmt:
        metadata["num_fmt"] = level_info.num_fmt
    group = GroupItem(role="list", children=[], metadata=metadata)
    group.provenance.append(
        provenance.record(state.source_id, state.extractor, state.extractor_version)
    )
    state.items.append(group)
    return group


def _close_lists(state: _State) -> None:
    state.open_lists.clear()


def convert_comments(document: Any, state: _State) -> None:
    """Emit ``udr.docx:comment`` extension items for word/comments.xml."""
    if not state.options.include_comments:
        return
    part = _find_part(document, "/word/comments.xml")
    if part is None:
        return
    from udr_core.parsers.docx.headers import part_root

    root = part_root(part)
    if root is None:
        return
    if state.context.registry is not None:
        from udr_core.parsers.docx.extensions import register_docx_extensions

        register_docx_extensions(state.context.registry)
    from udr_core.models.elements import ExtensionItem
    from udr_core.parsers.docx.extensions import CommentPayload
    from udr_core.parsers.docx.inline import paragraph_inline

    for comment in root.findall(qn("w:comment")):
        comment_id = comment.get(qn("w:id"))
        if comment_id is None:
            continue
        texts = []
        for child in comment:
            if child.tag == P:
                result = paragraph_inline(child, part=part, state=state)
                if result.text.strip():
                    texts.append(result.text.strip())
        if not texts:
            continue
        payload = CommentPayload(
            author=comment.get(qn("w:author")),
            initials=comment.get(qn("w:initials")),
            date=comment.get(qn("w:date")),
            text="\n".join(texts),
            anchor_paragraph=state.comment_anchors.get(comment_id),
        )
        item = ExtensionItem(
            plugin=DOCX_PLUGIN,
            name="comment",
            version=DOCX_PLUGIN_VERSION,
            data=payload.model_dump(),
            layer="body",
            metadata={"part": "/word/comments.xml", "comment_id": comment_id},
        )
        item.provenance.append(
            provenance.record(
                state.source_id, state.extractor, state.extractor_version
            )
        )
        state.items.append(item)
        state.body.append(item.id)


def _find_part(document: Any, partname: str) -> Any | None:
    package = getattr(getattr(document, "part", None), "package", None)
    if package is None:
        return None
    for part in getattr(package, "parts", []):
        if str(getattr(part, "partname", "")) == partname:
            return part
    return None
