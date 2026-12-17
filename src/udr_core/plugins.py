# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from collections.abc import Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any, BinaryIO, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from udr_core.models.document import Document
from udr_core.parsers.base import ParserContext, ParserMetadata

UDR_PLUGIN_ENTRY_POINT_GROUP = "udr.plugins"
UDR_PLUGIN_API_VERSION = "0.1"


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    version: str = Field(min_length=1)
    api_version: str = UDR_PLUGIN_API_VERSION
    capabilities: list[str] = Field(default_factory=list)
    description: str | None = None


@runtime_checkable
class UDRPlugin(Protocol):
    """Plugin entry-point contract; plugin code executes in-process."""

    @property
    def manifest(self) -> PluginManifest: ...

    def register(self, registry: Any) -> None: ...


@runtime_checkable
class ParserPlugin(Protocol):
    """Parser contract (M4.1).

    ``metadata`` describes name/version/MIME types/extensions;
    ``options_model`` is the typed Pydantic schema for ``options``;
    ``can_parse`` performs capability detection; ``parse`` returns a
    validated ``Document`` or raises ``ParseError``.
    """

    @property
    def metadata(self) -> ParserMetadata: ...

    @property
    def options_model(self) -> type[BaseModel]: ...

    def can_parse(
        self, *, source_name: str, media_type: str | None
    ) -> bool: ...

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document: ...


@runtime_checkable
class ExporterPlugin(Protocol):
    name: str

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: Mapping[str, Any] | None = None,
    ) -> None: ...


@runtime_checkable
class ProcessorPlugin(Protocol):
    name: str

    def process(
        self,
        document: Document,
        *,
        options: Mapping[str, Any] | None = None,
    ) -> Document: ...


def discover_plugin_entry_points() -> tuple[EntryPoint, ...]:
    """List installed UDR plugins without importing or executing their code."""

    return tuple(entry_points(group=UDR_PLUGIN_ENTRY_POINT_GROUP))
