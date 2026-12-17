# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Block-level conversion: markdown-it block tokens -> UDR items.

The converter walks the flat token stream produced by ``MarkdownIt.parse``.
Container tokens (lists, blockquotes, footnotes, tables) are consumed as
balanced ``*_open``/``*_close`` ranges; every produced item receives
provenance with character-offset spans and 1-based source line metadata.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from markdown_it.token import Token

from udr_core.models.assets import Asset
from udr_core.models.elements import (
    DocumentItem,
    ExtensionItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.models.provenance import ProvenanceRecord, TextRange
from udr_core.parsers.markdown.extensions import (
    MARKDOWN_PLUGIN,
    MARKDOWN_PLUGIN_VERSION,
)
from udr_core.parsers.markdown.inline import (
    inline_content,
    is_task_checkbox,
    strip_task_checkbox,
)
from udr_core.parsers.markdown.options import MarkdownOptions

ParagraphRole = Literal["paragraph", "quote", "list_item", "footnote"]

_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
}
_ALIGN_RE = re.compile(r"text-align\s*:\s*(left|right|center)")


@dataclass
class _State:
    options: MarkdownOptions
    source_id: str
    extractor: str
    extractor_version: str
    text: str
    line_starts: list[int]
    items: list[DocumentItem] = field(default_factory=list)
    assets: dict[str, Asset] = field(default_factory=dict)
    roots: list[UUID] = field(default_factory=list)
    section_stack: list[SectionItem] = field(default_factory=list)
    document_title: str | None = None


def convert(
    tokens: list[Token], state: _State
) -> tuple[list[UUID], str | None, list[Asset]]:
    """Convert the top-level token stream.

    Returns ``(body_roots, document_title, assets)``.
    """
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.type == "heading_open":
            i = _heading_block(tokens, i, state)
            continue
        produced, i = _convert_block(tokens, i, state)
        for item in produced:
            _place(item, state)
    return state.roots, state.document_title, list(state.assets.values())


def _place(item: DocumentItem, state: _State) -> None:
    """Attach a top-level item to the current section or the body roots."""
    if state.section_stack:
        state.section_stack[-1].children.append(item.id)
    else:
        state.roots.append(item.id)


# -- token stream helpers -------------------------------------------------


def _container_end(tokens: list[Token], start: int) -> int:
    """Return the index of the ``*_close`` token matching ``tokens[start]``."""
    depth = 0
    for j in range(start, len(tokens)):
        nesting = tokens[j].nesting
        if nesting == 1:
            depth += 1
        elif nesting == -1:
            depth -= 1
            if depth == 0:
                return j
    return len(tokens) - 1


def _inner(tokens: list[Token], start: int, end: int) -> list[Token]:
    """Tokens strictly inside the container spanning [start, end]."""
    return tokens[start + 1 : end]


def _first_inline(tokens: list[Token]) -> Token | None:
    for token in tokens:
        if token.type == "inline":
            return token
    return None


def _attr(token: Token, name: str) -> str | None:
    for key, value in token.attrs.items():
        if key == name:
            return str(value)
    return None


def _span(token: Token, state: _State) -> tuple[TextRange | None, dict[str, Any]]:
    """Character span and source-line metadata for a block token."""
    line_meta: dict[str, Any] = {}
    span: TextRange | None = None
    if token.map:
        start_line, end_line = token.map
        line_meta["source_lines"] = {"start": start_line + 1, "end": end_line}
        start = (
            state.line_starts[start_line]
            if start_line < len(state.line_starts)
            else len(state.text)
        )
        end = (
            state.line_starts[end_line]
            if end_line < len(state.line_starts)
            else len(state.text)
        )
        span = TextRange(start=start, end=max(start, end))
    return span, line_meta


def _register(
    item: DocumentItem, token: Token, state: _State, *, method: str = "markdown"
) -> DocumentItem:
    """Attach provenance and source-line metadata, then record the item."""
    span, line_meta = _span(token, state)
    item.provenance.append(
        ProvenanceRecord(
            source_id=state.source_id,
            source_span=span,
            extraction_method=method,
            extractor=state.extractor,
            extractor_version=state.extractor_version,
        )
    )
    if line_meta:
        item.metadata = {**item.metadata, **line_meta}
    state.items.append(item)
    return item


def _merge_metadata(item: DocumentItem, extra: dict[str, Any]) -> None:
    item.metadata = {**item.metadata, **extra}


# -- block dispatch ---------------------------------------------------------


def _convert_block(
    tokens: list[Token], i: int, state: _State
) -> tuple[list[DocumentItem], int]:
    """Convert the block starting at ``tokens[i]``; returns (items, next_i)."""
    token = tokens[i]
    kind = token.type

    if kind == "heading_open":
        # Nested headings (inside lists/quotes) become heading TextItems;
        # top-level headings are handled by ``_heading_block``.
        end = _container_end(tokens, i)
        inline = _first_inline(_inner(tokens, i, end))
        text, runs = inline_content(inline.children) if inline else ("", None)
        level = int(token.tag[1]) if token.tag and token.tag[1:].isdigit() else 1
        return [
            _register(
                TextItem(text=text, role="heading", heading_level=level, runs=runs),
                token,
                state,
            )
        ], end + 1

    if kind == "paragraph_open":
        end = _container_end(tokens, i)
        inline = _first_inline(_inner(tokens, i, end))
        if inline is None:
            return [], end + 1
        item = _text_or_picture(inline, token, state, role="paragraph")
        return ([item] if item is not None else []), end + 1

    if kind in ("bullet_list_open", "ordered_list_open"):
        end = _container_end(tokens, i)
        ordered = kind == "ordered_list_open"
        start = 1
        if ordered:
            raw = _attr(token, "start")
            if raw is not None:
                try:
                    start = int(raw)
                except ValueError:
                    start = 1
        group = _convert_list(
            _inner(tokens, i, end), state, ordered=ordered, start=start
        )
        return [_register(group, token, state)], end + 1

    if kind == "blockquote_open":
        end = _container_end(tokens, i)
        inner_items = _convert_blocks(
            _inner(tokens, i, end), state, quote=True
        )
        if len(inner_items) == 1 and isinstance(inner_items[0], TextItem):
            return [inner_items[0]], end + 1
        group = GroupItem(
            role="generic",
            metadata={"blockquote": True},
            children=[item.id for item in inner_items],
        )
        return [_register(group, token, state)], end + 1

    if kind == "table_open":
        end = _container_end(tokens, i)
        table = _convert_table(_inner(tokens, i, end), state)
        return [_register(table, token, state)], end + 1

    if kind in ("fence", "code_block"):
        code = token.content
        if code.endswith("\n"):
            code = code[:-1]
        info = token.info.strip() or None
        language = info.split()[0] if info else None
        item = ExtensionItem(
            plugin=MARKDOWN_PLUGIN,
            name="code_block",
            version=MARKDOWN_PLUGIN_VERSION,
            data={"code": code, "language": language, "info": info},
        )
        return [_register(item, token, state)], i + 1

    if kind == "hr":
        item = ExtensionItem(
            plugin=MARKDOWN_PLUGIN,
            name="thematic_break",
            version=MARKDOWN_PLUGIN_VERSION,
            data={},
        )
        return [_register(item, token, state)], i + 1

    if kind == "html_block":
        if state.options.allow_html == "extension":
            item = ExtensionItem(
                plugin=MARKDOWN_PLUGIN,
                name="raw_html",
                version=MARKDOWN_PLUGIN_VERSION,
                data={"html": token.content},
            )
            return [_register(item, token, state)], i + 1
        text = token.content.strip("\n")
        if not text:
            return [], i + 1
        return [
            _register(TextItem(text=text, role="paragraph"), token, state)
        ], i + 1

    if kind == "footnote_block_open":
        end = _container_end(tokens, i)
        return _convert_footnotes(_inner(tokens, i, end), state), end + 1

    if kind == "inline":
        item = _text_or_picture(token, token, state, role="paragraph")
        return ([item] if item is not None else []), i + 1

    # Unknown or stray token (including *_close without opener): skip.
    return [], i + 1


def _heading_block(tokens: list[Token], i: int, state: _State) -> int:
    """Handle a top-level heading: manage the section stack, return next_i."""
    token = tokens[i]
    end = _container_end(tokens, i)
    inline = _first_inline(_inner(tokens, i, end))
    text, runs = inline_content(inline.children) if inline else ("", None)
    level = int(token.tag[1]) if token.tag and token.tag[1:].isdigit() else 1

    while state.section_stack and state.section_stack[-1].level >= level:
        state.section_stack.pop()
    section = SectionItem(level=level, title=text.strip() or None, title_runs=runs)
    _register(section, token, state)
    _place(section, state)
    state.section_stack.append(section)
    if state.document_title is None and text.strip():
        state.document_title = text.strip()
    return end + 1


def _convert_blocks(
    tokens: list[Token],
    state: _State,
    *,
    quote: bool = False,
    paragraph_role: ParagraphRole = "paragraph",
) -> list[DocumentItem]:
    """Convert a token range to items (used for nested containers)."""
    items: list[DocumentItem] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.type == "paragraph_open" and paragraph_role != "paragraph":
            end = _container_end(tokens, i)
            inline = _first_inline(_inner(tokens, i, end))
            if inline is not None:
                item = _text_or_picture(
                    inline, token, state, role=paragraph_role
                )
                if item is not None:
                    items.append(item)
            i = end + 1
            continue
        produced, i = _convert_block(tokens, i, state)
        if quote:
            for item in produced:
                if isinstance(item, TextItem) and item.role == "paragraph":
                    item.role = "quote"
        items.extend(produced)
    return items


def _text_or_picture(
    inline: Token,
    block_token: Token,
    state: _State,
    *,
    role: ParagraphRole,
) -> DocumentItem | None:
    """Build a TextItem, or a PictureItem when the paragraph is one image."""
    picture = _sole_image(inline)
    if picture is not None:
        src = _attr(picture, "src") or ""
        if src:
            asset = asset_for(state, src)
            title = _attr(picture, "title")
            item = PictureItem(
                asset_id=asset.id,
                alt_text=picture.content or None,
                caption=None,
                metadata={"image_title": title} if title else {},
            )
            return _register(item, block_token, state)
    text, runs = inline_content(inline.children)
    if not text.strip() and runs is None:
        return None
    _register_image_assets(state, runs)
    return _register(
        TextItem(text=text, role=role, runs=runs), block_token, state
    )


def _sole_image(inline: Token) -> Token | None:
    """Return the image token when the inline content is exactly one image."""
    meaningful = [
        child
        for child in (inline.children or [])
        if child.type not in ("softbreak", "hardbreak")
        and not (child.type == "text" and not child.content.strip())
    ]
    if len(meaningful) == 1 and meaningful[0].type == "image":
        return meaningful[0]
    return None


def _register_image_assets(state: _State, runs: list[TextRun] | None) -> None:
    if not runs:
        return
    for run in runs:
        if run.image:
            asset_for(state, run.image)


# -- lists ------------------------------------------------------------------


def _convert_list(
    inner: list[Token], state: _State, *, ordered: bool, start: int
) -> GroupItem:
    children: list[UUID] = []
    i = 0
    while i < len(inner):
        token = inner[i]
        if token.type == "list_item_open":
            end = _container_end(inner, i)
            item_inner = _inner(inner, i, end)
            task_state = _task_state(item_inner)
            if task_state is not None:
                _strip_first_checkbox(item_inner)
            item_children = _convert_blocks(
                item_inner, state, paragraph_role="list_item"
            )
            if task_state is not None and item_children:
                _merge_metadata(item_children[0], {"task_state": task_state})
            if len(item_children) == 1:
                children.append(item_children[0].id)
            elif item_children:
                # Complex item (multiple blocks or nested lists): wrap so
                # the nested content stays inside this list item.
                wrapper = GroupItem(
                    role="generic",
                    metadata={"list_item": True},
                    children=[child.id for child in item_children],
                )
                _register(wrapper, token, state)
                children.append(wrapper.id)
            i = end + 1
        else:
            i += 1
    metadata: dict[str, Any] = {
        "list_style": "ordered" if ordered else "unordered"
    }
    if ordered and start != 1:
        metadata["start"] = start
    return GroupItem(role="list", metadata=metadata, children=children)


def _task_state(item_inner: list[Token]) -> str | None:
    """Detect a GFM task-list checkbox in a list item's first inline token."""
    for token in item_inner:
        if token.type == "inline" and token.children:
            first = token.children[0]
            if is_task_checkbox(first):
                return "checked" if "checked" in first.content else "unchecked"
            return None
    return None


def _strip_first_checkbox(item_inner: list[Token]) -> None:
    """Remove the checkbox html_inline token from the first inline child."""
    for token in item_inner:
        if token.type == "inline" and token.children:
            token.children = strip_task_checkbox(token.children)
            return


# -- tables -----------------------------------------------------------------


def _convert_table(inner: list[Token], state: _State) -> TableItem:
    header_rows: list[TableRow] = []
    body_rows: list[TableRow] = []
    aligns: list[str | None] = []
    in_head = False
    i = 0
    while i < len(inner):
        token = inner[i]
        if token.type == "thead_open":
            in_head = True
        elif token.type == "tbody_open":
            in_head = False
        elif token.type == "tr_open":
            row, next_i, row_aligns = _convert_row(inner, i + 1)
            if row is not None:
                (header_rows if in_head else body_rows).append(row)
                if not aligns:
                    aligns = row_aligns
            i = next_i
            continue
        i += 1
    rows = header_rows + body_rows
    if not rows:
        rows = [TableRow(cells=[TableCell(text="")])]
    metadata: dict[str, Any] = {}
    if any(aligns):
        # One entry per column; None means the source declared no alignment.
        metadata["column_align"] = aligns
    return TableItem(rows=rows, header_row_count=len(header_rows), metadata=metadata)


def _convert_row(
    inner: list[Token], i: int
) -> tuple[TableRow | None, int, list[str | None]]:
    """Convert cells until ``tr_close``; returns (row, next_index, aligns)."""
    cells: list[TableCell] = []
    aligns: list[str | None] = []
    while i < len(inner):
        token = inner[i]
        if token.type == "tr_close":
            break
        if token.type in ("th_open", "td_open"):
            is_header = token.type == "th_open"
            aligns.append(_cell_align(token))
            inline = None
            j = i + 1
            while j < len(inner) and inner[j].type not in (
                "th_close",
                "td_close",
            ):
                if inner[j].type == "inline":
                    inline = inner[j]
                    break
                j += 1
            text, runs = (
                inline_content(inline.children) if inline is not None else ("", None)
            )
            cells.append(TableCell(text=text, is_header=is_header, runs=runs))
            while j < len(inner) and inner[j].type not in ("th_close", "td_close"):
                j += 1
            i = j + 1
            continue
        i += 1
    if not cells:
        return None, i, aligns
    return TableRow(cells=cells), i, aligns


def _cell_align(token: Token) -> str | None:
    style = _attr(token, "style")
    if style is None:
        return None
    match = _ALIGN_RE.search(style)
    return match.group(1) if match else None


# -- footnotes ---------------------------------------------------------------


def _convert_footnotes(inner: list[Token], state: _State) -> list[DocumentItem]:
    items: list[DocumentItem] = []
    i = 0
    while i < len(inner):
        token = inner[i]
        if token.type == "footnote_open":
            end = _container_end(inner, i)
            label = _footnote_label(token)
            children = _convert_blocks(
                _inner(inner, i, end), state, paragraph_role="footnote"
            )
            for child in children:
                _merge_metadata(child, {"footnote_label": label})
            items.extend(children)
            i = end + 1
        else:
            i += 1
    return items


def _footnote_label(token: Token) -> str:
    meta = getattr(token, "meta", None) or {}
    label = meta.get("label")
    return str(label) if label is not None else ""


# -- images ------------------------------------------------------------------


def asset_for(state: _State, src: str) -> Asset:
    """Return (creating if needed) the ``Asset`` record for an image source.

    Never fetches remote or local content; the asset records the reference
    and any metadata derivable without reading the bytes.
    """
    existing = state.assets.get(src)
    if existing is not None:
        return existing
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]
    asset = Asset(
        id=f"md-asset-{digest}",
        uri=src,
        media_type=_media_type_for(src),
        filename=_filename_for(src),
    )
    state.assets[src] = asset
    return asset


def _media_type_for(src: str) -> str:
    lowered = src.lower()
    path = lowered.split("?", 1)[0].split("#", 1)[0]
    for suffix, media_type in _MEDIA_TYPES.items():
        if path.endswith(suffix):
            return media_type
    if lowered.startswith("data:image/"):
        head = lowered.split(",", 1)[0]
        mime = head[5:].split(";", 1)[0]
        if mime:
            return mime
    return "application/octet-stream"


def _filename_for(src: str) -> str | None:
    path = src.split("?", 1)[0].split("#", 1)[0]
    if "://" in path:
        path = path.rsplit("/", 1)[-1]
    name = path.rsplit("/", 1)[-1]
    return name or None
