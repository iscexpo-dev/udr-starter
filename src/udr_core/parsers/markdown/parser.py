# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Markdown parser: CommonMark baseline with optional GFM extensions."""

from __future__ import annotations

from typing import BinaryIO, ClassVar

from markdown_it import MarkdownIt
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.gfm_autolink import gfm_autolink_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pydantic import BaseModel

from udr_core.models.document import Document
from udr_core.parsers.base import (
    BaseParser,
    ParseError,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.markdown.blocks import _State, convert
from udr_core.parsers.markdown.extensions import register_markdown_extensions
from udr_core.parsers.markdown.options import MarkdownOptions


class MarkdownParser(BaseParser):
    """Parse Markdown into a structured ``Document``.

    CommonMark is the baseline; GFM features (tables, strikethrough,
    task lists, autolinks) and footnotes are configurable via
    ``MarkdownOptions``. Headings become ``SectionItem`` hierarchies,
    rich inline content is preserved as ``TextRun`` lists, and constructs
    without a core kind (code blocks, raw HTML, thematic breaks) are
    emitted as ``udr.markdown`` extension items.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="markdown",
        version="0.1.0",
        media_types=[
            "text/markdown",
            "text/x-markdown",
            "application/markdown",
        ],
        extensions=[".md", ".markdown"],
        priority=10,
        description="CommonMark/GFM Markdown",
    )
    options_model: ClassVar[type[BaseModel]] = MarkdownOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, MarkdownOptions)
        data = self.read_source(source, context)
        try:
            text = data.decode(options.encoding, errors=options.errors)
        except (LookupError, UnicodeDecodeError) as exc:
            raise self.fail(
                "decode-error",
                f"Could not decode source as {options.encoding!r}: {exc}",
                context=context,
                phase="decode",
                recoverable=True,
            ) from exc

        front_matter: dict[str, object] = {}
        if options.front_matter:
            from udr_core.parsers.markdown.frontmatter import (
                extract_front_matter,
            )

            extracted = extract_front_matter(text)
            if extracted is not None:
                front_matter, text = extracted

        if context.registry is not None:
            register_markdown_extensions(context.registry)

        engine = self._engine(options)
        try:
            tokens = engine.parse(text)
        except Exception as exc:
            raise self.fail(
                "parse-error",
                f"Markdown parser failed: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

        source_record = self.make_source(context, data)
        state = _State(
            options=options,
            source_id=source_record.id,
            extractor=self.metadata.name,
            extractor_version=self.metadata.version,
            text=text,
            line_starts=_line_starts(text),
        )
        roots, title, assets = convert(tokens, state)

        language = None
        if front_matter:
            lang = front_matter.get("lang") or front_matter.get("language")
            if isinstance(lang, str) and lang:
                language = lang

        metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
        }
        if front_matter:
            metadata["front_matter"] = front_matter
            fm_title = front_matter.get("title")
            if isinstance(fm_title, str) and fm_title:
                title = fm_title

        return Document(
            title=title,
            language=language,
            metadata=metadata,
            sources=[source_record],
            assets=sorted(assets, key=lambda asset: asset.id),
            items=state.items,
            body=roots,
        )

    def _engine(self, options: MarkdownOptions) -> MarkdownIt:
        """Build a MarkdownIt engine for the requested feature set."""
        try:
            engine = MarkdownIt("commonmark")
        except Exception as exc:  # pragma: no cover - defensive
            raise ParseError(
                code="engine-error",
                message=f"Could not initialize Markdown engine: {exc}",
                parser=self.metadata.name,
                phase="setup",
                recoverable=False,
            ) from exc
        try:
            engine.options["maxNesting"] = options.max_nesting
        except (TypeError, KeyError):
            pass
        if options.resolved("tables"):
            engine.enable("table")
        if options.resolved("strikethrough"):
            engine.enable("strikethrough")
        if options.resolved("autolink"):
            gfm_autolink_plugin(engine)
        if options.resolved("tasklists"):
            tasklists_plugin(engine)
        if options.resolved("linkify"):
            engine.enable("linkify")
        if options.footnotes:
            footnote_plugin(engine)
        if options.allow_html == "disabled":
            engine.disable("html_block")
            engine.disable("html_inline")
        return engine


def _line_starts(text: str) -> list[int]:
    """Char offset of the start of each line (0-based line index)."""
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts
