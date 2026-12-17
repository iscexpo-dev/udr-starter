# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Minimal TrueType font parsing for PDF font embedding (M14).

Parses just enough of the sfnt format to embed a whole ``.ttf`` file
unsubsetted: ``head`` (units-per-em, bounding box), ``hhea`` (ascent/
descent, metric count), ``maxp`` (glyph count), ``hmtx`` (advance
widths), ``cmap`` (Unicode -> glyph id, formats 4 and 12), and ``name``
(family name). Glyph outlines are never touched — the original font
program is embedded verbatim as a ``/FontFile2`` stream, so this
parser stays small and total file size is the trade-off (no
subsetting).
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from pathlib import Path

_MAX_FONT_BYTES = 64 * 1024 * 1024
_MAX_GLYPHS = 65536


class TtfError(ValueError):
    """Raised when a font file cannot be parsed."""


@dataclass(eq=False)
class EmbeddedFontData:
    """Parsed metrics + raw program for one TrueType font."""

    family: str
    data: bytes
    units_per_em: int
    ascent: int
    descent: int
    bbox: tuple[int, int, int, int]
    advances: tuple[int, ...] = field(repr=False)
    cmap: dict[int, int] = field(repr=False, default_factory=dict)
    tag: str = ""
    fs_type: int = 0
    _unicode_by_gid: dict[int, int] | None = field(
        default=None, repr=False, compare=False
    )

    # -- construction -----------------------------------------------------

    @classmethod
    def from_file(cls, path: str | Path) -> EmbeddedFontData:
        file_path = Path(path)
        try:
            data = file_path.read_bytes()
        except OSError as exc:
            raise TtfError(f"Cannot read font file {file_path}: {exc}") from exc
        return cls.from_bytes(data, fallback_name=file_path.stem)

    @classmethod
    def from_bytes(
        cls, data: bytes, *, fallback_name: str = "Embedded"
    ) -> EmbeddedFontData:
        if len(data) > _MAX_FONT_BYTES:
            raise TtfError("Font file exceeds the 64 MiB limit")
        tables = _table_directory(data)
        head = _table(data, tables, "head")
        hhea = _table(data, tables, "hhea")
        maxp = _table(data, tables, "maxp")
        hmtx = _table(data, tables, "hmtx")
        if head is None or hhea is None or maxp is None or hmtx is None:
            raise TtfError("Font is missing required TrueType tables")
        if len(head) < 54 or len(hhea) < 36 or len(maxp) < 6:
            raise TtfError("Truncated required font tables")

        units_per_em = _u16(head, 18)
        if units_per_em <= 0:
            raise TtfError("Invalid units-per-em")
        num_glyphs = _u16(maxp, 4)
        if not 0 < num_glyphs <= _MAX_GLYPHS:
            raise TtfError("Invalid glyph count")
        num_metrics = _u16(hhea, 34)
        if num_metrics <= 0 or num_metrics > num_glyphs:
            raise TtfError("Invalid horizontal metric count")

        advances = _parse_hmtx(hmtx, num_metrics, num_glyphs)
        cmap_table = _table(data, tables, "cmap")
        cmap = _parse_cmap(cmap_table) if cmap_table else {}
        name_table = _table(data, tables, "name")
        family = (
            (_parse_name(name_table) if name_table else None)
            or fallback_name
        )

        bbox = (
            _i16(head, 36),
            _i16(head, 38),
            _i16(head, 40),
            _i16(head, 42),
        )
        os2 = _table(data, tables, "OS/2")
        fs_type = _u16(os2, 8) if os2 is not None and len(os2) >= 10 else 0
        _check_embedding_permission(fs_type, family)

        font = cls(
            family=family,
            data=data,
            units_per_em=units_per_em,
            ascent=_i16(hhea, 4),
            descent=_i16(hhea, 6),
            bbox=bbox,
            advances=advances,
            cmap=cmap,
            fs_type=fs_type,
        )
        font.tag = _subset_tag(family)
        return font

    # -- metrics ------------------------------------------------------------

    def glyph_id(self, char: str) -> int | None:
        """Glyph id for ``char``, or ``None`` when unmapped."""
        if len(char) != 1:
            return None
        gid = self.cmap.get(ord(char))
        if gid is None or gid >= len(self.advances):
            return None
        return gid

    def advance(self, gid: int) -> int:
        """Advance width of ``gid`` in font units."""
        if 0 <= gid < len(self.advances):
            return self.advances[gid]
        return self.advances[-1] if self.advances else 0

    def width_1000(self, gid: int) -> float:
        """Advance width normalized to 1000 units/em (PDF text space)."""
        return self.advance(gid) * 1000.0 / self.units_per_em

    def unicode_for_gid(self, gid: int) -> int | None:
        """A Unicode code point mapping to ``gid`` (for ToUnicode)."""
        if self._unicode_by_gid is None:
            mapping: dict[int, int] = {}
            for code, mapped in sorted(self.cmap.items()):
                mapping.setdefault(mapped, code)
            self._unicode_by_gid = mapping
        return self._unicode_by_gid.get(gid)


# OS/2.fsType embedding-permission bits.
_FS_RESTRICTED = 0x0002
_FS_PREVIEW_PRINT = 0x0004
_FS_EDITABLE = 0x0008
_FS_NO_SUBSETTING = 0x0100
_FS_BITMAP_ONLY = 0x0200


def _check_embedding_permission(fs_type: int, family: str) -> None:
    """Enforce the font's declared embedding license (OS/2.fsType).

    UDR embeds the *whole* font program (no subsetting), which is
    permitted by installable (0), editable, preview-and-print, and
    no-subsetting licenses. Restricted-license and bitmap-only fonts
    are refused outright; anything else ambiguous is allowed because
    full-font embedding for document viewing is the least
    restrictive use those licenses contemplate.
    """
    if fs_type & _FS_RESTRICTED:
        raise TtfError(
            f"Font {family!r} has a restricted license "
            "(OS/2.fsType) and may not be embedded"
        )
    if fs_type & _FS_BITMAP_ONLY:
        raise TtfError(
            f"Font {family!r} permits bitmap-only embedding "
            "(OS/2.fsType); outline embedding is not allowed"
        )


def _u16(data: bytes, offset: int) -> int:
    return int(struct.unpack_from(">H", data, offset)[0])


def _i16(data: bytes, offset: int) -> int:
    return int(struct.unpack_from(">h", data, offset)[0])


def _u32(data: bytes, offset: int) -> int:
    return int(struct.unpack_from(">I", data, offset)[0])


def _table_directory(data: bytes) -> dict[bytes, tuple[int, int]]:
    """Map table tags to ``(offset, length)``; reject bad directories."""
    if len(data) < 12:
        raise TtfError("Not a TrueType font")
    if data[:4] not in (b"\x00\x01\x00\x00", b"true", b"typ1"):
        raise TtfError("Not a TrueType sfnt font")
    num_tables = _u16(data, 4)
    if num_tables > 256 or 12 + num_tables * 16 > len(data):
        raise TtfError("Invalid font table directory")
    tables: dict[bytes, tuple[int, int]] = {}
    for index in range(num_tables):
        record = 12 + index * 16
        tag = data[record : record + 4]
        offset = _u32(data, record + 8)
        length = _u32(data, record + 12)
        if offset + length > len(data):
            raise TtfError(f"Font table {tag!r} is out of bounds")
        tables[tag] = (offset, length)
    return tables


def _table(
    data: bytes, tables: dict[bytes, tuple[int, int]], tag: str
) -> bytes | None:
    found = tables.get(tag.encode("ascii"))
    if found is None:
        return None
    offset, length = found
    return data[offset : offset + length]


def _parse_hmtx(
    hmtx: bytes, num_metrics: int, num_glyphs: int
) -> tuple[int, ...]:
    """Advance widths for every glyph (long metrics + repeated tail)."""
    advances: list[int] = []
    for index in range(num_metrics):
        if 4 * index + 4 > len(hmtx):
            raise TtfError("Truncated hmtx table")
        advances.append(_u16(hmtx, 4 * index))
    tail = num_glyphs - num_metrics
    if tail > 0:
        last_advance_offset = 4 * (num_metrics - 1)
        if last_advance_offset + 2 > len(hmtx):
            raise TtfError("Truncated hmtx table")
        last = _u16(hmtx, last_advance_offset)
        advances.extend([last] * tail)
    return tuple(advances[:num_glyphs])


def _parse_cmap(cmap: bytes) -> dict[int, int]:
    """Best available Unicode->glyph subtable (format 12, then 4)."""
    if len(cmap) < 4:
        return {}
    num_tables = _u16(cmap, 2)
    if 4 + num_tables * 8 > len(cmap):
        return {}
    candidates: list[tuple[int, int, int]] = []
    for index in range(num_tables):
        record = 4 + index * 8
        platform = _u16(cmap, record)
        encoding = _u16(cmap, record + 2)
        offset = _u32(cmap, record + 4)
        if offset + 2 > len(cmap):
            continue
        fmt = _u16(cmap, offset)
        if fmt in (4, 12):
            candidates.append((platform, encoding, offset))
    if not candidates:
        return {}

    def score(candidate: tuple[int, int, int]) -> tuple[int, int]:
        platform, encoding, _offset = candidate
        # Prefer Windows UCS-4 (3/10 fmt12), then Unicode (0/*),
        # then Windows BMP (3/1 fmt4), then anything.
        if platform == 3 and encoding == 10:
            return (0, 0)
        if platform == 0:
            return (1, 0)
        if platform == 3 and encoding == 1:
            return (2, 0)
        return (3, 0)

    _platform, _encoding, offset = min(candidates, key=score)
    fmt = _u16(cmap, offset)
    if fmt == 12:
        return _cmap_format12(cmap, offset)
    return _cmap_format4(cmap, offset)


def _cmap_format4(cmap: bytes, offset: int) -> dict[int, int]:
    if offset + 16 > len(cmap):
        return {}
    seg_count = _u16(cmap, offset + 6) // 2
    if seg_count == 0 or seg_count > 4096:
        return {}
    end_base = offset + 14
    start_base = end_base + 2 * seg_count + 2
    delta_base = start_base + 2 * seg_count
    range_base = delta_base + 2 * seg_count
    if range_base + 2 * seg_count > len(cmap):
        return {}
    mapping: dict[int, int] = {}
    for seg in range(seg_count):
        end = _u16(cmap, end_base + 2 * seg)
        start = _u16(cmap, start_base + 2 * seg)
        delta = _i16(cmap, delta_base + 2 * seg)
        range_offset_pos = range_base + 2 * seg
        range_offset = _u16(cmap, range_offset_pos)
        if start == 0xFFFF and end == 0xFFFF:
            continue
        for code in range(start, min(end, 0xFFFE) + 1):
            if range_offset == 0:
                gid = (code + delta) & 0xFFFF
            else:
                glyph_pos = (
                    range_offset_pos + range_offset + 2 * (code - start)
                )
                if glyph_pos + 2 > len(cmap):
                    continue
                glyph = _u16(cmap, glyph_pos)
                gid = 0 if glyph == 0 else (glyph + delta) & 0xFFFF
            if gid:
                mapping[code] = gid
        if len(mapping) > 0x120000:
            return mapping
    return mapping


def _cmap_format12(cmap: bytes, offset: int) -> dict[int, int]:
    if offset + 16 > len(cmap):
        return {}
    num_groups = _u32(cmap, offset + 12)
    if num_groups > 0x110000:
        return {}
    groups_base = offset + 16
    if groups_base + num_groups * 12 > len(cmap):
        return {}
    mapping: dict[int, int] = {}
    for index in range(num_groups):
        record = groups_base + index * 12
        start_char = _u32(cmap, record)
        end_char = _u32(cmap, record + 4)
        start_gid = _u32(cmap, record + 8)
        if end_char < start_char or end_char - start_char > 0x110000:
            continue
        end_char = min(end_char, start_char + 0x40000)
        for code in range(start_char, min(end_char, 0x10FFFF) + 1):
            gid = start_gid + (code - start_char)
            if gid <= 0xFFFF:
                mapping[code] = gid
        if len(mapping) > 0x120000:
            return mapping
    return mapping


def _parse_name(name: bytes) -> str | None:
    """Best-effort family name (nameIDs 16, 1, 4; Windows preferred)."""
    if len(name) < 6:
        return None
    count = _u16(name, 2)
    string_offset = _u16(name, 4)
    if 6 + count * 12 > len(name):
        return None
    records: list[tuple[int, int, int, int, int]] = []
    for index in range(count):
        record = 6 + index * 12
        platform = _u16(name, record)
        _encoding = _u16(name, record + 2)
        _language = _u16(name, record + 4)
        name_id = _u16(name, record + 6)
        length = _u16(name, record + 8)
        offset = _u16(name, record + 10)
        if name_id in (1, 4, 16):
            records.append((platform, name_id, offset, length, index))

    def pick(name_id: int) -> str | None:
        candidates = [r for r in records if r[1] == name_id]
        if not candidates:
            return None
        candidates.sort(key=lambda r: (0 if r[0] == 3 else 1, r[4]))
        _platform, _nid, offset, length, _i = candidates[0]
        start = string_offset + offset
        if start + length > len(name):
            return None
        raw = name[start : start + length]
        try:
            text = (
                raw.decode("utf-16-be")
                if candidates[0][0] == 3
                else raw.decode("mac-roman")
            )
        except (UnicodeDecodeError, LookupError):
            return None
        return text.strip() or None

    for name_id in (16, 1, 4):
        found = pick(name_id)
        if found:
            return found
    return None


def _subset_tag(family: str) -> str:
    """Deterministic 6-letter font subset tag (PDF convention)."""
    digest = hashlib.sha256(family.encode("utf-8")).digest()
    letters = [
        chr(ord("A") + byte % 26) for byte in digest[:6]
    ]
    if letters[0].isdigit():
        letters[0] = "A"
    return "".join(letters)
