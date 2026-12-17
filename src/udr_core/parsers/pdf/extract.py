"""PDF text extraction and layout analysis.

Uses ``pypdf``'s ``visitor_text`` callback, which reports each text
fragment's position (``cm``/``tm`` matrices), font size, and font
dictionary. Fragments are clustered into visual lines (tolerance based on
font size), lines into paragraph blocks (vertical-gap heuristic), and
blocks are classified as headings when their font size exceeds the
document median by a fixed ratio. PDF has no semantic markup, so this is
a best-effort geometric reconstruction: multi-column layouts, rotated
text, and complex tables degrade to reading-order text flow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pypdf import PdfReader
from pypdf.generic import IndirectObject

# A block whose mean font size is at least this multiple of the document
# median becomes a heading; the level is derived from the ratio.
_HEADING_MIN_RATIO = 1.15

# Vertical gap between baselines (as a multiple of font size) that still
# counts as the same paragraph.
_PARAGRAPH_GAP_RATIO = 1.8

# Horizontal gap (as a multiple of font size) that implies a word space.
_SPACE_GAP_RATIO = 0.3

# Estimated average glyph advance, as a fraction of font size.
_GLYPH_WIDTH = 0.5

_BOLD_NAMES = ("bold", "black", "heavy", "demi", "semibold")
_ITALIC_NAMES = ("italic", "oblique")

_WS_RE = re.compile(r"\s+")
_DIGITS_RE = re.compile(r"\d+")


@dataclass
class Fragment:
    """One text-showing operation with geometry, in top-left coordinates."""

    text: str
    x: float
    y: float
    font_size: float
    bold: bool = False
    italic: bool = False

    @property
    def right(self) -> float:
        return self.x + len(self.text) * self.font_size * _GLYPH_WIDTH


@dataclass
class Line:
    """Fragments sharing a baseline, left-to-right."""

    y: float
    fragments: list[Fragment] = field(default_factory=list)
    font_size: float = 12.0

    @property
    def x0(self) -> float:
        return min(f.x for f in self.fragments)

    @property
    def x1(self) -> float:
        return max(f.right for f in self.fragments)

    @property
    def height(self) -> float:
        return max(f.font_size for f in self.fragments)


@dataclass
class Block:
    """A paragraph-level run of lines on one page."""

    page_index: int
    page_number: int
    lines: list[Line]
    text: str
    x: float
    y: float
    width: float
    height: float
    font_size: float
    styled: bool
    segments: list[tuple[str, bool, bool]]
    page_width: float = 0.0
    page_height: float = 0.0

    @property
    def top(self) -> float:
        return self.y

    @property
    def bottom(self) -> float:
        return self.y + self.height


def apply_matrices(
    cm: tuple[float, ...] | list[float],
    tm: tuple[float, ...] | list[float],
) -> tuple[float, float]:
    """Compose the text position: ``cm * tm`` applied to the origin."""
    return (
        cm[0] * tm[4] + cm[2] * tm[5] + cm[4],
        cm[1] * tm[4] + cm[3] * tm[5] + cm[5],
    )


def _font_name(font_dict: Any) -> str:
    if not font_dict:
        return ""
    try:
        base = font_dict.get("/BaseFont")
    except AttributeError:
        return ""
    if base is None:
        return ""
    if isinstance(base, IndirectObject):
        try:
            base = base.get_object()
        except Exception:
            return ""
    return str(base).lower()


def extract_fragments(page: Any) -> tuple[list[Fragment], float, float]:
    """Collect positioned text fragments from one PDF page.

    Returns ``(fragments, page_width, page_height)`` in top-left
    coordinates relative to the page's top-left corner.
    """
    mediabox = page.mediabox
    left = float(mediabox[0])
    bottom = float(mediabox[1])
    right = float(mediabox[2])
    top = float(mediabox[3])
    page_width = right - left
    page_height = top - bottom

    fragments: list[Fragment] = []

    def visitor(
        text: Any,
        cm: Any,
        tm: Any,
        font_dict: Any,
        font_size: Any,
    ) -> None:
        if not isinstance(text, str) or not text.strip():
            return
        try:
            x_raw, y_raw = apply_matrices(cm, tm)
            size = float(font_size or 12.0)
        except (TypeError, ValueError, IndexError):
            return
        name = _font_name(font_dict)
        fragments.append(
            Fragment(
                text=text,
                x=x_raw - left,
                y=top - y_raw,
                font_size=size if size > 0 else 12.0,
                bold=any(tag in name for tag in _BOLD_NAMES),
                italic=any(tag in name for tag in _ITALIC_NAMES),
            )
        )

    page.extract_text(visitor_text=visitor)
    return fragments, page_width, page_height


def group_lines(fragments: list[Fragment]) -> list[Line]:
    """Cluster fragments into visual lines by baseline proximity."""
    ordered = sorted(fragments, key=lambda f: (f.y, f.x))
    lines: list[Line] = []
    for frag in ordered:
        if lines:
            line = lines[-1]
            tolerance = max(2.0, 0.4 * max(line.font_size, frag.font_size))
            if abs(frag.y - line.y) <= tolerance:
                line.fragments.append(frag)
                line.y = sum(f.y for f in line.fragments) / len(line.fragments)
                line.font_size = max(line.font_size, frag.font_size)
                continue
        lines.append(Line(y=frag.y, fragments=[frag], font_size=frag.font_size))
    for line in lines:
        line.fragments.sort(key=lambda f: f.x)
    return lines


def _line_segments(line: Line) -> list[tuple[str, bool, bool]]:
    """Flatten a line to ``(text, bold, italic)`` segments with spaces."""
    segments: list[tuple[str, bool, bool]] = []
    prev_right: float | None = None
    prev_size = line.font_size
    for frag in line.fragments:
        text = frag.text.strip("\n")
        if not text.strip():
            continue
        text = _WS_RE.sub(" ", text).strip()
        if not text:
            continue
        if prev_right is not None:
            gap = frag.x - prev_right
            if gap > _SPACE_GAP_RATIO * prev_size:
                segments.append((" ", False, False))
        segments.append((text, frag.bold, frag.italic))
        prev_right = frag.right
        prev_size = frag.font_size
    return segments


def blocks_for_page(
    fragments: list[Fragment],
    *,
    page_index: int,
    page_number: int,
    page_width: float,
    page_height: float,
) -> list[Block]:
    """Group a page's fragments into paragraph-level blocks."""
    lines = group_lines(fragments)
    blocks: list[Block] = []
    current: list[Line] = []

    def flush() -> None:
        if not current:
            return
        blocks.append(
            _make_block(
                current,
                page_index,
                page_number,
                page_width=page_width,
                page_height=page_height,
            )
        )

    for line in lines:
        if current:
            prev = current[-1]
            delta = line.y - prev.y
            limit = _PARAGRAPH_GAP_RATIO * min(prev.height, line.height)
            if delta > limit:
                flush()
                current = []
        current.append(line)
    flush()
    return blocks


def _make_block(
    lines: list[Line],
    page_index: int,
    page_number: int,
    *,
    page_width: float,
    page_height: float,
) -> Block:
    parts: list[str] = []
    segments: list[tuple[str, bool, bool]] = []
    styled = False
    weighted = 0.0
    weight = 0.0
    x0 = min(line.x0 for line in lines)
    x1 = max(line.x1 for line in lines)
    y0 = min(line.y for line in lines)
    y1 = max(line.y + line.height for line in lines)

    for index, line in enumerate(lines):
        if index:
            parts.append("\n")
            if segments:
                last_text, last_bold, last_italic = segments[-1]
                segments[-1] = (last_text + "\n", last_bold, last_italic)
        line_parts: list[str] = []
        for seg_text, bold, italic in _line_segments(line):
            line_parts.append(seg_text)
            segments.append((seg_text, bold, italic))
            styled = styled or bold or italic
        parts.extend(line_parts)
        chars = sum(len(seg) for seg in line_parts)
        weighted += line.font_size * chars
        weight += chars

    font_size = weighted / weight if weight else (lines[0].font_size if lines else 12.0)
    return Block(
        page_index=page_index,
        page_number=page_number,
        lines=lines,
        text="".join(parts),
        x=x0,
        y=y0,
        width=max(0.1, x1 - x0),
        height=max(0.1, y1 - y0),
        font_size=font_size,
        styled=styled,
        segments=segments,
        page_width=page_width,
        page_height=page_height,
    )


def heading_level(font_size: float, median_size: float) -> int | None:
    """Return a heading level for ``font_size``, or ``None`` for body text."""
    if median_size <= 0:
        return None
    ratio = font_size / median_size
    if ratio < _HEADING_MIN_RATIO:
        return None
    if ratio >= 1.8:
        return 1
    if ratio >= 1.4:
        return 2
    return 3


def document_median_size(blocks: list[Block]) -> float:
    """Body-text font size estimate: char-weighted median block size.

    Weighting by text length keeps short headings from skewing the
    baseline toward their own size.
    """
    weighted = sorted(
        (block.font_size, len(block.text))
        for block in blocks
        if block.text.strip()
    )
    total = sum(weight for _size, weight in weighted)
    if not total:
        return 0.0
    half = total / 2
    accumulated = 0
    for size, weight in weighted:
        accumulated += weight
        if accumulated >= half:
            return float(size)
    return float(weighted[-1][0]) if weighted else 0.0


def normalize_margin_text(text: str) -> str:
    """Normalize margin-band text so page numbers still match."""
    lowered = text.lower()
    lowered = _DIGITS_RE.sub("#", lowered)
    return _WS_RE.sub(" ", lowered).strip()


def margin_band(
    block: Block, page_height: float, margin_fraction: float
) -> str | None:
    """Classify a block wholly inside a margin band as header/footer."""
    if not block.lines:
        return None
    top_limit = page_height * margin_fraction
    bottom_limit = page_height * (1.0 - margin_fraction)
    in_header = all(line.y < top_limit for line in block.lines)
    in_footer = all(line.y > bottom_limit for line in block.lines)
    if in_header:
        return "header"
    if in_footer:
        return "footer"
    return None


def read_page_count(reader: PdfReader) -> int:
    return len(reader.pages)
