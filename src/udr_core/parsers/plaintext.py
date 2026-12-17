# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Built-in plain-text parser: the reference implementation for M4.1."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import BinaryIO, ClassVar

from pydantic import BaseModel, Field

from udr_core.models.document import Document
from udr_core.models.elements import TextItem
from udr_core.models.provenance import TextRange
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
    ParserOptions,
)

_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n+")


class PlainTextOptions(ParserOptions):
    encoding: str = Field(default="utf-8", min_length=1)
    errors: str = Field(default="strict", pattern=r"^(strict|replace|ignore)$")


class PlainTextParser(BaseParser):
    """Parse plain text into one ``TextItem`` per paragraph.

    Paragraphs are separated by blank lines. Character offsets are tracked
    so every item carries a ``source_span`` provenance record. The first
    non-empty line becomes the document title.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="plaintext",
        version="0.1.0",
        media_types=["text/plain"],
        extensions=[".txt", ".text"],
        description="Plain-text paragraphs",
    )
    options_model: ClassVar[type[BaseModel]] = PlainTextOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, PlainTextOptions)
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

        source_record = self.make_source(context, data)
        items: list[TextItem] = []
        body_ids = []
        title: str | None = None

        for block in _iter_blocks(text):
            paragraph = block.text.strip()
            if not paragraph:
                continue
            if title is None:
                title = paragraph.splitlines()[0].strip() or None
            item = TextItem(
                text=paragraph,
                role="paragraph",
                provenance=[
                    self.provenance(
                        source_record.id,
                        method="text",
                        span=TextRange(start=block.start, end=block.end),
                    )
                ],
            )
            items.append(item)
            body_ids.append(item.id)

        return Document(
            title=title,
            language=None,
            metadata={
                "parser": self.metadata.name,
                "parser_version": self.metadata.version,
            },
            sources=[source_record],
            items=items,
            body=body_ids,
        )


class _Block:
    __slots__ = ("text", "start", "end")

    def __init__(self, text: str, start: int, end: int) -> None:
        self.text = text
        self.start = start
        self.end = end


def _iter_blocks(text: str) -> Iterator[_Block]:
    """Yield text blocks separated by blank lines with char offsets."""
    start = 0
    for match in _PARAGRAPH_BREAK.finditer(text):
        yield _Block(text[start : match.start()], start, match.start())
        start = match.end()
    yield _Block(text[start:], start, len(text))
