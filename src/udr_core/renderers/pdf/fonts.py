# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Font metrics and resources for the PDF renderer.

Two font kinds are supported:

- **Base-14** (default): the PDF standard fonts. Nothing is embedded;
  viewers substitute real fonts. Widths come from the Adobe core-font
  AFM data (units per 1000 em). Only WinAnsi-representable characters
  survive — anything else degrades to ``?``.
- **Embedded TrueType** (``PdfRenderOptions.font_*``): a whole ``.ttf``
  program is embedded unsubsetted as ``/FontFile2`` with
  ``/Identity-H`` encoding — CIDs are glyph ids and a ``/ToUnicode``
  CMap preserves text extraction. Any Unicode the font's ``cmap``
  covers renders correctly, including CJK.

``FontTable`` is created per render so output is deterministic
regardless of render history.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from udr_core.renderers.pdf.ttf import EmbeddedFontData

# Helvetica widths for ASCII 32..126 (AFM ``C`` values / 1000).
_HELVETICA_WIDTHS: dict[int, int] = {
    32: 278, 33: 278, 34: 355, 35: 556, 36: 556, 37: 889, 38: 667,
    39: 191, 40: 333, 41: 333, 42: 389, 43: 584, 44: 278, 45: 333,
    46: 278, 47: 278,
    48: 556, 49: 556, 50: 556, 51: 556, 52: 556, 53: 556, 54: 556,
    55: 556, 56: 556, 57: 556,
    58: 278, 59: 278, 60: 584, 61: 584, 62: 584, 63: 556, 64: 1015,
    65: 667, 66: 667, 67: 722, 68: 722, 69: 667, 70: 611, 71: 778,
    72: 722, 73: 278, 74: 500, 75: 667, 76: 556, 77: 833, 78: 722,
    79: 778, 80: 667, 81: 778, 82: 722, 83: 667, 84: 611, 85: 722,
    86: 667, 87: 944, 88: 667, 89: 667, 90: 611,
    91: 278, 92: 278, 93: 278, 94: 469, 95: 556, 96: 333,
    97: 556, 98: 556, 99: 500, 100: 556, 101: 556, 102: 278, 103: 556,
    104: 556, 105: 222, 106: 222, 107: 500, 108: 222, 109: 833, 110: 556,
    111: 556, 112: 556, 113: 556, 114: 333, 115: 500, 116: 278, 117: 556,
    118: 500, 119: 722, 120: 500, 121: 500, 122: 500,
    123: 334, 124: 260, 125: 334, 126: 584,
}

_BOLD_SCALE = 1.05


class PdfFont:
    """A font resource — base-14 or embedded TrueType."""

    def __init__(
        self,
        key: str,
        base_font: str,
        *,
        bold: bool = False,
        italic: bool = False,
        code: bool = False,
        embedded: EmbeddedFontData | None = None,
    ) -> None:
        self.key = key
        self.base_font = (
            f"{embedded.tag}+{_pdf_name(embedded.family)}"
            if embedded is not None
            else base_font
        )
        self.bold = bold
        self.italic = italic
        self.code = code
        self.embedded = embedded
        # Glyph ids actually drawn; drives /W and /ToUnicode emission.
        self.used_glyphs: set[int] = set()

    @property
    def resource_name(self) -> str:
        return f"/F{self.key}"

    @property
    def is_composite(self) -> bool:
        return self.embedded is not None

    def char_width(self, char: str) -> float:
        """Advance width of ``char`` in 1/1000 em units."""
        if self.embedded is not None:
            gid = self.embedded.glyph_id(char)
            return self.embedded.width_1000(gid if gid is not None else 0)
        if self.code:
            return 600.0
        code = ord(char)
        if 32 <= code <= 126:
            width = float(_HELVETICA_WIDTHS[code])
            return width * _BOLD_SCALE if self.bold else width
        # Approximate width for non-ASCII (WinAnsi subset we emit).
        return 556.0 * (_BOLD_SCALE if self.bold else 1.0)

    def text_width(self, text: str, size: float) -> float:
        return sum(self.char_width(c) for c in text) * size / 1000.0

    def pdf_token(self, text: str) -> str:
        """The PDF string object showing ``text`` in this font.

        Base-14 fonts emit a ``(literal)`` string; embedded fonts emit
        a ``<hex>`` string of 2-byte glyph ids and record usage for
        ``/W`` + ``/ToUnicode`` generation. Characters the embedded
        font cannot map are skipped.
        """
        if self.embedded is None:
            return f"({escape_pdf_text(text)})"
        glyphs: list[int] = []
        for char in text:
            gid = self.embedded.glyph_id(char)
            if gid is None:
                continue
            self.used_glyphs.add(gid)
            glyphs.append(gid)
        hexed = "".join(f"{gid:04X}" for gid in glyphs)
        return f"<{hexed}>"

    # -- composite-font serialization (embedded fonts only) ----------------

    def widths_entry(self) -> str:
        """``/W`` array body for the descendant CIDFont (1000-em units)."""
        assert self.embedded is not None
        gids = sorted(self.used_glyphs)
        parts: list[str] = []
        index = 0
        while index < len(gids):
            end = index
            while (
                end + 1 < len(gids) and gids[end + 1] == gids[end] + 1
            ):
                end += 1
            run = gids[index : end + 1]
            widths = " ".join(
                str(round(self.embedded.width_1000(gid))) for gid in run
            )
            parts.append(f"{run[0]} [{widths}]")
            index = end + 1
        return " ".join(parts)

    def tounicode_cmap(self) -> bytes:
        """``/ToUnicode`` CMap mapping used CIDs (glyph ids) to Unicode."""
        assert self.embedded is not None
        pairs: list[tuple[int, int]] = []
        for gid in sorted(self.used_glyphs):
            code = self.embedded.unicode_for_gid(gid)
            if code is not None:
                pairs.append((gid, code))
        lines = [
            "/CIDInit /ProcSet findresource begin",
            "12 dict begin",
            "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
            "/Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def",
            "/CMapType 2 def",
            "1 begincodespacerange",
            "<0000> <FFFF>",
            "endcodespacerange",
        ]
        for start in range(0, len(pairs), 100):
            chunk = pairs[start : start + 100]
            lines.append(f"{len(chunk)} beginbfchar")
            for gid, code in chunk:
                dst = chr(code).encode("utf-16-be").hex().upper()
                lines.append(f"<{gid:04X}> <{dst}>")
            lines.append("endbfchar")
        lines += [
            "endcmap",
            "CMapName currentdict /CMap defineresource pop",
            "end",
            "end",
        ]
        return ("\n".join(lines) + "\n").encode("ascii")


class FontTable:
    """Per-render font registry; assigns stable ``/F<n>`` keys.

    ``embedded`` maps style names (``regular``, ``bold``, ``italic``,
    ``bold_italic``) to parsed ``EmbeddedFontData``. Styles without a
    dedicated file fall back to ``regular``; ``code`` always uses the
    base-14 Courier so monospace intent survives.
    """

    def __init__(
        self,
        embedded: dict[str, EmbeddedFontData] | None = None,
    ) -> None:
        self._embedded = dict(embedded or {})
        self._fonts: dict[tuple[object, ...], PdfFont] = {}

    def get(
        self, *, bold: bool = False, italic: bool = False, code: bool = False
    ) -> PdfFont:
        if not code and self._embedded:
            style = (
                "bold_italic"
                if bold and italic
                else "bold"
                if bold
                else "italic"
                if italic
                else "regular"
            )
            data = self._embedded.get(style) or self._embedded.get(
                "regular"
            )
            if data is not None:
                key: tuple[object, ...] = ("embedded", data)
                font = self._fonts.get(key)
                if font is None:
                    font = PdfFont(
                        str(len(self._fonts) + 1), "", embedded=data
                    )
                    self._fonts[key] = font
                return font
        key = ("base14", bold, italic, code)
        font = self._fonts.get(key)
        if font is None:
            index = len(self._fonts) + 1
            if code:
                base = "Courier"
            elif bold and italic:
                base = "Helvetica-BoldOblique"
            elif bold:
                base = "Helvetica-Bold"
            elif italic:
                base = "Helvetica-Oblique"
            else:
                base = "Helvetica"
            font = PdfFont(
                str(index), base, bold=bold, italic=italic, code=code
            )
            self._fonts[key] = font
        return font

    def fonts(self) -> list[PdfFont]:
        return list(self._fonts.values())


_PDF_NAME_BAD = re.compile(r"[^A-Za-z0-9]")


def _pdf_name(text: str) -> str:
    """Sanitize a family name for use inside a PDF name object."""
    cleaned = _PDF_NAME_BAD.sub("-", text).strip("-")
    return cleaned or "Font"


_PDF_ESCAPE = re.compile(r"[()\\]")


def escape_pdf_text(text: str) -> str:
    """Escape a PDF literal string; map to WinAnsi-representable chars."""
    out: list[str] = []
    for char in text:
        code = ord(char)
        if char in "()\\":
            out.append("\\" + char)
        elif code < 32 or code > 255:
            out.append("?")
        elif 128 <= code <= 255:
            # WinAnsiEncoding differs from Latin-1 in 0x80-0x9F; keep it
            # simple and emit the raw byte — viewers tolerate it.
            out.append(char)
        else:
            out.append(char)
    return "".join(out)
