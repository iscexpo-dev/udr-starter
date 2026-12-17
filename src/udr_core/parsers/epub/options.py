# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the EPUB parser."""

from __future__ import annotations

from pydantic import Field

from udr_core.parsers.base import ParserOptions
from udr_core.parsers.html.options import HtmlOptions


class EpubOptions(ParserOptions):
    """Configuration for ``EpubParser``.

    ``html`` forwards per-chapter HTML parsing options (encoding,
    ``base_url`` is always overridden with the spine member path,
    ``max_nesting``, ``furniture_tags``). ``chapter_sections`` wraps each
    spine item in a ``SectionItem`` so reading order survives as nested
    structure. ``max_spine_items`` and ``max_member_bytes`` bound resource
    use; oversized members are skipped with a warning.
    """

    html: HtmlOptions | None = None
    chapter_sections: bool = True
    include_toc: bool = True
    """Extract the EPUB3 nav document or EPUB2 NCX into
    ``Document.metadata['toc']``."""
    max_spine_items: int = Field(default=500, ge=1, le=10000)
    max_member_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
