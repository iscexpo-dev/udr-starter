# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Plain-text exporter (M5).

Lossy by design: emits the document's visible text — titles, headings,
paragraphs, list items, table cells, picture alt text — one block per
line group. No markup, no formatting, no assets.
"""

from __future__ import annotations

from typing import Any, BinaryIO, ClassVar

from udr_core.exporters.base import (
    BaseExporter,
    ExporterOptions,
    item_map,
    iter_children,
)
from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)


class PlaintextExporter(BaseExporter[ExporterOptions]):
    """Export a ``Document`` as plain text."""

    name: ClassVar[str] = "plaintext"
    options_model: ClassVar[type[ExporterOptions]] = ExporterOptions

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: ExporterOptions,
    ) -> None:
        by_id = item_map(document)
        lines: list[str] = []
        if document.title:
            lines.append(document.title)
            lines.append("")
        self._emit_roots(document.body, by_id, lines)
        for root_id in document.unplaced:
            item = by_id.get(root_id)
            if item is not None:
                self._emit_item(item, by_id, lines)
        payload = "\n".join(lines).rstrip() + "\n"
        destination.write(payload.encode("utf-8"))

    def _emit_roots(
        self, ids: list[Any], by_id: dict[Any, DocumentItem], lines: list[str]
    ) -> None:
        for item_id in ids:
            item = by_id.get(item_id)
            if item is not None:
                self._emit_item(item, by_id, lines)

    def _emit_item(
        self, item: DocumentItem, by_id: dict[Any, DocumentItem], lines: list[str]
    ) -> None:
        if isinstance(item, SectionItem):
            if item.title:
                lines.append(item.title)
                lines.append("")
            self._emit_children(item, by_id, lines)
        elif isinstance(item, TextItem):
            lines.append(item.text)
            lines.append("")
        elif isinstance(item, TableItem):
            for row in item.rows:
                lines.append(" | ".join(cell.text for cell in row.cells))
            lines.append("")
        elif isinstance(item, PictureItem):
            lines.append(item.alt_text or "[image]")
            lines.append("")
        elif isinstance(item, (GroupItem,)):
            self._emit_children(item, by_id, lines)

    def _emit_children(
        self, item: DocumentItem, by_id: dict[Any, DocumentItem], lines: list[str]
    ) -> None:
        for child in iter_children(item, by_id):
            self._emit_item(child, by_id, lines)
