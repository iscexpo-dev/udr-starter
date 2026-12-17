# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Inline content runs for rich text.

``TextRun`` describes a span of text with optional inline formatting.
It is an additive, optional field on text-bearing models: when absent,
consumers fall back to the flattened plain-text field. Parsers populate
``runs`` only when the source actually carries inline structure; missing
evidence is never fabricated.
"""

from __future__ import annotations

from pydantic import Field

from udr_core.models.base import UDRModel


class TextRun(UDRModel):
    """A span of text with inline formatting and link/image references."""

    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    code: bool = False
    strike: bool = False
    # Link destination and title when the run is inside a link.
    link: str | None = None
    link_title: str | None = None
    # Footnote label when the run references a footnote definition.
    footnote: str | None = None
    # Inline image source and alt text when the run represents an image.
    image: str | None = None
    image_alt: str | None = Field(default=None)
