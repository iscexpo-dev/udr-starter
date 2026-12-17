# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from udr_core.models.base import UDRModel
from udr_core.models.inline import TextRun
from udr_core.models.layout import LayoutReference
from udr_core.models.provenance import ProvenanceRecord


class DocumentItemBase(UDRModel):
    id: UUID = Field(default_factory=uuid4)
    label: str | None = None
    # Built-ins: body, header, footer, page_background, margin, floating.
    # Namespaced values (for example, org.example.watermark) are allowed.
    layer: str = Field(
        default="body",
        min_length=1,
        pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]*$",
    )
    layout: list[LayoutReference] = Field(default_factory=list)
    provenance: list[ProvenanceRecord] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    extensions: dict[str, dict[str, Any]] = Field(default_factory=dict)


class TextItem(DocumentItemBase):
    kind: Literal["text"] = "text"
    text: str
    role: Literal[
        "paragraph",
        "title",
        "heading",
        "caption",
        "footnote",
        "quote",
        "list_item",
        "other",
    ] = "paragraph"
    heading_level: int | None = Field(default=None, ge=1)
    language: str | None = None
    # Optional inline runs preserving formatting; ``text`` stays the
    # flattened plain-text fallback.
    runs: list[TextRun] | None = None


class TableCell(UDRModel):
    text: str = ""
    is_header: bool = False
    row_span: int = Field(default=1, ge=1)
    column_span: int = Field(default=1, ge=1)
    runs: list[TextRun] | None = None


class TableRow(UDRModel):
    cells: list[TableCell] = Field(min_length=1)


class TableItem(DocumentItemBase):
    kind: Literal["table"] = "table"
    rows: list[TableRow] = Field(min_length=1)
    caption: str | None = None
    header_row_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_header_rows(self) -> TableItem:
        if self.header_row_count > len(self.rows):
            raise ValueError("header_row_count cannot exceed the number of rows")
        return self


class PictureItem(DocumentItemBase):
    kind: Literal["picture"] = "picture"
    asset_id: str = Field(min_length=1)
    caption: str | None = None
    alt_text: str | None = None


class GroupItem(DocumentItemBase):
    kind: Literal["group"] = "group"
    role: Literal[
        "generic", "list", "figure", "table_group", "columns", "other"
    ] = "generic"
    children: list[UUID] = Field(default_factory=list)


class SectionItem(DocumentItemBase):
    kind: Literal["section"] = "section"
    title: str | None = None
    level: int = Field(default=1, ge=1)
    children: list[UUID] = Field(default_factory=list)
    # Optional inline runs for ``title``; ``title`` stays plain text.
    title_runs: list[TextRun] | None = None


class ExtensionItem(DocumentItemBase):
    """Namespaced payload for plugin-defined content not built into the core."""

    kind: Literal["extension"] = "extension"
    plugin: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    data: dict[str, Any] = Field(default_factory=dict)


DocumentItem = Annotated[
    TextItem | TableItem | PictureItem | GroupItem | SectionItem | ExtensionItem,
    Field(discriminator="kind"),
]


def children_of(item: DocumentItem) -> list[UUID]:
    if isinstance(item, (GroupItem, SectionItem)):
        return item.children
    return []
