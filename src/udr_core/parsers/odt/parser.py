# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""ODT ingestion: ODF package -> UDR ``Document``.

Reads ``content.xml`` (block + inline content), ``styles.xml``
(character/paragraph/table styles, list styles, master pages with
headers/footers and page layouts) and ``meta.xml`` (title) out of the
ODF zip package. Block mapping:

- ``text:h`` -> ``SectionItem`` hierarchy by ``text:outline-level``
- ``text:p`` -> ``TextItem`` (styled runs via ``text:span``/``text:a``)
- ``text:list`` -> nested ``GroupItem(role=list)`` + ``list_item`` items
- ``table:table`` -> ``TableItem`` with spans/header rows/repeats
- ``draw:frame`` -> ``PictureItem`` (image) or transparent text box
- ``office:footnote``/``office:endnote`` -> footnote runs + items
- ``office:annotation`` -> ``annotation`` items when ``include_notes``
- ``text:section`` -> named ``SectionItem`` container
- master-page ``style:header``/``style:footer`` -> furniture items

Page layouts cannot be reproduced without a layout engine; master-page
and page-layout names are recorded in ``metadata["page_layouts"]``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.models.provenance import ProvenanceRecord
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.epub.assets import materialize, media_type_for
from udr_core.parsers.epub.xml import (
    attr,
    child_named,
    children_named,
    local_name,
    parse_xml,
)
from udr_core.parsers.odt.options import OdtOptions
from udr_core.parsers.package import (
    PackageError,
    PackageReader,
    PackageWarnings,
    check_zip_container,
    is_ole_container,
    open_archive,
)

CONTENT_MEMBER = "content.xml"
STYLES_MEMBER = "styles.xml"
META_MEMBER = "meta.xml"

# Inline elements that carry no preservable text.
_INLINE_SKIP = {
    "bookmark-start",
    "bookmark-end",
    "index-mark-start",
    "index-mark-end",
    "index-source-style",
    "ruby-text",
    "script",
    "execute",
}

# Block-level elements skipped entirely (metadata/index machinery).
_BLOCK_SKIP = {
    "bookmark-start",
    "bookmark-end",
    "index-mark-start",
    "index-mark-end",
    "meta",
    "user-field",
    "script",
    "execute",
    "alphabetical-index",
    "table-of-content",
    "illustration-index",
    "object",
    "object-ole",
    "soft-page-break",
}

# Subtrees whose paragraphs must not leak into enclosing cell text.
_CELL_SKIP = _BLOCK_SKIP | {
    "footnote", "endnote", "annotation", "note", "table", "section",
}

_MAX_CELL_REPEAT = 100

_FONT_UNITS_TO_PT = {
    "pt": 1.0,
    "pc": 12.0,
    "in": 72.0,
    "cm": 72.0 / 2.54,
    "mm": 72.0 / 25.4,
}

_FONT_SIZE_RE = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(pt|pc|in|cm|mm)\b")

_TextRole = Literal[
    "paragraph", "title", "heading", "caption",
    "footnote", "quote", "list_item", "other",
]


@dataclass
class _CharProps:
    """Resolved character properties for one named style."""

    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    code: bool = False
    font_size: float | None = None


@dataclass
class _RunSeg:
    text: str
    props: _CharProps
    link: str | None = None
    footnote: str | None = None


@dataclass
class _NoteRef:
    kind: str  # "footnote" | "endnote" | "annotation" | "note"
    label: str
    body: Any  # note-body element holding block content


@dataclass
class _State:
    items: list[DocumentItem] = field(default_factory=list)
    body: list[UUID] = field(default_factory=list)
    furniture: list[UUID] = field(default_factory=list)
    assets: list[Asset] = field(default_factory=list)
    stored: dict[str, str] = field(default_factory=dict)
    warnings: PackageWarnings | None = None
    source_id: str = ""
    extractor: str = "odt"
    extractor_version: str = "0.1.0"
    options: OdtOptions | None = None
    # style-name -> raw text-properties dict (unmerged)
    char_styles: dict[str, dict[str, str]] = field(default_factory=dict)
    style_parents: dict[str, str] = field(default_factory=dict)
    # text:list-style name -> ordered?
    list_styles: dict[str, bool] = field(default_factory=dict)
    # master-page name -> layout/header/footer record
    master_pages: dict[str, dict[str, Any]] = field(default_factory=dict)
    master_page_order: list[str] = field(default_factory=list)
    used_master_pages: set[str] = field(default_factory=set)
    notes: list[_NoteRef] = field(default_factory=list)
    assets_dir: Path | None = None
    reader: PackageReader | None = None
    section_stack: list[tuple[int, UUID]] = field(default_factory=list)


class OdtParser(BaseParser):
    """Parse ODT (and other flat ODF text) packages."""

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="odt",
        extensions=[".odt"],
        priority=10,
        description="ODF text document ingestion",
    )
    options_model: ClassVar[type[BaseModel]] = OdtOptions

    # -- public API ---------------------------------------------------------

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, OdtOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data,
            media_type="application/vnd.oasis.opendocument.text",
        )
        warnings = PackageWarnings()

        if is_ole_container(data):
            raise self.fail(
                "encrypted",
                "ODF container is an OLE compound file (encrypted or "
                "legacy .sxw); only flat ODF is supported",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        try:
            infos = check_zip_container(data)
        except PackageError as exc:
            code = "not-odt" if exc.code == "not-package" else exc.code
            raise self.fail(
                code, exc.message, context=context,
                phase="inspect", recoverable=False,
            ) from exc
        names = {info.filename for info in infos}
        if CONTENT_MEMBER not in names:
            raise self.fail(
                "not-odt",
                "ODF package lacks content.xml",
                context=context,
                phase="inspect",
                recoverable=False,
            )

        try:
            archive = open_archive(data)
        except PackageError as exc:
            raise self.fail(
                exc.code, exc.message, context=context,
                phase="inspect", recoverable=False,
            ) from exc
        try:
            reader = PackageReader(
                archive,
                max_member_bytes=options.max_member_bytes,
                warnings=warnings,
            )
            return self._build_document(
                reader,
                options=options,
                context=context,
                source_record=source_record,
                warnings=warnings,
            )
        finally:
            archive.close()

    # -- styles ----------------------------------------------------------------

    @staticmethod
    def _text_props_of(style_el: Any) -> dict[str, str]:
        """Collect ``style:text-properties`` attributes of one style."""
        props: dict[str, str] = {}
        tp = child_named(style_el, "text-properties")
        if tp is not None:
            for key, value in tp.attrib.items():
                props[key.rsplit("}", 1)[-1]] = value
        return props

    @staticmethod
    def _parse_font_size(raw: str | None) -> float | None:
        if not raw:
            return None
        match = _FONT_SIZE_RE.match(raw)
        if match is None:
            return None
        value = float(match.group(1)) * _FONT_UNITS_TO_PT[match.group(2)]
        return round(value, 2) if value > 0 else None

    @classmethod
    def _props_to_char(cls, props: dict[str, str]) -> _CharProps:
        weight = props.get("font-weight", "")
        font_style = props.get("font-style", "")
        underline = props.get("text-underline-style", "none")
        strike = props.get("text-line-through-style", "none")
        font_name = props.get("font-name", "")
        return _CharProps(
            bold=weight in ("bold", "bolder"),
            italic=font_style in ("italic", "oblique"),
            underline=underline not in ("", "none"),
            strike=strike not in ("", "none"),
            code=bool(re.search(r"courier|consolas|mono", font_name, re.I)),
            font_size=cls._parse_font_size(props.get("font-size")),
        )

    def _index_styles(self, root: Any, state: _State) -> None:
        """Index ``style:style`` text properties and parents."""
        for style_el in root.iter():
            if local_name(style_el.tag) != "style":
                continue
            name = attr(style_el, "name")
            if not name:
                continue
            parent = attr(style_el, "parent-style-name")
            if parent:
                state.style_parents[name] = parent
            props = self._text_props_of(style_el)
            if props:
                state.char_styles[name] = props

    def _index_list_styles(self, root: Any, state: _State) -> None:
        for el in root.iter():
            if local_name(el.tag) != "list-style":
                continue
            name = attr(el, "name")
            if not name:
                continue
            ordered = any(
                local_name(child.tag) == "list-level-style-number"
                for child in el.iter()
            )
            state.list_styles[name] = ordered

    def _index_master_pages(self, root: Any, state: _State) -> None:
        for el in root.iter():
            if local_name(el.tag) != "master-page":
                continue
            name = attr(el, "name")
            if not name:
                continue
            entry: dict[str, Any] = {
                "page_layout": attr(el, "page-layout-name"),
                "header": None,
                "footer": None,
            }
            for child in el:
                cname = local_name(child.tag)
                if cname == "header":
                    entry["header"] = child
                elif cname == "footer":
                    entry["footer"] = child
            if name not in state.master_pages:
                state.master_page_order.append(name)
            state.master_pages[name] = entry

    def _char_props(
        self, state: _State, style_name: str | None
    ) -> _CharProps:
        """Resolve a style name through its parent chain."""
        if not style_name:
            return _CharProps()
        seen: set[str] = set()
        merged: dict[str, str] = {}
        name: str | None = style_name
        while name and name not in seen:
            seen.add(name)
            props = state.char_styles.get(name)
            if props:
                for key, value in props.items():
                    merged.setdefault(key, value)
            name = state.style_parents.get(name)
        return self._props_to_char(merged)

    # -- inline ---------------------------------------------------------------

    def _emit_seg(
        self,
        segs: list[_RunSeg],
        text: str,
        props: _CharProps,
        *,
        link: str | None = None,
        footnote: str | None = None,
    ) -> None:
        if text:
            segs.append(
                _RunSeg(text=text, props=props, link=link, footnote=footnote)
            )

    def _inline_walk(
        self,
        el: Any,
        state: _State,
        segs: list[_RunSeg],
        *,
        props: _CharProps,
        link: str | None = None,
    ) -> None:
        """Walk mixed inline content, appending styled segments."""
        if el.text:
            self._emit_seg(segs, el.text, props, link=link)
        for child in el:
            name = local_name(child.tag)
            tail_link = link
            if name in _INLINE_SKIP:
                pass
            elif name == "s":
                count = attr(child, "c")
                spaces = " " * (
                    int(count) if count and count.isdigit() else 1
                )
                self._emit_seg(segs, spaces, props, link=link)
            elif name == "tab":
                self._emit_seg(segs, "\t", props, link=link)
            elif name == "line-break":
                self._emit_seg(segs, "\n", props, link=link)
            elif name in ("soft-page-break", "soft-line-break"):
                pass
            elif name in ("footnote", "endnote"):
                self._note_reference(child, state, segs, props, link)
            elif name == "annotation":
                self._annotation_reference(child, state)
            elif name == "a":
                href = attr(child, "href")
                child_props = self._merge_props(
                    props, self._char_props(state, attr(child, "style-name"))
                )
                self._inline_walk(
                    child, state, segs, props=child_props,
                    link=href or link,
                )
                tail_link = link
            elif name == "note":
                self._note_body_only(child, state)
            else:
                # text:span and any unknown inline element: preserve text.
                child_props = self._merge_props(
                    props, self._char_props(state, attr(child, "style-name"))
                )
                self._inline_walk(
                    child, state, segs, props=child_props, link=link
                )
            if child.tail:
                self._emit_seg(segs, child.tail, props, link=tail_link)

    @staticmethod
    def _merge_props(base: _CharProps, over: _CharProps) -> _CharProps:
        return _CharProps(
            bold=base.bold or over.bold,
            italic=base.italic or over.italic,
            underline=base.underline or over.underline,
            strike=base.strike or over.strike,
            code=base.code or over.code,
            font_size=(
                over.font_size if over.font_size is not None
                else base.font_size
            ),
        )

    def _note_reference(
        self,
        el: Any,
        state: _State,
        segs: list[_RunSeg],
        props: _CharProps,
        link: str | None,
    ) -> None:
        """Handle ``office:footnote``/``office:endnote`` inline."""
        note = child_named(el, "note")
        if note is None:
            return
        citation = child_named(note, "note-citation")
        label = ""
        if citation is not None:
            label = "".join(citation.itertext()).strip()
        body = child_named(note, "note-body")
        if body is not None:
            state.notes.append(
                _NoteRef(kind=local_name(el.tag), label=label, body=body)
            )
        self._emit_seg(
            segs, label or " ", props, link=link, footnote=label or None
        )

    def _annotation_reference(self, el: Any, state: _State) -> None:
        """Handle ``office:annotation`` (comment) inline."""
        if state.options is None or not state.options.include_notes:
            return
        note = child_named(el, "note")
        if note is None:
            return
        citation = child_named(note, "note-citation")
        author = attr(citation, "author") if citation is not None else None
        label = (
            "".join(citation.itertext()).strip()
            if citation is not None else ""
        )
        body = child_named(note, "note-body")
        if body is None:
            return
        state.notes.append(
            _NoteRef(
                kind="annotation",
                label=author or label or "annotation",
                body=body,
            )
        )

    def _note_body_only(self, el: Any, state: _State) -> None:
        body = child_named(el, "note-body")
        if body is not None:
            state.notes.append(_NoteRef(kind="note", label="", body=body))

    def _inline(
        self, el: Any, state: _State
    ) -> tuple[str, list[TextRun] | None]:
        """Convert an inline container to ``(text, runs)``."""
        segs: list[_RunSeg] = []
        base = self._char_props(state, attr(el, "style-name"))
        self._inline_walk(el, state, segs, props=base)
        text = "".join(seg.text for seg in segs)
        # Merge adjacent segments with identical styling.
        merged: list[_RunSeg] = []
        for seg in segs:
            if (
                merged
                and merged[-1].link == seg.link
                and merged[-1].footnote == seg.footnote
                and merged[-1].props == seg.props
            ):
                merged[-1].text += seg.text
            else:
                merged.append(seg)
        plain = all(
            not (
                s.props.bold or s.props.italic or s.props.underline
                or s.props.strike or s.props.code or s.link or s.footnote
            )
            for s in merged
        )
        runs = None if plain else [self._to_run(s) for s in merged]
        return text, runs

    @staticmethod
    def _to_run(seg: _RunSeg) -> TextRun:
        return TextRun(
            text=seg.text,
            bold=seg.props.bold,
            italic=seg.props.italic,
            underline=seg.props.underline,
            strike=seg.props.strike,
            code=seg.props.code,
            link=seg.link,
            footnote=seg.footnote,
        )

    # -- provenance -----------------------------------------------------------

    def _provenance(self, state: _State) -> list[ProvenanceRecord]:
        return [
            ProvenanceRecord(
                source_id=state.source_id,
                extraction_method="odt",
                extractor=state.extractor,
                extractor_version=state.extractor_version,
            )
        ]

    def _emit(self, item: DocumentItem, parent: list[UUID], state: _State) -> None:
        item.provenance = self._provenance(state)
        state.items.append(item)
        parent.append(item.id)

    @staticmethod
    def _hidden(el: Any) -> bool:
        return attr(el, "display") == "none"

    # -- blocks ------------------------------------------------------------------

    def _para_item(
        self,
        el: Any,
        state: _State,
        *,
        role: _TextRole = "paragraph",
    ) -> TextItem | None:
        options = state.options
        if self._hidden(el) and (options is None or not options.include_hidden):
            return None
        text, runs = self._inline(el, state)
        if not text.strip():
            return None
        metadata: dict[str, Any] = {}
        style_name = attr(el, "style-name")
        if style_name:
            metadata["style_name"] = style_name
        props = self._char_props(state, style_name)
        if props.font_size is not None:
            metadata["font_size"] = props.font_size
        return TextItem(text=text, role=role, runs=runs, metadata=metadata)

    def _heading_item(
        self, el: Any, state: _State, level: int
    ) -> SectionItem | None:
        options = state.options
        if self._hidden(el) and (options is None or not options.include_hidden):
            return None
        text, runs = self._inline(el, state)
        style_name = attr(el, "style-name")
        metadata: dict[str, Any] = {}
        if style_name:
            metadata["style_name"] = style_name
        return SectionItem(
            level=max(level, 1),
            title=text.strip() or None,
            title_runs=runs,
            metadata=metadata,
        )

    def _walk_list(
        self, el: Any, state: _State, parent: list[UUID]
    ) -> None:
        style_name = attr(el, "style-name")
        ordered = state.list_styles.get(style_name or "", False)
        metadata: dict[str, Any] = {
            "list_style": "ordered" if ordered else "bullet",
        }
        if style_name:
            metadata["list_style_name"] = style_name
        group = GroupItem(role="list", children=[], metadata=metadata)
        self._emit(group, parent, state)
        for item_el in children_named(el, "list-item"):
            self._walk_list_item(item_el, state, group.children)

    def _walk_list_item(
        self, item_el: Any, state: _State, parent: list[UUID]
    ) -> None:
        for child in item_el:
            name = local_name(child.tag)
            if name == "p":
                item = self._para_item(child, state, role="list_item")
                if item is not None:
                    self._emit(item, parent, state)
            elif name == "list":
                self._walk_list(child, state, parent)
            elif name == "list-header":
                for p in children_named(child, "p"):
                    item = self._para_item(p, state, role="list_item")
                    if item is not None:
                        self._emit(item, parent, state)
            elif name in _BLOCK_SKIP:
                continue
            else:
                self._dispatch_block(child, state, parent)

    def _cell_paragraphs(self, cell_el: Any) -> list[Any]:
        """``text:p`` descendants of a cell, excluding nested tables
        and note bodies."""
        paras: list[Any] = []

        def visit(el: Any) -> None:
            for child in el:
                name = local_name(child.tag)
                if name in _CELL_SKIP:
                    continue
                if name == "p":
                    paras.append(child)
                    continue
                visit(child)

        visit(cell_el)
        return paras

    def _cell_text(
        self, cell_el: Any, state: _State
    ) -> tuple[str, list[TextRun] | None]:
        paras = self._cell_paragraphs(cell_el)
        texts: list[str] = []
        runs: list[TextRun] = []
        for p in paras:
            text, r = self._inline(p, state)
            texts.append(text)
            if r:
                runs.extend(r)
        # Styled runs are only meaningful for single-paragraph cells;
        # multi-paragraph cells keep flattened text (documented).
        if len(paras) == 1 and runs:
            return texts[0], runs
        return "\n".join(texts), None

    def _table_rows(self, table_el: Any) -> list[tuple[Any, bool]]:
        """``(row, in_header)`` pairs; nested tables are skipped."""
        rows: list[tuple[Any, bool]] = []

        def visit(el: Any, in_header: bool) -> None:
            for child in el:
                name = local_name(child.tag)
                if name == "table":
                    continue  # nested table: not part of this grid
                if name == "table-row":
                    rows.append((child, in_header))
                    continue
                visit(child, in_header or name == "table-header-rows")

        visit(table_el, False)
        return rows

    @staticmethod
    def _row_cells(tr: Any) -> list[Any]:
        return [
            child
            for child in tr
            if local_name(child.tag)
            in ("table-cell", "covered-table-cell")
        ]

    def _walk_table(
        self, el: Any, state: _State, parent: list[UUID]
    ) -> None:
        rows: list[TableRow] = []
        header_rows = 0
        seen_non_header = False
        for tr, in_header in self._table_rows(el):
            if in_header and not seen_non_header:
                header_rows += 1
            elif not in_header:
                seen_non_header = True
            cells: list[TableCell] = []
            for cell in self._row_cells(tr):
                if local_name(cell.tag) == "covered-table-cell":
                    continue
                colspan = max(
                    int(attr(cell, "number-columns-spanned") or "1"), 1
                )
                rowspan = max(
                    int(attr(cell, "number-rows-spanned") or "1"), 1
                )
                try:
                    repeat = int(
                        attr(cell, "number-columns-repeated") or "1"
                    )
                except ValueError:
                    repeat = 1
                if repeat > _MAX_CELL_REPEAT:
                    if state.warnings is not None:
                        state.warnings.add(
                            "cell-repeat-truncated",
                            f"table cell repeated {repeat} times; "
                            f"capped at {_MAX_CELL_REPEAT}",
                        )
                    repeat = _MAX_CELL_REPEAT
                text, runs = self._cell_text(cell, state)
                for _ in range(repeat):
                    cells.append(
                        TableCell(
                            text=text,
                            is_header=in_header,
                            row_span=rowspan,
                            column_span=colspan,
                            runs=runs,
                        )
                    )
            if not cells:
                cells = [TableCell(text="", is_header=in_header)]
            rows.append(TableRow(cells=cells))
        if not rows:
            return
        metadata: dict[str, Any] = {}
        name = attr(el, "name")
        if name:
            metadata["table_name"] = name
        style_name = attr(el, "style-name")
        if style_name:
            metadata["style_name"] = style_name
        item = TableItem(
            rows=rows,
            header_row_count=header_rows,
            metadata=metadata,
        )
        self._emit(item, parent, state)

    def _place_heading(
        self, el: Any, state: _State, parent: list[UUID]
    ) -> None:
        try:
            level = int(attr(el, "outline-level") or "1")
        except ValueError:
            level = 1
        section = self._heading_item(el, state, level)
        if section is None:
            return
        stack = state.section_stack
        while stack and stack[-1][0] >= level and stack[-1][0] != 0:
            stack.pop()
        children = (
            self._section_children(state, stack[-1][1])
            if stack
            else parent
        )
        self._emit(section, children, state)
        stack.append((level, section.id))

    @staticmethod
    def _section_children(state: _State, section_id: UUID) -> list[UUID]:
        for item in state.items:
            if item.id == section_id and isinstance(item, SectionItem):
                return item.children
        return []

    def _walk_odf_section(
        self, el: Any, state: _State, parent: list[UUID]
    ) -> None:
        name = attr(el, "name")
        style_name = attr(el, "style-name")
        if style_name:
            state.used_master_pages.add(style_name)
        metadata: dict[str, Any] = {}
        if name:
            metadata["section_name"] = name
        if style_name:
            metadata["style_name"] = style_name
        section = SectionItem(level=1, title=name or style_name, metadata=metadata)
        self._emit(section, parent, state)
        state.section_stack.append((0, section.id))
        try:
            self._walk_blocks(el, state, section.children)
        finally:
            state.section_stack.pop()

    def _walk_blocks(self, el: Any, state: _State, parent: list[UUID]) -> None:
        """Dispatch block-level children of ``el``."""
        for child in el:
            self._dispatch_block(child, state, parent)

    def _current_children(
        self, state: _State, parent: list[UUID]
    ) -> list[UUID]:
        """Children list of the innermost open section, else ``parent``."""
        if state.section_stack:
            return self._section_children(state, state.section_stack[-1][1])
        return parent

    def _dispatch_block(
        self, child: Any, state: _State, parent: list[UUID]
    ) -> None:
        """Handle one block-level element (``child`` itself)."""
        name = local_name(child.tag)
        if name == "h":
            self._place_heading(child, state, parent)
        elif name == "p":
            item = self._para_item(child, state)
            if item is not None:
                target = self._current_children(state, parent)
                self._emit(item, target, state)
        elif name == "list":
            self._walk_list(child, state, self._current_children(state, parent))
        elif name == "table":
            self._walk_table(child, state, self._current_children(state, parent))
        elif name == "section":
            self._walk_odf_section(
                child, state, self._current_children(state, parent)
            )
        elif name == "frame":
            self._walk_frame(child, state, self._current_children(state, parent))
        elif name in ("g", "text-box", "changed-region", "insertion"):
            self._walk_blocks(child, state, parent)
        elif name in _BLOCK_SKIP or name == "deletion":
            return
        elif len(child):
            # Unknown container: recurse to preserve content.
            self._walk_blocks(child, state, parent)

    def _walk_frame(self, el: Any, state: _State, parent: list[UUID]) -> None:
        image = child_named(el, "image")
        if image is not None:
            href = attr(image, "href")
            if href:
                item = self._picture_item(el, image, href, state)
                if item is not None:
                    self._emit(item, parent, state)
                    return
        # Text box or other frame content: recurse transparently.
        for child in el:
            name = local_name(child.tag)
            if name in ("text-box", "g"):
                self._walk_blocks(child, state, parent)
            elif name == "table":
                self._walk_table(child, state, parent)

    def _picture_item(
        self,
        frame: Any,
        image: Any,
        href: str,
        state: _State,
    ) -> PictureItem | None:
        member = href.lstrip("/")
        reader = state.reader
        if reader is None:
            return None
        blob = reader.member(member, what="image", warn_missing=False)
        if blob is None:
            if state.warnings is not None:
                state.warnings.add(
                    "missing-image", f"image member {member!r} not found"
                )
            return None
        digest = hashlib.sha256(member.encode()).hexdigest()[:16]
        asset = Asset(
            id=f"odt-{digest}",
            uri=member,
            media_type=media_type_for(member, b""),
        )
        warn = (
            state.warnings.add
            if state.warnings is not None
            else lambda code, message: None
        )
        materialize(
            reader.archive,
            member,
            asset,
            assets_dir=state.assets_dir,
            max_member_bytes=reader.max_member_bytes,
            warn=warn,
            stored=state.stored,
        )
        state.assets.append(asset)
        alt = attr(frame, "name") or attr(frame, "desc") or attr(image, "name")
        caption = attr(frame, "title") or attr(image, "title")
        return PictureItem(
            asset_id=asset.id,
            caption=caption,
            alt_text=alt,
            metadata={"member": member},
        )

    # -- notes / furniture ---------------------------------------------------------

    def _emit_notes(self, state: _State, parent: list[UUID]) -> None:
        """Convert collected note bodies to footnote/annotation items."""
        for note in state.notes:
            for p in self._cell_paragraphs(note.body):
                item = self._para_item(p, state)
                if item is None:
                    continue
                if note.kind == "annotation":
                    item.role = "other"
                    item.metadata["annotation"] = True
                    item.metadata["annotation_author"] = note.label
                else:
                    item.role = "footnote"
                    item.metadata["note_kind"] = (
                        "endnote" if note.kind == "endnote" else "footnote"
                    )
                    if note.label:
                        item.metadata["note_label"] = note.label
                self._emit(item, parent, state)

    def _emit_furniture(
        self, state: _State, header_footer_el: Any, layer: str
    ) -> None:
        for p in header_footer_el.iter():
            if local_name(p.tag) != "p":
                continue
            item = self._para_item(p, state, role="other")
            if item is None:
                continue
            item.layer = layer
            item.metadata["furniture"] = True
            self._emit(item, state.furniture, state)

    # -- document --------------------------------------------------------------------

    def _meta_title(self, reader: PackageReader) -> str | None:
        blob = reader.member(META_MEMBER, what="meta.xml", warn_missing=False)
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="meta.xml")
        except ValueError:
            return None
        for el in root.iter():
            if local_name(el.tag) == "title" and el.text:
                return el.text.strip() or None
        return None

    def _build_document(
        self,
        reader: PackageReader,
        *,
        options: OdtOptions,
        context: ParserContext,
        source_record: Any,
        warnings: PackageWarnings,
    ) -> Document:
        content_blob = reader.member(
            CONTENT_MEMBER, what="content.xml", required=True
        )
        if content_blob is None:
            raise self.fail(
                "not-odt",
                "ODT package has no content.xml",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        try:
            content_root = parse_xml(content_blob, what="content.xml")
        except ValueError as exc:
            raise self.fail(
                "parse-error", str(exc), context=context,
                phase="parse", recoverable=False,
            ) from exc

        state = _State(
            source_id=source_record.id,
            extractor=self.metadata.name,
            extractor_version=self.metadata.version,
            options=options,
            warnings=warnings,
            assets_dir=context.assets_dir,
            reader=reader,
        )

        # styles.xml carries common/automatic/master styles; content.xml
        # carries document automatic styles — index both.
        styles_blob = reader.member(
            STYLES_MEMBER, what="styles.xml", warn_missing=False
        )
        if styles_blob is not None:
            try:
                styles_root = parse_xml(styles_blob, what="styles.xml")
            except ValueError:
                styles_root = None
            if styles_root is not None:
                self._index_styles(styles_root, state)
                self._index_list_styles(styles_root, state)
                self._index_master_pages(styles_root, state)
        self._index_styles(content_root, state)
        self._index_list_styles(content_root, state)
        self._index_master_pages(content_root, state)

        # Locate office:text (local name "text" on the body element).
        text_el = None
        for el in content_root.iter():
            if local_name(el.tag) == "text":
                text_el = el
                break
        if text_el is None:
            raise self.fail(
                "not-odt",
                "content.xml has no office:text body",
                context=context,
                phase="inspect",
                recoverable=False,
            )

        self._walk_blocks(text_el, state, state.body)
        self._emit_notes(state, state.body)

        if options.include_headers_footers:
            used = state.used_master_pages or (
                {state.master_page_order[0]}
                if state.master_page_order
                else set()
            )
            for mp_name in state.master_page_order:
                if mp_name not in used:
                    continue
                entry = state.master_pages[mp_name]
                for key, layer in (("header", "header"), ("footer", "footer")):
                    hf = entry.get(key)
                    if hf is not None:
                        self._emit_furniture(state, hf, layer)

        page_layouts = {
            name: {
                "page_layout": entry["page_layout"],
                "has_header": entry["header"] is not None,
                "has_footer": entry["footer"] is not None,
            }
            for name, entry in state.master_pages.items()
        }

        title = self._meta_title(reader)
        if title is None:
            for item in state.items:
                if isinstance(item, SectionItem) and item.title:
                    title = item.title
                    break

        metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
        }
        if page_layouts:
            metadata["page_layouts"] = page_layouts
        if state.notes:
            metadata["note_count"] = len(state.notes)
        if warnings.items:
            metadata["warnings"] = warnings.items

        return Document(
            title=title,
            metadata=metadata,
            sources=[source_record],
            assets=state.assets,
            items=state.items,
            body=state.body,
            furniture=state.furniture,
        )
