# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Markdown exporter (M5).

Serializes a ``Document`` to GitHub-flavored Markdown. Sections become
ATX headings at their declared level, lists become ``-``/``1.`` items
(with nesting by indentation), tables become GFM pipe tables when they
fit (header row + no cell spans) and HTML ``<table>`` otherwise, and
pictures become ``![alt](uri)``. Runs map to ``**``/``*``/``~~``/``<u>``/
``<code>``/links. Furniture is skipped unless ``include_furniture`` is
set; unrepresentable constructs degrade to HTML comments or plain text —
see ``Fidelity limits`` in the module docstring of the package docs.
"""

from __future__ import annotations

import html as html_mod
from typing import Any, BinaryIO, ClassVar, Literal

from udr_core.exporters.base import (
    BaseExporter,
    ExporterOptions,
    item_map,
    iter_children,
)
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    ExtensionItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.urls import safe_image_src, safe_link


class MarkdownOptions(ExporterOptions):
    bullet_marker: Literal["-", "*", "+"] = "-"
    """Marker for unordered lists."""


_MD_ESCAPE = str.maketrans(
    {
        "\\": "\\\\",
        "`": "\\`",
        "*": "\\*",
        "_": "\\_",
        "[": "\\[",
        "]": "\\]",
        "<": "\\<",
        ">": "\\>",
    }
)


def _escape(text: str) -> str:
    return text.translate(_MD_ESCAPE)


def _run_markdown(run: TextRun) -> str:
    text = run.text
    if run.image is not None:
        src = safe_image_src(run.image)
        if src is None:
            return _escape(run.image_alt or "")
        alt = _escape(run.image_alt or "")
        return f"![{alt}]({src})"
    if run.code:
        return f"`{text}`"
    out = _escape(text)
    if run.link is not None:
        href = safe_link(run.link)
        if href is not None:
            title = f' "{run.link_title}"' if run.link_title else ""
            out = f"[{out}]({href}{title})"
    if run.bold:
        out = f"**{out}**"
    if run.italic:
        out = f"*{out}*"
    if run.strike:
        out = f"~~{out}~~"
    if run.underline:
        out = f"<u>{out}</u>"
    if run.footnote:
        out = f"{out}[^{run.footnote}]"
    return out


def inline_text(item_text: str, runs: list[TextRun] | None) -> str:
    """Render inline content; falls back to the flattened text."""
    if not runs:
        return _escape(item_text)
    return "".join(_run_markdown(run) for run in runs)


class MarkdownExporter(BaseExporter[MarkdownOptions]):
    """Export a ``Document`` as GitHub-flavored Markdown."""

    name: ClassVar[str] = "markdown"
    options_model: ClassVar[type[MarkdownOptions]] = MarkdownOptions

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: MarkdownOptions,
    ) -> None:
        by_id = item_map(document)
        assets = {asset.id: asset for asset in document.assets}
        blocks: list[str] = []
        self._emit_roots(
            document.body, by_id, assets, options, blocks, indent=0
        )
        for root_id in document.unplaced:
            item = by_id.get(root_id)
            if item is not None:
                self._emit_item(item, by_id, assets, options, blocks, indent=0)
        if options.include_furniture:
            for root_id in document.furniture:
                item = by_id.get(root_id)
                if item is not None:
                    self._emit_furniture(item, by_id, assets, options, blocks)
        payload = "\n\n".join(block for block in blocks if block) + "\n"
        destination.write(payload.encode("utf-8"))

    # -- block emission ----------------------------------------------------

    def _emit_roots(
        self,
        ids: list[Any],
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        *,
        indent: int,
    ) -> None:
        for item_id in ids:
            item = by_id.get(item_id)
            if item is not None:
                self._emit_item(item, by_id, assets, options, blocks, indent)

    def _emit_item(
        self,
        item: DocumentItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        if isinstance(item, SectionItem):
            self._emit_section(item, by_id, assets, options, blocks, indent)
        elif isinstance(item, TextItem):
            self._emit_text(item, by_id, assets, options, blocks, indent)
        elif isinstance(item, TableItem):
            self._emit_table(item, blocks, indent)
        elif isinstance(item, PictureItem):
            self._emit_picture(item, assets, blocks, indent)
        elif isinstance(item, GroupItem):
            self._emit_group(item, by_id, assets, options, blocks, indent)
        elif isinstance(item, ExtensionItem):
            blocks.append(
                self._indent(
                    f"<!-- udr:extension {item.plugin}.{item.name} "
                    f"v{item.version} -->",
                    indent,
                )
            )

    def _emit_section(
        self,
        item: SectionItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        if item.title is not None or item.title_runs is not None:
            level = min(max(item.level, 1), 6)
            title = inline_text(item.title or "", item.title_runs)
            blocks.append(self._indent(f"{'#' * level} {title}", indent))
        self._emit_children(item, by_id, assets, options, blocks, indent)

    def _emit_children(
        self,
        item: DocumentItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        for child in iter_children(item, by_id):
            self._emit_item(child, by_id, assets, options, blocks, indent)

    def _emit_text(
        self,
        item: TextItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        if item.role == "heading" and item.heading_level is not None:
            level = min(max(item.heading_level, 1), 6)
            text = inline_text(item.text, item.runs)
            blocks.append(self._indent(f"{'#' * level} {text}", indent))
            return
        if item.role == "title":
            heading = f"# {inline_text(item.text, item.runs)}"
            blocks.append(self._indent(heading, indent))
            return
        text = inline_text(item.text, item.runs)
        if item.role == "quote":
            quoted = "\n".join(f"> {line}" for line in text.splitlines())
            blocks.append(self._indent(quoted, indent))
            return
        if item.role == "footnote":
            note_id = str(item.metadata.get("note_id") or item.id)
            blocks.append(self._indent(f"[^{note_id}]: {text}", indent))
            return
        if item.role == "list_item":
            blocks.append(self._indent(f"{options.bullet_marker} {text}", indent))
            return
        blocks.append(self._indent(text, indent))

    def _emit_table(
        self, item: TableItem, blocks: list[str], indent: int
    ) -> None:
        rows = item.rows
        has_spans = any(
            cell.row_span > 1 or cell.column_span > 1
            for row in rows
            for cell in row.cells
        )
        if item.header_row_count == 0 or has_spans:
            blocks.append(self._indent(_table_html(item), indent))
            return
        header = rows[0]
        aligns = item.metadata.get("column_align") or [None] * len(
            header.cells
        )
        lines = ["| " + " | ".join(_cell_text(c) for c in header.cells) + " |"]
        sep = []
        for i in range(len(header.cells)):
            align = aligns[i] if i < len(aligns) else None
            sep.append(
                {"left": ":---", "right": "---:", "center": ":---:"}.get(
                    str(align), "---"
                )
                if align
                else "---"
            )
        lines.append("| " + " | ".join(sep) + " |")
        for row in rows[1:]:
            lines.append(
                "| " + " | ".join(_cell_text(c) for c in row.cells) + " |"
            )
        if item.caption:
            lines.append(f"*{_escape(item.caption)}*")
        blocks.append(self._indent("\n".join(lines), indent))

    def _emit_picture(
        self,
        item: PictureItem,
        assets: dict[str, Asset],
        blocks: list[str],
        indent: int,
    ) -> None:
        asset = assets.get(item.asset_id)
        uri = (asset.uri if asset is not None else None) or item.asset_id
        src = safe_image_src(uri)
        alt = _escape(item.alt_text or "")
        lines = [f"![{alt}]({src})"] if src else [alt]
        if item.caption:
            lines.append(f"*{_escape(item.caption)}*")
        blocks.append(self._indent("\n".join(lines), indent))

    def _emit_group(
        self,
        item: GroupItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        if item.role == "list":
            self._emit_list(item, by_id, assets, options, blocks, indent)
            return
        if item.metadata.get("blockquote"):
            inner: list[str] = []
            self._emit_children(item, by_id, assets, options, inner, indent)
            quoted = "\n\n".join(
                "\n".join(f"> {line}" for line in block.splitlines())
                for block in inner
                if block
            )
            if quoted:
                blocks.append(quoted)
            return
        self._emit_children(item, by_id, assets, options, blocks, indent)

    def _emit_list(
        self,
        item: GroupItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
        indent: int,
    ) -> None:
        lines = self._list_lines(item, by_id, assets, options, indent)
        if lines:
            blocks.append("\n".join(lines))

    def _list_lines(
        self,
        item: GroupItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        indent: int,
    ) -> list[str]:
        """Render a list group as marker-prefixed lines.

        Each direct child becomes one marker line; its content lines are
        indented under the marker so nested lists and multi-block items
        stay inside the list item.
        """
        ordered = item.metadata.get("list_style") == "ordered"
        try:
            counter = int(item.metadata.get("start") or 1)
        except (TypeError, ValueError):
            counter = 1
        pad_unit = "  " * indent
        lines: list[str] = []
        for child in iter_children(item, by_id):
            marker = f"{counter}." if ordered else options.bullet_marker
            counter += 1
            content = self._item_content_lines(
                child, by_id, assets, options
            )
            pad = " " * (len(marker) + 1)
            if not content:
                lines.append(f"{pad_unit}{marker}")
                continue
            first, *rest = content
            lines.append(f"{pad_unit}{marker} {first}")
            for line in rest:
                lines.append(f"{pad_unit}{pad}{line}" if line else "")
        return lines

    def _item_content_lines(
        self,
        item: DocumentItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
    ) -> list[str]:
        """Unindented content lines for one list item (no marker)."""
        if isinstance(item, TextItem):
            text = inline_text(item.text, item.runs)
            task = item.metadata.get("task_state")
            if task == "checked":
                text = f"[x] {text}"
            elif task == "unchecked":
                text = f"[ ] {text}"
            return text.splitlines() or [""]
        if isinstance(item, GroupItem) and item.role == "list":
            return self._list_lines(item, by_id, assets, options, 0)
        if isinstance(item, GroupItem):
            lines: list[str] = []
            for child in iter_children(item, by_id):
                lines.extend(
                    self._item_content_lines(child, by_id, assets, options)
                )
            return lines or [""]
        inner: list[str] = []
        self._emit_item(item, by_id, assets, options, inner, 0)
        out: list[str] = []
        for block in inner:
            out.extend(block.splitlines())
        return out or [""]

    def _emit_furniture(
        self,
        item: DocumentItem,
        by_id: dict[Any, DocumentItem],
        assets: dict[str, Asset],
        options: MarkdownOptions,
        blocks: list[str],
    ) -> None:
        layer = getattr(item, "layer", "body")
        inner: list[str] = []
        self._emit_item(item, by_id, assets, options, inner, 0)
        text = "\n\n".join(b for b in inner if b)
        if text:
            blocks.append(f"<!-- udr:furniture {layer} -->\n\n{text}")

    @staticmethod
    def _indent(text: str, indent: int) -> str:
        pad = "  " * indent
        if not pad:
            return text
        return "\n".join(pad + line if line else line for line in text.splitlines())


def _cell_text(cell: TableCell) -> str:
    text = cell.text.replace("|", "\\|").replace("\n", " ")
    if cell.runs:
        text = "".join(_run_markdown(run) for run in cell.runs).replace(
            "|", "\\|"
        )
    return text.strip()


def _table_html(item: TableItem) -> str:
    """Fallback HTML table for spans or missing header rows."""
    parts = ["<table>"]
    if item.caption:
        parts.append(f"<caption>{html_mod.escape(item.caption)}</caption>")
    body_open = False
    for row_index, row in enumerate(item.rows):
        in_header = row_index < item.header_row_count
        if in_header and not body_open:
            parts.append("<thead>")
        elif not in_header and not body_open:
            parts.append("<tbody>")
            body_open = True
        parts.append("<tr>")
        for cell in row.cells:
            tag = "th" if cell.is_header or in_header else "td"
            attrs = ""
            if cell.column_span > 1:
                attrs += f' colspan="{cell.column_span}"'
            if cell.row_span > 1:
                attrs += f' rowspan="{cell.row_span}"'
            # Runs are not rendered inside the HTML fallback; the
            # flattened cell text is authoritative.
            text = html_mod.escape(cell.text)
            parts.append(f"<{tag}{attrs}>{text}</{tag}>")
        parts.append("</tr>")
    if body_open:
        parts.append("</tbody>")
    else:
        parts.append("</thead>")
    parts.append("</table>")
    return "\n".join(parts)
