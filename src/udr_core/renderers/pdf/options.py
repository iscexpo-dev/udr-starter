# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options for the PDF renderer."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PdfRenderOptions(BaseModel):
    """Configuration for ``render_pdf``/``PdfRenderer``."""

    model_config = {"extra": "forbid"}

    page_size: Literal["a4", "letter"] = "letter"
    """Page dimensions in points."""

    margin: float = Field(default=56.0, gt=0)
    """Uniform page margin in points (applies to flow layout)."""

    base_font_size: float = Field(default=11.0, gt=4, le=72)
    """Body text size in points for flow layout."""

    use_source_layout: bool = True
    """When the document carries page-coordinate ``LayoutReference``
    geometry for every content item, place items at their recorded
    positions instead of flowing them."""

    title: str | None = None
    """Document title for PDF metadata (defaults to ``Document.title``)."""

    include_furniture: bool = False
    """Render header/footer furniture items (small gray text at the end)."""

    producer: str = "udr-core"
    """``/Producer`` metadata string written to the PDF trailer."""

    font_regular: str | None = None
    """Path to a ``.ttf`` file embedded for regular text (M14). When
    set, the whole font program is embedded unsubsetted and text is
    shown through an ``/Identity-H`` composite font, so any character
    the font covers — including non-Latin scripts — renders correctly.
    ``None`` keeps the base-14 fonts (WinAnsi only)."""

    font_bold: str | None = None
    """``.ttf`` for bold text; falls back to ``font_regular``."""

    font_italic: str | None = None
    """``.ttf`` for italic text; falls back to ``font_regular``."""

    font_bold_italic: str | None = None
    """``.ttf`` for bold-italic text; falls back to ``font_regular``."""
