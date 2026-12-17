# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the PDF parser."""

from __future__ import annotations

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class PdfOptions(ParserOptions):
    """Configuration for ``PdfParser``.

    ``max_pages`` bounds how many pages are read; the byte-level source
    cap is enforced separately by ``ParserContext.max_source_bytes``.
    ``repeated_margins`` enables the repeated-region heuristic that moves
    text appearing in the top/bottom ``margin_fraction`` band of enough
    pages into ``Document.furniture`` (``header``/``footer`` layers).
    """

    max_pages: int = Field(default=1000, ge=1, le=100_000)
    extract_links: bool = True
    """Attach ``/Link`` URI annotations to ``TextRun.link`` on the
    items whose bounding boxes intersect the annotation rectangle."""
    repeated_margins: bool = True
    margin_fraction: float = Field(default=0.12, gt=0.0, lt=0.5)
    min_repeat_pages: int = Field(default=2, ge=2, le=1000)
    detect_tables: bool = True
    """Detect geometrically aligned multi-column line runs as
    ``TableItem``s. Conservative: ambiguous regions stay text flow."""
