# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""HTML parser: tolerant HTML -> structured UDR ``Document``.

Uses stdlib ``html.parser`` for a forgiving token stream with line/column
positions; never executes or fetches anything. ``script``/``style`` and
other active content are dropped during conversion.
"""

from __future__ import annotations

from typing import BinaryIO, ClassVar

from pydantic import BaseModel

from udr_core.models.document import Document
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.html.blocks import _State, convert
from udr_core.parsers.html.dom import parse_html
from udr_core.parsers.html.extensions import register_html_extensions
from udr_core.parsers.html.options import HtmlOptions


class HtmlParser(BaseParser):
    """Parse HTML into a structured ``Document``.

    Semantic HTML maps to UDR items: headings become ``SectionItem``
    hierarchies at the top level, lists/tables/figures keep their
    structure (including ``rowspan``/``colspan``), top-level
    ``header``/``footer``/``nav`` outside article content become
    furniture, and inline markup becomes ``TextRun`` formatting.
    Relative URLs resolve against ``options.base_url``; nothing is
    fetched. Malformed markup is recovered, not fatal.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="html",
        version="0.1.0",
        media_types=["text/html", "application/xhtml+xml"],
        extensions=[".html", ".htm", ".xhtml"],
        priority=10,
        description="Tolerant HTML5-ish ingestion",
    )
    options_model: ClassVar[type[BaseModel]] = HtmlOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, HtmlOptions)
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

        if context.registry is not None:
            register_html_extensions(context.registry)

        try:
            root = parse_html(text, max_depth=options.max_nesting)
        except Exception as exc:
            raise self.fail(
                "parse-error",
                f"HTML parser failed: {exc}",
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
        )
        convert(root, state)

        return Document(
            title=state.document_title,
            language=state.language,
            metadata={
                "parser": self.metadata.name,
                "parser_version": self.metadata.version,
            },
            sources=[source_record],
            assets=sorted(state.assets.values(), key=lambda a: a.id),
            items=state.items,
            body=state.body,
            furniture=state.furniture,
        )
