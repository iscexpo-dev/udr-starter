# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the ODT parser."""

from __future__ import annotations

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class OdtOptions(ParserOptions):
    """Configuration for ``OdtParser``.

    ``max_member_bytes`` caps any single package part read.
    ``include_notes`` extracts ``text:note`` annotation bodies into
    item metadata; ``include_headers_footers`` converts master-page
    headers/footers into furniture items; ``include_hidden`` keeps
    content marked ``text:display="none"``.
    """

    max_member_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
    include_notes: bool = True
    include_headers_footers: bool = True
    include_hidden: bool = False
