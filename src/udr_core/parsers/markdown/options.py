# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the Markdown parser."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class MarkdownOptions(ParserOptions):
    """Configuration for ``MarkdownParser``.

    CommonMark is always the baseline. GitHub Flavored Markdown features
    are enabled by default via ``gfm`` and can be tuned individually;
    ``None`` means "follow ``gfm``". Footnotes are a plugin extension
    (not GFM) and default to enabled.
    """

    encoding: str = Field(default="utf-8", min_length=1)
    errors: str = Field(default="strict", pattern=r"^(strict|replace|ignore)$")

    gfm: bool = True
    tables: bool | None = None
    strikethrough: bool | None = None
    tasklists: bool | None = None
    autolink: bool | None = None
    linkify: bool = False
    footnotes: bool = True
    front_matter: bool = True
    """Parse a leading ``---`` fenced ``key: value`` block into
    ``Document.metadata['front_matter']`` and mask it from the body."""

    # Raw HTML handling. When False the HTML rules are disabled so markup
    # stays literal text. When True, HTML blocks become
    # ``udr.markdown:raw_html`` extension items (themes decide rendering);
    # inline HTML always stays literal text.
    allow_html: Literal["disabled", "extension"] = "disabled"

    max_nesting: int = Field(default=100, ge=1, le=512)

    def resolved(self, name: str) -> bool:
        """Resolve a GFM-tunable flag: explicit value or the ``gfm`` master."""
        value = getattr(self, name)
        return self.gfm if value is None else value
