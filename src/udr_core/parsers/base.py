# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Contracts shared by all UDR parser plugins.

A parser knows how to interpret one or more source formats and produces a
validated ``Document``. Parsers never know how themes render documents;
ingestion, representation, and presentation stay independently extensible.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from udr_core.models.document import Document
from udr_core.models.provenance import ProvenanceRecord, Source, TextRange
from udr_core.registry import UDRRegistry

DEFAULT_MAX_SOURCE_BYTES = 256 * 1024 * 1024  # 256 MiB


class ParseError(Exception):
    """Structured, machine-readable parser failure.

    Internal tracebacks are never part of the public contract; ``details``
    carries parser-supplied diagnostics only.
    """

    def __init__(
        self,
        *,
        code: str,
        message: str,
        parser: str,
        phase: str = "parse",
        source: str | None = None,
        page_number: int | None = None,
        recoverable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.parser = parser
        self.phase = phase
        self.source = source
        self.page_number = page_number
        self.recoverable = recoverable
        self.details = dict(details or {})
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "parser": self.parser,
            "phase": self.phase,
            "source": self.source,
            "page_number": self.page_number,
            "recoverable": self.recoverable,
            "details": self.details,
        }


class ParserOptions(BaseModel):
    """Base options schema; parsers subclass with typed fields."""

    model_config = ConfigDict(extra="forbid")


class ParserMetadata(BaseModel):
    """Static description of a parser plugin."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    version: str = "0.1.0"
    api_version: str = "0.1"
    media_types: list[str] = Field(default_factory=list)
    extensions: list[str] = Field(default_factory=list)
    priority: int = 0
    description: str | None = None


@dataclass(frozen=True)
class ParserContext:
    """Runtime information made available to a parser.

    ``assets_dir`` is where parsers may write extracted binary assets;
    documents must reference them through ``Asset`` records, never embed
    bytes. ``registry`` allows validating plugin payloads when available.
    """

    source_name: str
    media_type: str | None = None
    assets_dir: Path | None = None
    max_source_bytes: int = DEFAULT_MAX_SOURCE_BYTES
    registry: UDRRegistry | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class BaseParser(ABC):
    """Convenience base class for parser plugins.

    Subclasses set ``metadata`` and ``options_model`` class attributes and
    implement ``parse``. Third-party parsers may also satisfy the
    ``ParserPlugin`` protocol without inheriting this class.
    """

    metadata: ClassVar[ParserMetadata]
    options_model: ClassVar[type[BaseModel]] = ParserOptions

    def can_parse(
        self, *, source_name: str, media_type: str | None
    ) -> bool:
        """Return True when this parser claims the source.

        A media-type match or a filename-extension match is sufficient.
        """
        if media_type is not None:
            base_type = media_type.split(";", 1)[0].strip().lower()
            if base_type in {
                item.lower() for item in self.metadata.media_types
            }:
                return True
        suffix = Path(source_name).suffix.lower()
        return suffix in {ext.lower() for ext in self.metadata.extensions}

    @abstractmethod
    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        """Parse ``source`` into a validated ``Document``.

        Must raise ``ParseError`` for expected failures. Must not fabricate
        layout, provenance, or metadata that the source does not contain.
        """

    # -- shared helpers -------------------------------------------------

    def read_source(self, source: BinaryIO, context: ParserContext) -> bytes:
        """Read the whole source with a size cap."""
        data = source.read()
        if len(data) > context.max_source_bytes:
            raise ParseError(
                code="source-too-large",
                message=(
                    f"Source exceeds the {context.max_source_bytes} byte "
                    "parser limit"
                ),
                parser=self.metadata.name,
                phase="read",
                source=context.source_name,
                recoverable=False,
            )
        return data

    def make_source(
        self,
        context: ParserContext,
        data: bytes,
        *,
        media_type: str | None = None,
    ) -> Source:
        """Build the ``Source`` record for a parsed input."""
        return Source(
            id=f"{self.metadata.name}:{context.source_name}",
            filename=Path(context.source_name).name,
            media_type=media_type or context.media_type,
            uri=None,
            sha256=hashlib.sha256(data).hexdigest(),
        )

    def provenance(
        self,
        source_id: str,
        *,
        method: str,
        page: int | None = None,
        span: TextRange | None = None,
        confidence: float | None = None,
        extractor_version: str | None = None,
    ) -> ProvenanceRecord:
        """Build a ``ProvenanceRecord`` for extracted content."""
        return ProvenanceRecord(
            source_id=source_id,
            source_page=page,
            source_span=span,
            extraction_method=method,
            extractor=self.metadata.name,
            extractor_version=extractor_version or self.metadata.version,
            confidence=confidence,
        )

    def fail(
        self,
        code: str,
        message: str,
        *,
        context: ParserContext | None = None,
        phase: str = "parse",
        page_number: int | None = None,
        recoverable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> ParseError:
        return ParseError(
            code=code,
            message=message,
            parser=self.metadata.name,
            phase=phase,
            source=context.source_name if context else None,
            page_number=page_number,
            recoverable=recoverable,
            details=details,
        )


def validate_options(parser: BaseParser, options: Any) -> BaseModel:
    """Validate raw options against a parser's ``options_model``."""
    model = parser.options_model
    if options is None:
        return model()
    if isinstance(options, model):
        return options
    if isinstance(options, BaseModel):
        raise ValueError(
            f"Options for parser {parser.metadata.name!r} must be "
            f"{model.__name__}, got {type(options).__name__}"
        )
    if isinstance(options, dict):
        try:
            return model.model_validate(options)
        except ValidationError as exc:
            raise ValueError(str(exc)) from exc
    raise ValueError(
        f"Options for parser {parser.metadata.name!r} must be a mapping "
        "or a BaseModel instance"
    )
