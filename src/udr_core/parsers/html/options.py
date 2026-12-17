# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the HTML parser."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class HtmlOptions(ParserOptions):
    """Configuration for ``HtmlParser``.

    ``base_url`` resolves relative ``src``/``href`` URLs for assets and
    links; nothing is ever fetched. ``furniture_tags`` controls which
    top-level elements become furniture (``header``/``footer``/``nav``
    by default, only when not nested inside article-like content).
    """

    encoding: str = Field(default="utf-8", min_length=1)
    errors: str = Field(default="replace", pattern=r"^(strict|replace|ignore)$")
    base_url: str | None = None
    furniture_tags: tuple[str, ...] = ("header", "footer", "nav")
    # Maximum element nesting depth. Deeper start tags are dropped (their
    # text content is preserved in the parent flow) so pathological markup
    # cannot exhaust the recursion budget during conversion. The upper
    # bound keeps conversion recursion safely below the interpreter limit.
    max_nesting: int = Field(default=100, ge=1, le=128)
    # Scripts/styles/etc. are always dropped; this option is reserved for
    # future sanitization strictness levels.
    sanitization: Literal["strict"] = "strict"
