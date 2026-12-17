# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the PPTX parser."""

from __future__ import annotations

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class PptxOptions(ParserOptions):
    """Configuration for ``PptxParser``.

    ``max_slides``/``max_shapes`` bound output size;
    ``max_member_bytes`` caps any single package part read.
    ``include_notes`` extracts speaker-notes text into slide-section
    metadata; ``include_masters`` records slide-layout names.
    """

    max_slides: int = Field(default=500, ge=1, le=10_000)
    max_shapes: int = Field(default=10_000, ge=1, le=1_000_000)
    max_member_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
    include_notes: bool = True
    include_masters: bool = True
