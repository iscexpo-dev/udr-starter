# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from udr_core.models.assets import Asset
from udr_core.models.base import UDRModel
from udr_core.models.elements import (
    DocumentItem,
    PictureItem,
    children_of,
)
from udr_core.models.layout import Page
from udr_core.models.provenance import (
    Source,
    TransformationRecord,
)

SCHEMA_VERSION = "0.1.0"
"""UDR document schema version emitted by this release."""


class Document(UDRModel):
    """Canonical UDR document envelope.

    ``items`` stores each content/structure item once. ``body``, ``furniture``
    and ``unplaced`` contain roots into that item store. Container items
    (sections and groups) reference children by item UUID.
    """

    schema_version: str = SCHEMA_VERSION
    id: UUID = Field(default_factory=uuid4)
    title: str | None = None
    language: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    sources: list[Source] = Field(default_factory=list)
    assets: list[Asset] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    items: list[DocumentItem] = Field(default_factory=list)
    body: list[UUID] = Field(default_factory=list)
    furniture: list[UUID] = Field(default_factory=list)
    unplaced: list[UUID] = Field(default_factory=list)
    transformations: list[TransformationRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_document_graph(self) -> Document:
        item_ids = [item.id for item in self.items]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("Document item IDs must be unique")
        item_by_id = {item.id: item for item in self.items}

        page_ids = [page.id for page in self.pages]
        if len(page_ids) != len(set(page_ids)):
            raise ValueError("Page IDs must be unique")
        page_numbers = [page.page_number for page in self.pages]
        if len(page_numbers) != len(set(page_numbers)):
            raise ValueError("Page numbers must be unique within a document")
        page_id_set = set(page_ids)

        source_ids = [source.id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Source IDs must be unique")
        source_id_set = set(source_ids)

        asset_ids = [asset.id for asset in self.assets]
        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError("Asset IDs must be unique")
        asset_id_set = set(asset_ids)

        for item in self.items:
            for layout in item.layout:
                if layout.page_id is not None and layout.page_id not in page_id_set:
                    raise ValueError(
                        f"Item {item.id} references unknown page {layout.page_id}"
                    )
            for record in item.provenance:
                if record.source_id not in source_id_set:
                    raise ValueError(
                        f"Item {item.id} references unknown source {record.source_id!r}"
                    )
            if isinstance(item, PictureItem) and item.asset_id not in asset_id_set:
                raise ValueError(
                    f"Picture {item.id} references unknown asset {item.asset_id!r}"
                )

        roots_by_layer = {
            "body": self.body,
            "furniture": self.furniture,
            "unplaced": self.unplaced,
        }
        all_roots = self.body + self.furniture + self.unplaced
        if len(all_roots) != len(set(all_roots)):
            raise ValueError("An item cannot be declared in multiple root lists")

        owner: dict[UUID, str] = {}

        def visit(item_id: UUID, owner_name: str, expected_layer: str | None) -> None:
            if item_id not in item_by_id:
                raise ValueError(f"Tree references unknown item {item_id}")
            if item_id in owner:
                raise ValueError(
                    f"Item {item_id} is referenced more than once "
                    "or the tree contains a cycle"
                )
            owner[item_id] = owner_name
            item = item_by_id[item_id]
            if expected_layer is not None and item.layer != expected_layer:
                raise ValueError(
                    f"Item {item_id} has layer {item.layer!r}; "
                    f"expected {expected_layer!r}"
                )
            for child_id in children_of(item):
                visit(child_id, str(item_id), expected_layer)

        for bucket, root_ids in roots_by_layer.items():
            for root_id in root_ids:
                if root_id not in item_by_id:
                    raise ValueError(f"{bucket} references unknown item {root_id}")
                root = item_by_id[root_id]
                if bucket == "body":
                    if root.layer != "body":
                        raise ValueError("Body roots must use layer='body'")
                    expected_layer = "body"
                elif bucket == "furniture":
                    if root.layer == "body":
                        raise ValueError("Furniture roots cannot use layer='body'")
                    expected_layer = root.layer
                else:
                    expected_layer = None
                visit(root_id, f"root:{bucket}", expected_layer)

        missing = set(item_ids) - set(owner)
        if missing:
            raise ValueError(
                "Every item must be reachable from body, furniture, or unplaced; "
                f"unreferenced item IDs: {sorted(str(value) for value in missing)}"
            )

        for transformation in self.transformations:
            unknown = (
                set(transformation.input_item_ids)
                | set(transformation.output_item_ids)
            ) - set(item_ids)
            if unknown:
                raise ValueError(
                    "Transformation record references unknown item IDs: "
                    f"{sorted(str(value) for value in unknown)}"
                )

        return self
