# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Flow layout for the PDF renderer (M6).

Converts a ``Document`` into positioned drawing ops on ``_Page``
objects. Text is wrapped with base-14 font metrics; headings, lists,
tables, pictures, quotes, and captions get distinct treatment. Items
without source geometry are flowed top-to-bottom with pagination.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from udr_core.assets import resolve_asset_bytes
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.renderers.pdf.fonts import FontTable, PdfFont
from udr_core.renderers.pdf.options import PdfRenderOptions
from udr_core.renderers.pdf.writer import PDFWriter, _Page

# (bold, italic, code, underline, strike)
_Style = tuple[bool, bool, bool, bool, bool]
_PLAIN: _Style = (False, False, False, False, False)

_PAGE_SIZES = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
}

_HEADING_SIZES = {1: 20.0, 2: 16.0, 3: 13.0, 4: 11.5, 5: 11.0, 6: 11.0}
_BLACK = (0.0, 0.0, 0.0)
_DARK = (0.15, 0.15, 0.15)
_GRAY = (0.4, 0.4, 0.4)
_LIGHT_GRAY = (0.93, 0.93, 0.93)
_RULE = (0.75, 0.75, 0.75)


@dataclass
class _Word:
    text: str
    style: _Style
    link: str | None = None


@dataclass
class _Picture:
    """Decoded image ready for embedding on any page."""

    kind: str  # "jpeg" | "png"
    data: bytes
    width: int
    height: int
    pixels: bytes | None = None
    alpha: bytes | None = None


def _run_style(run: TextRun) -> _Style:
    return (
        run.bold,
        run.italic,
        run.code,
        run.underline,
        run.strike,
    )


def _styled_words(text: str, runs: list[TextRun] | None) -> list[_Word]:
    """Split content into words carrying their inline style."""
    if not runs:
        return [_Word(part, _PLAIN) for part in text.split()]
    words: list[_Word] = []
    for run in runs:
        style = _run_style(run)
        for part in run.text.split():
            words.append(_Word(part, style, run.link))
    return words


def _styled_lines(
    text: str, runs: list[TextRun] | None
) -> list[list[_Word]]:
    """Styled words grouped into lines on ``\\n`` boundaries."""
    if not runs:
        return [
            [_Word(part, _PLAIN) for part in line.split()]
            for line in text.split("\n")
        ]
    lines: list[list[_Word]] = [[]]
    for run in runs:
        style = _run_style(run)
        for i, part in enumerate(run.text.split("\n")):
            if i:
                lines.append([])
            for word in part.split():
                lines[-1].append(_Word(word, style, run.link))
    return lines or [[]]


class _PictureResolver:
    """Resolve and decode ``PictureItem`` assets, cached per asset."""

    def __init__(self, assets: dict[str, Asset]) -> None:
        self.assets = assets
        self._cache: dict[str, _Picture | None] = {}

    def for_asset(self, asset: Asset) -> _Picture | None:
        if asset.id in self._cache:
            return self._cache[asset.id]
        blob = resolve_asset_bytes(asset)
        pic = self._decode(blob) if blob else None
        self._cache[asset.id] = pic
        return pic

    @staticmethod
    def _decode(blob: bytes) -> _Picture | None:
        from udr_core.renderers.pdf.images import (
            decode_png,
            is_jpeg,
            jpeg_dimensions,
        )

        if is_jpeg(blob):
            dims = jpeg_dimensions(blob)
            if dims is None:
                return None
            return _Picture("jpeg", blob, dims[0], dims[1])
        decoded = decode_png(blob)
        if decoded is None:
            return None
        return _Picture(
            "png", blob, decoded.width, decoded.height,
            pixels=decoded.pixels, alpha=decoded.alpha,
        )


def _embed(writer: PDFWriter, page: _Page, pic: _Picture) -> Any:
    """Register ``pic`` on ``page``; returns the ``_Image`` or ``None``."""
    if pic.kind == "jpeg":
        return writer.add_image(
            page, width=pic.width, height=pic.height, jpeg=pic.data
        )
    image = writer.add_image(
        page, width=pic.width, height=pic.height,
        pixels=pic.pixels, color_space="/DeviceRGB",
    )
    if image is not None and pic.alpha is not None:
        writer.add_image_smask(image, pic.alpha, pic.width, pic.height)
    return image


class _Flow:
    """Stateful flow-layout cursor over a ``PDFWriter``."""

    def __init__(
        self,
        writer: PDFWriter,
        options: PdfRenderOptions,
        fonts: FontTable,
    ) -> None:
        self.writer = writer
        self.options = options
        self.fonts = fonts
        self.page_w, self.page_h = _PAGE_SIZES[options.page_size]
        self.margin = options.margin
        self.content_w = self.page_w - 2 * self.margin
        self.pictures = _PictureResolver({})
        self.page = writer.add_page(self.page_w, self.page_h)
        self.y = self.margin

    # -- pagination --------------------------------------------------------

    def ensure(self, height: float) -> None:
        if self.y + height > self.page_h - self.margin:
            self.page = self.writer.add_page(self.page_w, self.page_h)
            self.y = self.margin

    def space(self, points: float) -> None:
        self.y += points

    # -- text ---------------------------------------------------------------

    def _font_for(self, style: _Style) -> PdfFont:
        bold, italic, code, _u, _s = style
        return self.fonts.get(bold=bold, italic=italic, code=code)

    def _wrap(
        self, words: list[_Word], size: float, width: float
    ) -> list[list[_Word]]:
        """Greedy word wrap; returns lines of styled words."""
        lines: list[list[_Word]] = []
        current: list[_Word] = []
        cur_w = 0.0
        for word in words:
            font = self._font_for(word.style)
            ww = font.text_width(word.text, size)
            sw = font.text_width(" ", size)
            add = ww if not current else ww + sw
            if current and cur_w + add > width:
                lines.append(current)
                current = [word]
                cur_w = ww
            else:
                current.append(word)
                cur_w += add
        if current:
            lines.append(current)
        # Hard-split words wider than the column.
        result: list[list[_Word]] = []
        for line in lines:
            fixed: list[_Word] = []
            for word in line:
                font = self._font_for(word.style)
                if font.text_width(word.text, size) <= width:
                    fixed.append(word)
                    continue
                chunk = ""
                for char in word.text:
                    if chunk and font.text_width(chunk + char, size) > width:
                        fixed.append(_Word(chunk, word.style, word.link))
                        chunk = char
                    else:
                        chunk += char
                if chunk:
                    fixed.append(_Word(chunk, word.style, word.link))
            result.append(fixed)
        return result or [[]]

    def _emit_words(
        self,
        x: float,
        top: float,
        words: list[_Word],
        size: float,
        color: tuple[float, float, float] = _BLACK,
        plain_font: PdfFont | None = None,
    ) -> None:
        """Draw one line of styled words; ``top`` is the line's top edge.

        Contiguous words sharing a ``link`` URI produce a single link
        annotation rect covering their extent.
        """
        cx = x
        cur_uri: str | None = None
        cur_x0 = 0.0
        cur_x1 = 0.0

        def flush_link() -> None:
            nonlocal cur_uri
            if cur_uri is not None:
                self.page.link(cur_x0, top, cur_x1, top + size * 1.2, cur_uri)
            cur_uri = None

        last = len(words) - 1
        for i, word in enumerate(words):
            font = self._font_for(word.style)
            if word.style == _PLAIN and plain_font is not None:
                font = plain_font
            w = font.text_width(word.text, size)
            sw = font.text_width(" ", size)
            end_x = cx + w + (0.0 if i == last else sw)
            if word.link != cur_uri:
                flush_link()
                if word.link is not None:
                    cur_uri = word.link
                    cur_x0 = cx
            if cur_uri is not None:
                cur_x1 = end_x
            # Trailing space keeps text extraction word-separated.
            shown = word.text if i == last else word.text + " "
            self.page.text(cx, top + size * 0.8, shown, font, size, color)
            if word.style[3] or word.style[4]:
                rule_y = top + (size * 0.95 if word.style[3] else size * 0.45)
                self.page.line(cx, rule_y, cx + w, rule_y, _BLACK, 0.5)
            cx = end_x
        flush_link()

    def _draw_line(
        self,
        words: list[_Word],
        x: float,
        top: float,
        size: float,
        color: tuple[float, float, float] = _BLACK,
    ) -> None:
        """Draw one line of styled words with top at ``top``."""
        self._emit_words(x, top, words, size, color)

    def text_block(
        self,
        words: list[_Word],
        size: float,
        *,
        indent: float = 0.0,
        width: float | None = None,
        leading: float | None = None,
        color: tuple[float, float, float] = _BLACK,
        space_after: float = 6.0,
    ) -> None:
        avail = (width if width is not None else self.content_w) - indent
        lead = leading or size * 1.35
        for line in self._wrap(words, size, max(avail, 20.0)):
            if not line:
                continue
            self.ensure(lead)
            self._draw_line(line, self.margin + indent, self.y, size, color)
            self.y += lead
        self.space(space_after)

    # -- blocks --------------------------------------------------------------

    def heading(
        self, text: str, level: int, runs: list[TextRun] | None
    ) -> None:
        size = _HEADING_SIZES.get(min(max(level, 1), 6), 11.0)
        words = _styled_words(text, runs)
        for word in words:
            word.style = (True,) + word.style[1:3] + word.style[3:]
        self.space(size * 0.9)
        self.text_block(words, size, leading=size * 1.25,
                        space_after=size * 0.5)

    def paragraph(
        self,
        item: TextItem,
        *,
        indent: float = 0.0,
        size: float | None = None,
    ) -> None:
        base = size or self.options.base_font_size
        if item.role == "quote":
            self._quote(item, indent, base)
        elif item.role == "footnote":
            self.text_block(_styled_words(item.text, item.runs),
                            base - 1.5, indent=indent + 14.0,
                            space_after=3.0)
        elif item.role == "caption":
            self.text_block(_styled_words(item.text, item.runs), base - 2.0,
                            indent=indent, color=_GRAY, space_after=8.0)
        elif item.role == "list_item":
            self._list_item_text(item, "-", indent, base)
        else:
            self.text_block(_styled_words(item.text, item.runs), base,
                            indent=indent)

    def _quote(self, item: TextItem, indent: float, size: float) -> None:
        words = _styled_words(item.text, item.runs)
        avail = self.content_w - indent - 16.0
        lines = self._wrap(words, size, max(avail, 20.0))
        lead = size * 1.35
        bar_x = self.margin + indent + 4.0
        for i, line in enumerate(lines):
            if not line:
                continue
            self.ensure(lead)
            if i == 0:
                self.page.line(bar_x, self.y, bar_x,
                               self.y + lead * len(lines), _RULE, 2.0)
            self._draw_line(line, self.margin + indent + 16.0,
                            self.y, size, _DARK)
            self.y += lead
        self.space(6.0)

    def _list_item_text(
        self, item: TextItem, marker: str, indent: float, size: float
    ) -> None:
        task = item.metadata.get("task_state")
        if task == "checked":
            marker += " [x]"
        elif task == "unchecked":
            marker += " [ ]"
        marker += " "
        marker_w = self.fonts.get().text_width(marker, size) + 6.0
        lines = self._wrap(
            _styled_words(item.text, item.runs), size,
            max(self.content_w - indent - marker_w, 20.0),
        )
        lead = size * 1.35
        for i, line in enumerate(lines):
            if not line:
                continue
            self.ensure(lead)
            if i == 0:
                self.page.text(self.margin + indent, self.y + size * 0.8,
                               marker, self.fonts.get(), size, _BLACK)
            self._draw_line(line, self.margin + indent + marker_w,
                            self.y, size)
            self.y += lead
        self.space(2.0)

    # -- containers ------------------------------------------------------------

    def emit_item(
        self, item: DocumentItem, by_id: dict[Any, Any], depth: int = 0
    ) -> None:
        if isinstance(item, SectionItem):
            if item.title is not None:
                self.heading(item.title, item.level, item.title_runs)
            else:
                self.space(4.0)
            self.emit_children(item, by_id, depth)
        elif isinstance(item, TextItem):
            self.paragraph(item, indent=depth * 18.0)
        elif isinstance(item, TableItem):
            self.table(item, depth)
        elif isinstance(item, PictureItem):
            self.picture(item, depth)
        elif isinstance(item, GroupItem):
            self.group(item, by_id, depth)
        # ExtensionItem: no generic PDF representation.

    def emit_children(
        self, item: DocumentItem, by_id: dict[Any, Any], depth: int
    ) -> None:
        for child_id in getattr(item, "children", []):
            child = by_id.get(child_id)
            if child is not None:
                self.emit_item(child, by_id, depth)

    def group(
        self, item: GroupItem, by_id: dict[Any, Any], depth: int
    ) -> None:
        if item.role == "list":
            self._list(item, by_id, depth)
        else:
            self.emit_children(item, by_id, depth)

    def _list(
        self, item: GroupItem, by_id: dict[Any, Any], depth: int
    ) -> None:
        ordered = item.metadata.get("list_style") == "ordered"
        try:
            counter = int(item.metadata.get("start") or 1)
        except (TypeError, ValueError):
            counter = 1
        indent = depth * 18.0
        for child_id in item.children:
            child = by_id.get(child_id)
            if child is None:
                continue
            marker = f"{counter}." if ordered else "-"
            counter += 1
            self._list_entry(child, by_id, marker, indent, depth)
        self.space(4.0)

    def _list_entry(
        self,
        child: DocumentItem,
        by_id: dict[Any, Any],
        marker: str,
        indent: float,
        depth: int,
    ) -> None:
        if isinstance(child, TextItem):
            self._list_item_text(child, marker, indent,
                                 self.options.base_font_size)
        elif isinstance(child, GroupItem) and child.role == "list":
            self._list(child, by_id, depth + 1)
        elif isinstance(child, GroupItem):
            # Multi-block list item: children continue under the marker.
            self.emit_children(child, by_id, depth + 1)
        else:
            self.emit_item(child, by_id, depth + 1)

    # -- tables -----------------------------------------------------------------

    def table(self, item: TableItem, depth: int) -> None:
        rows = item.rows
        if not rows:
            return
        indent = depth * 18.0
        avail = self.content_w - indent
        col_count = max(len(row.cells) for row in rows)
        size = self.options.base_font_size - 2.0
        lead = size * 1.3
        pad = 5.0

        # Expand cells into a grid honoring spans.
        grid: list[list[Any]] = []
        occupied: set[tuple[int, int]] = set()
        for r, row in enumerate(rows):
            cells: list[Any] = [None] * col_count
            col = 0
            for cell in row.cells:
                while col < col_count and (r, col) in occupied:
                    col += 1
                if col >= col_count:
                    break
                span = max(cell.column_span, 1)
                cells[col] = cell
                for dc in range(span):
                    for dr in range(max(cell.row_span, 1)):
                        if r + dr < len(rows) and col + dc < col_count:
                            occupied.add((r + dr, col + dc))
                col += span
            grid.append(cells)

        # Natural column widths, then shrink to fit.
        natural = [24.0] * col_count
        for cells in grid:
            for c, cell in enumerate(cells):
                if cell is None:
                    continue
                span = max(cell.column_span, 1)
                text_w = self.fonts.get(bold=cell.is_header).text_width(
                    cell.text, size
                )
                per_col = (text_w + 2 * pad + 8.0) / span
                for dc in range(span):
                    if c + dc < col_count:
                        natural[c + dc] = max(natural[c + dc],
                                              min(per_col, avail * 0.6))
        total = sum(natural)
        if total > avail:
            scale = avail / total
            natural = [max(24.0, w * scale) for w in natural]
            while sum(natural) > avail + 0.01:
                widest = max(range(col_count), key=lambda i: natural[i])
                natural[widest] -= 1.0

        col_x = [self.margin + indent]
        for w in natural:
            col_x.append(col_x[-1] + w)

        def cell_span_width(c: int, span: int) -> float:
            end = min(c + span, col_count)
            return col_x[end] - col_x[c]

        # Row heights from wrapped cell content.
        row_heights: list[float] = []
        for cells in grid:
            max_lines = 1
            for c, cell in enumerate(cells):
                if cell is None:
                    continue
                span = max(cell.column_span, 1)
                cw = cell_span_width(c, span) - 2 * pad
                lines = self._wrap(_styled_words(cell.text, cell.runs),
                                   size, max(cw, 20.0))
                max_lines = max(max_lines, len(lines))
            row_heights.append(max_lines * lead + 2 * pad)

        total_h = sum(row_heights)
        if total_h <= self.page_h - 2 * self.margin - 2.0:
            self._table_fit(
                item, grid, col_x, row_heights, col_count,
                size=size, lead=lead, pad=pad,
            )
        else:
            self._table_flow(
                item, grid, col_x, row_heights, col_count,
                occupied, size=size, lead=lead, pad=pad,
            )
        self.space(6.0)

    def _table_fit(
        self,
        item: TableItem,
        grid: list[list[Any]],
        col_x: list[float],
        row_heights: list[float],
        col_count: int,
        *,
        size: float,
        lead: float,
        pad: float,
    ) -> None:
        """Draw a table that fits on one page with accurate spans.

        Each originating cell is drawn once over the union of the rows
        and columns it spans; grid lines skip segments interior to a
        spanning cell.
        """
        self.ensure(sum(row_heights) + 2)
        n_rows = len(grid)
        row_y = [0.0]
        for h in row_heights:
            row_y.append(row_y[-1] + h)
        base_y = self.y

        # Origin cells: (row, col) -> (cell, row_span, col_span).
        origins: dict[tuple[int, int], tuple[Any, int, int]] = {}
        for r, cells in enumerate(grid):
            for c, cell in enumerate(cells):
                if cell is not None:
                    origins[(r, c)] = (
                        cell,
                        max(cell.row_span, 1),
                        max(cell.column_span, 1),
                    )

        # Interior grid segments covered by spanning cells.
        h_interior: set[tuple[int, int]] = set()  # (row boundary, col)
        v_interior: set[tuple[int, int]] = set()  # (col boundary, row)
        for (r, c), (_cell, rs, cs) in origins.items():
            for dr in range(1, rs):
                rr = r + dr
                if rr < n_rows:
                    for dc in range(cs):
                        if c + dc < col_count:
                            h_interior.add((rr, c + dc))
            for dc in range(1, cs):
                cc = c + dc
                if cc < col_count:
                    for dr in range(rs):
                        if r + dr < n_rows:
                            v_interior.add((cc, r + dr))

        # Cell fills and text.
        for (r, c), (cell, rs, cs) in origins.items():
            x0 = col_x[c]
            x1 = col_x[min(c + cs, col_count)]
            y0 = base_y + row_y[r]
            y1 = base_y + row_y[min(r + rs, n_rows)]
            rh = y1 - y0
            is_head = r < item.header_row_count or cell.is_header
            if is_head:
                self.page.fill_rect(x0, y0, x1 - x0, rh, _LIGHT_GRAY)
            if cell.text:
                words = _styled_words(cell.text, cell.runs)
                lines = self._wrap(words, size, max(x1 - x0 - 2 * pad, 20.0))
                max_lines = max(1, int((rh - 2 * pad) / lead))
                font = self.fonts.get(bold=is_head or cell.is_header)
                ty = y0 + pad + size
                for line in lines[:max_lines]:
                    if not line:
                        continue
                    self._emit_words(x0 + pad, ty, line, size,
                                     plain_font=font)
                    ty += lead

        # Grid lines: per-segment so span interiors stay open.
        for r in range(n_rows + 1):
            y = base_y + row_y[r]
            if r == 0 or r == n_rows:
                self.page.line(col_x[0], y, col_x[-1], y, _RULE, 0.4)
                continue
            c = 0
            while c < col_count:
                if (r, c) in h_interior:
                    c += 1
                    continue
                start = c
                while c < col_count and (r, c) not in h_interior:
                    c += 1
                self.page.line(col_x[start], y, col_x[c], y, _RULE, 0.4)
        for c in range(col_count + 1):
            x = col_x[c]
            if c == 0 or c == col_count:
                self.page.line(x, base_y, x, base_y + row_y[-1], _RULE, 0.4)
                continue
            r = 0
            while r < n_rows:
                if (c, r) in v_interior:
                    r += 1
                    continue
                start = r
                while r < n_rows and (c, r) not in v_interior:
                    r += 1
                self.page.line(x, base_y + row_y[start],
                               x, base_y + row_y[r], _RULE, 0.4)
        self.y = base_y + row_y[-1]

    def _table_flow(
        self,
        item: TableItem,
        grid: list[list[Any]],
        col_x: list[float],
        row_heights: list[float],
        col_count: int,
        occupied: set[tuple[int, int]],
        *,
        size: float,
        lead: float,
        pad: float,
    ) -> None:
        """Row-by-row table flow for tables taller than one page.

        Row spans are honored for placement but a spanning cell's text
        is clipped to its origin row's height (documented degradation).
        """
        for r, cells in enumerate(grid):
            rh = row_heights[r]
            self.ensure(rh + 2)
            y0 = self.y
            is_head = r < item.header_row_count or any(
                cell is not None and cell.is_header for cell in cells
            )
            covered = {
                c for c in range(col_count)
                if (r, c) in occupied
                and grid[r][c] is None
            }
            for c, cell in enumerate(cells):
                if cell is None or c in covered:
                    continue
                span = max(cell.column_span, 1)
                x0, x1 = col_x[c], col_x[min(c + span, col_count)]
                if is_head:
                    self.page.fill_rect(x0, y0, x1 - x0, rh, _LIGHT_GRAY)
                if cell.text:
                    bold = is_head or cell.is_header
                    font = self.fonts.get(bold=bold)
                    lines = self._wrap(
                        _styled_words(cell.text, cell.runs), size,
                        max(x1 - x0 - 2 * pad, 20.0),
                    )
                    ty = y0 + pad + size
                    for line in lines:
                        self._emit_words(x0 + pad, ty, line, size,
                                         plain_font=font)
                        ty += lead
            # Grid lines.
            for c in range(col_count + 1):
                self.page.line(col_x[c], y0, col_x[c], y0 + rh, _RULE, 0.4)
            self.page.line(col_x[0], y0, col_x[-1], y0, _RULE, 0.4)
            self.page.line(col_x[0], y0 + rh, col_x[-1], y0 + rh,
                           _RULE, 0.4)
            self.y += rh

    # -- pictures -----------------------------------------------------------------

    def picture(self, item: PictureItem, depth: int) -> None:
        asset = self.assets.get(item.asset_id)
        pic = self.pictures.for_asset(asset) if asset is not None else None
        if pic is None:
            self._picture_placeholder(item, depth)
            return
        max_w = self.content_w - depth * 18.0
        scale = min(max_w / pic.width, 1.0)
        max_h = (self.page_h - 2 * self.margin) * 0.7
        if pic.height * scale > max_h:
            scale = max_h / pic.height
        w, h = pic.width * scale, pic.height * scale
        self.ensure(h + 8)
        image = _embed(self.writer, self.page, pic)
        if image is None:
            self._picture_placeholder(item, depth)
            return
        self.page.image(image, self.margin + depth * 18.0, self.y, w, h)
        self.y += h + 4.0
        if item.caption:
            self.text_block(_styled_words(item.caption, None),
                            self.options.base_font_size - 2.0,
                            color=_GRAY, space_after=8.0)
        else:
            self.space(4.0)

    def _picture_placeholder(self, item: PictureItem, depth: int) -> None:
        label = item.alt_text or item.asset_id
        self.text_block(
            [_Word(label, (False, True, False, False, False))],
            self.options.base_font_size - 1.0, indent=depth * 18.0,
            color=_GRAY, space_after=6.0,
        )

    # -- document ---------------------------------------------------------------

    def render(self, document: Document) -> None:
        self.assets = {a.id: a for a in document.assets}
        self.pictures = _PictureResolver(self.assets)
        by_id = {item.id: item for item in document.items}
        for root_id in document.body:
            item = by_id.get(root_id)
            if item is not None:
                self.emit_item(item, by_id)
        for root_id in document.unplaced:
            item = by_id.get(root_id)
            if item is not None:
                self.emit_item(item, by_id)
        if self.options.include_furniture:
            for root_id in document.furniture:
                item = by_id.get(root_id)
                if item is not None:
                    self._furniture(item, by_id)

    def _furniture(self, item: DocumentItem, by_id: dict[Any, Any]) -> None:
        layer = getattr(item, "layer", "body")
        texts: list[str] = []
        if isinstance(item, TextItem):
            texts.append(item.text)
        for child_id in getattr(item, "children", []):
            child = by_id.get(child_id)
            if isinstance(child, TextItem):
                texts.append(child.text)
        text = " ".join(t for t in texts if t).strip()
        if text:
            self.text_block(
                [_Word(f"[{layer}] {text}", _PLAIN)],
                self.options.base_font_size - 3.0, color=_GRAY,
                space_after=2.0,
            )
