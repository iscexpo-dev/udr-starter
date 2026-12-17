# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Shared exporter plumbing: options models and document walking."""

from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO, ClassVar, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel

from udr_core.models.document import Document
from udr_core.models.elements import DocumentItem, GroupItem, SectionItem

OptionsT = TypeVar("OptionsT", bound=BaseModel)


class ExporterOptions(BaseModel):
    """Base options schema; exporters subclass with typed fields."""

    model_config = {"extra": "forbid"}

    include_furniture: bool = False
    """Emit header/footer furniture blocks (default: skip them)."""


class BaseExporter(Generic[OptionsT]):
    """Convenience base for exporter plugins.

    Subclasses set ``name`` and ``options_model`` class attributes and
    implement ``export``. Exporters receive a validated ``Document`` and
    a binary destination; they must not mutate the document.
    """

    name: ClassVar[str]
    options_model: ClassVar[type[BaseModel]] = ExporterOptions

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: OptionsT,
    ) -> None:
        """Write ``document`` to the binary ``destination``.

        Must not mutate ``document``. Implementations should raise
        ``ExporterError`` for expected failures.
        """
        raise NotImplementedError


def item_map(document: Document) -> dict[UUID, DocumentItem]:
    return {item.id: item for item in document.items}


def iter_children(
    item: DocumentItem, by_id: dict[UUID, DocumentItem]
) -> Iterator[DocumentItem]:
    """Yield direct child items of a container item, in order."""
    if isinstance(item, (GroupItem, SectionItem)):
        for child_id in item.children:
            child = by_id.get(child_id)
            if child is not None:
                yield child


def all_items(document: Document) -> Iterator[DocumentItem]:
    """Yield every item in ``document.items`` order."""
    yield from document.items
