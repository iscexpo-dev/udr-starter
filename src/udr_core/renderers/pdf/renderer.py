# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""PDF renderer (M6).

Two layout strategies:

- **Flow** (default): items without source geometry are typeset
  top-to-bottom with word wrapping, headings, lists, tables, and
  pictures, paginated onto the configured page size.
- **Geometry** (``use_source_layout=True``): when every leaf item
  carries page-space ``LayoutReference`` geometry in points and the
  document declares ``Page`` records, items are placed at their
  recorded positions — primarily useful for PDF→PDF reproduction.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from udr_core.models.document import Document
from udr_core.models.elements import (
    GroupItem,
    PictureItem,
    SectionItem,
    TextItem,
)
from udr_core.renderers.pdf.fonts import FontTable
from udr_core.renderers.pdf.layout import (
    _PAGE_SIZES,
    _embed,
    _Flow,
    _PictureResolver,
    _styled_lines,
)
from udr_core.renderers.pdf.options import PdfRenderOptions
from udr_core.renderers.pdf.ttf import EmbeddedFontData
from udr_core.renderers.pdf.writer import PDFWriter, _Page

__all__ = ["PdfRenderOptions", "PdfRenderer", "render_pdf"]

_LEAVES = (TextItem, PictureItem)
_CONTAINERS = (SectionItem, GroupItem)


def _pt_ref(item: Any) -> Any:
    """First page-space pt ``LayoutReference`` on ``item``, or ``None``."""
    for ref in getattr(item, "layout", []):
        if (
            ref.coordinate_space == "page"
            and ref.unit == "pt"
            and ref.page_id is not None
        ):
            return ref
    return None


def _geometry_eligible(document: Document) -> bool:
    """True when every content item has page-space pt geometry."""
    if not document.pages:
        return False
    if not all(page.unit == "pt" for page in document.pages):
        return False
    allowed = _LEAVES + _CONTAINERS
    leaves: list[Any] = []
    for item in document.items:
        if not isinstance(item, allowed):
            return False
        if isinstance(item, _LEAVES):
            leaves.append(item)
    if not leaves:
        return False
    page_ids = {page.id for page in document.pages}
    return all(
        (ref := _pt_ref(item)) is not None and ref.page_id in page_ids
        for item in leaves
    )


class _Geometry:
    """Draw items at their recorded page-space positions."""

    def __init__(
        self,
        writer: PDFWriter,
        document: Document,
        fonts: FontTable,
    ) -> None:
        self.writer = writer
        self.document = document
        self.fonts = fonts
        self.pictures = _PictureResolver(
            {a.id: a for a in document.assets}
        )
        self.by_page: dict[Any, list[Any]] = {}
        for item in document.items:
            if isinstance(item, _LEAVES):
                ref = _pt_ref(item)
                if ref is not None:
                    self.by_page.setdefault(ref.page_id, []).append(item)

    def render(self) -> None:
        for page_model in self.document.pages:
            page = self.writer.add_page(page_model.width, page_model.height)
            items = self.by_page.get(page_model.id, [])
            items.sort(key=lambda i: (
                _pt_ref(i).bbox.y, _pt_ref(i).bbox.x))
            for item in items:
                ref = _pt_ref(item)
                assert ref is not None
                if isinstance(item, TextItem):
                    self._text(page, item, ref)
                else:
                    self._picture(page, item, ref)

    def _text(self, page: _Page, item: TextItem, ref: Any) -> None:
        bbox = ref.bbox
        size = float(item.metadata.get("font_size") or bbox.height * 0.72)
        size = min(max(size, 4.0), 200.0)
        lines = _styled_lines(item.text, item.runs)
        line_h = size * 1.25
        for i, words in enumerate(lines):
            top = bbox.y + i * line_h
            x = bbox.x
            cur_uri: str | None = None
            cur_x0 = 0.0
            cur_x1 = 0.0
            for wi, word in enumerate(words):
                style = word.style
                bold = style[0] or item.heading_level is not None
                font = self.fonts.get(
                    bold=bold, italic=style[1], code=style[2]
                )
                w = font.text_width(word.text, size)
                sw = font.text_width(" ", size)
                end_x = x + w + (0.0 if wi == len(words) - 1 else sw)
                if word.link != cur_uri:
                    if cur_uri is not None:
                        page.link(cur_x0, top, cur_x1,
                                  top + size * 1.2, cur_uri)
                    cur_uri = word.link
                    cur_x0 = x if cur_uri is not None else 0.0
                if cur_uri is not None:
                    cur_x1 = end_x
                shown = word.text if wi == len(words) - 1 \
                    else word.text + " "
                page.text(x, top + size * 0.8, shown, font, size)
                if style[3] or style[4]:
                    rule_y = top + (size * 0.95 if style[3]
                                    else size * 0.45)
                    page.line(x, rule_y, x + w, rule_y, (0, 0, 0), 0.5)
                x = end_x
            if cur_uri is not None:
                page.link(cur_x0, top, cur_x1, top + size * 1.2, cur_uri)

    def _picture(self, page: _Page, item: PictureItem, ref: Any) -> None:
        asset = self.pictures.assets.get(item.asset_id)
        pic = self.pictures.for_asset(asset) if asset is not None else None
        if pic is None:
            return
        bbox = ref.bbox
        image = _embed(self.writer, page, pic)
        if image is not None:
            page.image(image, bbox.x, bbox.y, bbox.width, bbox.height)


class PdfRenderer:
    """Render a ``Document`` to PDF bytes."""

    def render(
        self,
        document: Document,
        *,
        options: PdfRenderOptions | dict[str, Any] | None = None,
    ) -> bytes:
        opts = _coerce_options(options)
        fonts = FontTable(embedded=_load_embedded_fonts(opts))
        writer = PDFWriter()
        writer.title = opts.title or document.title
        if opts.use_source_layout and _geometry_eligible(document):
            _Geometry(writer, document, fonts).render()
        else:
            flow = _Flow(writer, opts, fonts)
            flow.render(document)
        if not writer._pages:
            writer.add_page(*_PAGE_SIZES[opts.page_size])
        return writer.build(fonts, producer=opts.producer)


def _load_embedded_fonts(
    options: PdfRenderOptions,
) -> dict[str, EmbeddedFontData]:
    """Parse configured ``.ttf`` paths into per-style font data."""
    paths = {
        "regular": options.font_regular,
        "bold": options.font_bold,
        "italic": options.font_italic,
        "bold_italic": options.font_bold_italic,
    }
    loaded: dict[str, EmbeddedFontData] = {}
    by_path: dict[str, EmbeddedFontData] = {}
    for style, path in paths.items():
        if path is None:
            continue
        key = str(Path(path).resolve())
        data = by_path.get(key)
        if data is None:
            data = EmbeddedFontData.from_file(path)
            by_path[key] = data
        loaded[style] = data
    return loaded


def _coerce_options(
    options: PdfRenderOptions | dict[str, Any] | None,
) -> PdfRenderOptions:
    if options is None:
        return PdfRenderOptions()
    if isinstance(options, PdfRenderOptions):
        return options
    return PdfRenderOptions.model_validate(options)


def render_pdf(
    document: Document,
    *,
    options: PdfRenderOptions | dict[str, Any] | None = None,
) -> bytes:
    """Render ``document`` to PDF bytes."""
    return PdfRenderer().render(document, options=options)
