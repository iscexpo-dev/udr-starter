# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Deterministic parser registry and parse orchestration."""

from __future__ import annotations

import io
import mimetypes
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, BinaryIO

from pydantic import BaseModel

from udr_core.models.document import Document
from udr_core.parsers.base import (
    BaseParser,
    ParseError,
    ParserContext,
    ParserMetadata,
    validate_options,
)
from udr_core.sandbox import SandboxError, SandboxPolicy, coerce_policy


def _parse_bytes(
    parser: BaseParser,
    data: bytes,
    options: BaseModel,
    context: ParserContext,
) -> Document:
    """Sandbox child entry: parse an in-memory source."""
    return parser.parse(io.BytesIO(data), options=options, context=context)


class ParserRegistry:
    """Registry of parser plugins with deterministic selection.

    Selection order: an explicit ``parser_name`` wins; otherwise candidates
    are those whose ``can_parse`` accepts the source, ordered by descending
    ``metadata.priority`` then ascending ``metadata.name``. The same inputs
    always yield the same parser.
    """

    def __init__(self, parsers: Sequence[BaseParser] = ()) -> None:
        self._parsers: dict[str, BaseParser] = {}
        for parser in parsers:
            self.register(parser)

    @classmethod
    def builtin(cls) -> ParserRegistry:
        """Registry with UDR's built-in parsers."""
        from udr_core.parsers.docx import DocxParser
        from udr_core.parsers.epub import EpubParser
        from udr_core.parsers.html import HtmlParser
        from udr_core.parsers.image import ImageParser
        from udr_core.parsers.markdown import MarkdownParser
        from udr_core.parsers.odt import OdtParser
        from udr_core.parsers.pdf import PdfParser
        from udr_core.parsers.plaintext import PlainTextParser
        from udr_core.parsers.pptx import PptxParser
        from udr_core.parsers.xlsx import XlsxParser

        return cls(
            [
                PlainTextParser(),
                MarkdownParser(),
                HtmlParser(),
                OdtParser(),
                PdfParser(),
                DocxParser(),
                EpubParser(),
                ImageParser(),
                PptxParser(),
                XlsxParser(),
            ]
        )

    def register(self, parser: BaseParser, *, replace: bool = False) -> None:
        name = parser.metadata.name
        if name in self._parsers and not replace:
            raise ValueError(f"Parser already registered: {name}")
        self._parsers[name] = parser

    def load_entry_points(self) -> tuple[str, ...]:
        """Explicitly import and register ``udr.plugins`` entry points.

        Discovery alone never executes plugin code; this method is the
        opt-in loading step. Entry points that do not expose a parser
        (no ``metadata``/``parse`` contract) are skipped.
        """
        from udr_core.plugins import discover_plugin_entry_points

        loaded: list[str] = []
        for entry_point in discover_plugin_entry_points():
            plugin = entry_point.load()
            if hasattr(plugin, "metadata") and hasattr(plugin, "parse"):
                self.register(plugin)
                loaded.append(entry_point.name)
        return tuple(loaded)

    def unregister(self, name: str) -> None:
        del self._parsers[name]

    def parsers(self) -> tuple[BaseParser, ...]:
        return tuple(self._parsers[name] for name in sorted(self._parsers))

    def get(self, name: str) -> BaseParser:
        try:
            return self._parsers[name]
        except KeyError as exc:
            raise ParseError(
                code="unknown-parser",
                message=f"No parser registered with name {name!r}",
                parser=name,
                phase="select",
            ) from exc

    def candidates(
        self, *, source_name: str, media_type: str | None = None
    ) -> list[BaseParser]:
        matches = [
            parser
            for parser in self._parsers.values()
            if parser.can_parse(source_name=source_name, media_type=media_type)
        ]
        matches.sort(
            key=lambda parser: (-parser.metadata.priority, parser.metadata.name)
        )
        return matches

    def select(
        self,
        *,
        source_name: str,
        media_type: str | None = None,
        parser_name: str | None = None,
    ) -> BaseParser:
        if parser_name is not None:
            return self.get(parser_name)
        matches = self.candidates(source_name=source_name, media_type=media_type)
        if not matches:
            raise ParseError(
                code="no-parser",
                message=(
                    f"No parser can handle {source_name!r}"
                    + (f" (media type {media_type!r})" if media_type else "")
                ),
                parser="udr-core",
                phase="select",
                source=source_name,
            )
        return matches[0]

    def parse(
        self,
        source: BinaryIO,
        *,
        source_name: str,
        media_type: str | None = None,
        parser_name: str | None = None,
        options: Mapping[str, Any] | BaseModel | None = None,
        context: ParserContext | None = None,
        sandbox: SandboxPolicy | Mapping[str, Any] | None = None,
    ) -> Document:
        """Select a parser and produce a validated ``Document``.

        ``options`` may be a mapping validated against the parser's
        ``options_model`` or an already-constructed options model.
        ``sandbox`` accepts a ``SandboxPolicy`` or mapping; when
        enabled the parser runs in a child process (the source is read
        into memory first).
        """
        if media_type is None:
            media_type = guess_media_type(source_name)
        parser = self.select(
            source_name=source_name,
            media_type=media_type,
            parser_name=parser_name,
        )
        if context is None:
            ctx = ParserContext(
                source_name=source_name, media_type=media_type
            )
        elif context.media_type is None and media_type is not None:
            ctx = replace(context, media_type=media_type)
        else:
            ctx = context
        try:
            validated = validate_options(parser, options)
        except (ValueError, TypeError) as exc:
            raise ParseError(
                code="invalid-options",
                message=f"Invalid options for parser {parser.metadata.name!r}: {exc}",
                parser=parser.metadata.name,
                phase="options",
                source=source_name,
                recoverable=True,
            ) from exc
        policy = coerce_policy(sandbox)
        try:
            if policy.enabled:
                from udr_core.sandbox import run_sandboxed

                data = source.read()
                document = run_sandboxed(
                    _parse_bytes,
                    (parser, data, validated, ctx),
                    policy=policy,
                )
            else:
                document = parser.parse(source, options=validated, context=ctx)
        except ParseError:
            raise
        except SandboxError as exc:
            raise ParseError(
                code=exc.code,
                message=exc.message,
                parser=parser.metadata.name,
                phase="parse",
                source=source_name,
                recoverable=False,
            ) from exc
        except Exception as exc:
            raise ParseError(
                code="parser-error",
                message=f"{type(exc).__name__}: {exc}",
                parser=parser.metadata.name,
                phase="parse",
                source=source_name,
                recoverable=False,
            ) from exc
        if not isinstance(document, Document):
            raise ParseError(
                code="invalid-result",
                message=(
                    f"Parser {parser.metadata.name!r} returned "
                    f"{type(document).__name__}, expected Document"
                ),
                parser=parser.metadata.name,
                phase="validate",
                source=source_name,
            )
        return document


def guess_media_type(source_name: str) -> str | None:
    """Best-effort media type from a filename; ``None`` when unknown."""
    guessed, _encoding = mimetypes.guess_type(source_name)
    return guessed


def parser_metadata_summary(parser: BaseParser) -> ParserMetadata:
    return parser.metadata
