# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the DOCX parser."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class DocxOptions(ParserOptions):
    """Configuration for ``DocxParser``.

    ``revisions`` controls tracked-change handling:

    - ``"accept"`` keeps inserted text and drops deleted text.
    - ``"reject"`` drops inserted text and restores deleted text
      (rendered with strike formatting).
    - ``"preserve"`` keeps both; deleted text is emitted struck through.

    ``include_comments`` emits word/comments.xml entries as
    ``udr.docx:comment`` extension items. ``assets_dir`` (via
    ``ParserContext``) receives extracted images; without it images are
    embedded as ``data:`` URIs. External relationships are never fetched.
    """

    revisions: Literal["accept", "reject", "preserve"] = "accept"
    include_comments: bool = True
    extract_headers_footers: bool = True
    max_paragraphs: int = Field(default=100_000, ge=1, le=1_000_000)
