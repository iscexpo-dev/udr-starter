# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Image format sniffing: magic bytes -> media type, dimensions, EXIF.

Pure stdlib ``struct`` parsing — no image decoding libraries. Formats
with container complexity we do not fully parse (AVIF, HEIC) still get
a media type but ``width``/``height`` stay ``None``.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class ImageInfo:
    """Sniffed facts about an image blob."""

    media_type: str
    width: int | None = None
    height: int | None = None
    exif_orientation: int | None = None
    format_name: str = "unknown"


def sniff(data: bytes) -> ImageInfo | None:
    """Return ``ImageInfo`` for ``data``, or ``None`` if not an image."""
    if len(data) < 12:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = _dims_or_none(_png_dimensions(data))
        return ImageInfo("image/png", width, height, format_name="png")
    if data[:3] == b"\xff\xd8\xff":
        width, height = _jpeg_dimensions(data)
        return ImageInfo(
            "image/jpeg",
            width,
            height,
            exif_orientation=_jpeg_exif_orientation(data),
            format_name="jpeg",
        )
    if data[:6] in (b"GIF87a", b"GIF89a"):
        width, height = struct.unpack_from("<HH", data, 6)
        return ImageInfo("image/gif", width, height, format_name="gif")
    if data[:2] == b"BM":
        width, height = _dims_or_none(_bmp_dimensions(data))
        return ImageInfo("image/bmp", width, height, format_name="bmp")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        width, height = _dims_or_none(_webp_dimensions(data))
        return ImageInfo("image/webp", width, height, format_name="webp")
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        width, height = _dims_or_none(_tiff_dimensions(data))
        return ImageInfo("image/tiff", width, height, format_name="tiff")
    if data[:4] == b"\x00\x00\x01\x00":
        return ImageInfo("image/x-icon", format_name="ico")
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return ImageInfo("image/avif", format_name="avif")
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1"):
        return ImageInfo("image/heic", format_name="heic")
    return None


def _dims_or_none(
    dims: tuple[int | None, int | None] | None,
) -> tuple[int | None, int | None]:
    return dims if dims is not None else (None, None)


# -- PNG --------------------------------------------------------------------


def _png_dimensions(data: bytes) -> tuple[int, int] | None:
    # Signature(8) + length(4) + "IHDR"(4) + width(4) + height(4)
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack_from(">II", data, 16)
    if width == 0 or height == 0:
        return None
    return width, height


# -- JPEG -------------------------------------------------------------------

_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


def _jpeg_dimensions(data: bytes) -> tuple[int | None, int | None]:
    """Scan JPEG segments for a start-of-frame marker."""
    pos = 2  # skip SOI
    length = len(data)
    while pos + 9 < length:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        if pos + 4 > length:
            break
        segment_length = struct.unpack_from(">H", data, pos + 2)[0]
        if segment_length < 2:
            break
        if marker in _SOF_MARKERS:
            # length(2) precision(1) height(2) width(2)
            height = struct.unpack_from(">H", data, pos + 5)[0]
            width = struct.unpack_from(">H", data, pos + 7)[0]
            return (width or None, height or None)
        pos += 2 + segment_length
    return None, None


def _jpeg_exif_orientation(data: bytes) -> int | None:
    """Extract EXIF tag 0x0112 (Orientation) from APP1 segments."""
    pos = 2
    length = len(data)
    while pos + 4 < length:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker == 0xDA:  # start of scan: no more metadata
            break
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        segment_length = struct.unpack_from(">H", data, pos + 2)[0]
        if segment_length < 2:
            break
        if marker == 0xE1 and data[pos + 4 : pos + 10] == b"Exif\x00\x00":
            orientation = _tiff_orientation(data, pos + 10)
            if orientation is not None:
                return orientation
        pos += 2 + segment_length
    return None


def _tiff_orientation(data: bytes, offset: int) -> int | None:
    """Read IFD0 tag 0x0112 from a TIFF block starting at ``offset``."""
    endian = data[offset : offset + 2]
    if endian == b"II":
        bo = "<"
    elif endian == b"MM":
        bo = ">"
    else:
        return None
    try:
        ifd_offset = struct.unpack_from(bo + "I", data, offset + 4)[0]
        ifd = offset + ifd_offset
        count = struct.unpack_from(bo + "H", data, ifd)[0]
        for i in range(count):
            entry = ifd + 2 + i * 12
            tag, field_type = struct.unpack_from(bo + "HH", data, entry)
            if tag != 0x0112 or field_type != 3:
                continue
            # SHORT count=1: value sits in the first 2 bytes of the
            # 4-byte value field, already in file byte order.
            value = struct.unpack_from(bo + "H", data, entry + 8)[0]
            return value if 1 <= value <= 8 else None
    except struct.error:
        return None
    return None


# -- BMP --------------------------------------------------------------------


def _bmp_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 26:
        return None
    dib_size = struct.unpack_from("<I", data, 14)[0]
    try:
        if dib_size == 12:  # BITMAPCOREHEADER
            width, height = struct.unpack_from("<HH", data, 18)
        else:
            width, height = struct.unpack_from("<ii", data, 18)
            height = abs(height)
    except struct.error:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


# -- WebP -------------------------------------------------------------------


def _webp_dimensions(data: bytes) -> tuple[int | None, int | None] | None:
    if len(data) < 30:
        return None
    chunk = data[12:16]
    try:
        if chunk == b"VP8X":
            # Canvas size: 24-bit LE minus one, at offsets 24 and 27.
            width = int.from_bytes(data[24:27], "little") + 1
            height = int.from_bytes(data[27:30], "little") + 1
            return width, height
        if chunk == b"VP8 ":
            # Lossy bitstream: start code 9D 01 2A then 14-bit dims.
            if data[23:26] != b"\x9d\x01\x2a":
                return None
            width = struct.unpack_from("<H", data, 26)[0] & 0x3FFF
            height = struct.unpack_from("<H", data, 28)[0] & 0x3FFF
            return (width or None, height or None)
        if chunk == b"VP8L":
            if data[20] != 0x2F:
                return None
            bits = struct.unpack_from("<I", data, 21)[0]
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return width, height
    except struct.error:
        return None
    return None


# -- TIFF -------------------------------------------------------------------


def _tiff_dimensions(data: bytes) -> tuple[int, int] | None:
    """Read IFD0 tags 256/257 (ImageWidth/ImageLength)."""
    endian = data[:2]
    bo = "<" if endian == b"II" else ">"
    try:
        magic = struct.unpack_from(bo + "H", data, 2)[0]
        if magic != 42:
            return None
        ifd_offset = struct.unpack_from(bo + "I", data, 4)[0]
        ifd = ifd_offset
        count = struct.unpack_from(bo + "H", data, ifd)[0]
        width: int | None = None
        height: int | None = None
        type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8}
        for i in range(count):
            entry = ifd + 2 + i * 12
            tag, field_type, n_values = struct.unpack_from(
                bo + "HHI", data, entry
            )
            if tag not in (256, 257):
                continue
            size = type_sizes.get(field_type, 0) * n_values
            if size <= 4:
                raw = data[entry + 8 : entry + 8 + size]
            else:
                value_offset = struct.unpack_from(bo + "I", data, entry + 8)[0]
                raw = data[value_offset : value_offset + size]
            if field_type == 3 and len(raw) >= 2:
                value = int(struct.unpack(bo + "H", raw[:2])[0])
            elif field_type == 4 and len(raw) >= 4:
                value = int(struct.unpack(bo + "I", raw[:4])[0])
            else:
                continue
            if tag == 256:
                width = value
            else:
                height = value
        if width and height:
            return width, height
    except struct.error:
        return None
    return None
