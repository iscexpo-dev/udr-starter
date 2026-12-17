# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Image embedding helpers for the PDF renderer.

JPEG bytes are embedded verbatim (``/DCTDecode``). PNG is decoded in
pure Python — ``zlib`` inflate plus scanline unfiltering — and
re-encoded as ``/FlateDecode`` samples, with an ``/SMask`` for alpha.
Other formats return ``None``; the layout layer draws a placeholder.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass


@dataclass
class DecodedImage:
    """Raw image samples ready for a PDF image XObject."""

    width: int
    height: int
    pixels: bytes  # RGB triplets, row-major
    alpha: bytes | None = None  # grayscale, row-major


def decode_png(data: bytes) -> DecodedImage | None:
    """Decode an 8-bit non-interlaced PNG to RGB(+alpha) samples."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = 0
    bit_depth = color_type = interlace = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        if pos + 12 + length > len(data):
            return None  # truncated chunk
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            if len(chunk) != 13:
                return None
            (
                width,
                height,
                bit_depth,
                color_type,
                _comp,
                _filt,
                interlace,
            ) = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if not width or not height or bit_depth != 8 or interlace != 0:
        return None
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None or color_type == 3:
        return None  # palette PNGs unsupported
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None
    stride = width * channels
    if len(raw) < (stride + 1) * height:
        return None
    out = bytearray(width * height * 3)
    alpha = bytearray(width * height) if channels in (2, 4) else None
    prev = bytearray(stride)
    src_pos = 0
    for y in range(height):
        filter_type = raw[src_pos]
        src_pos += 1
        line = bytearray(raw[src_pos : src_pos + stride])
        src_pos += stride
        _unfilter(line, prev, filter_type, channels)
        prev = line
        if channels == 1:
            for x in range(width):
                g = line[x]
                o = (y * width + x) * 3
                out[o : o + 3] = bytes((g, g, g))
        elif channels == 2:
            for x in range(width):
                g, a = line[x * 2], line[x * 2 + 1]
                o = (y * width + x) * 3
                out[o : o + 3] = bytes((g, g, g))
                if alpha is not None:
                    alpha[y * width + x] = a
        elif channels == 3:
            out[y * stride : y * stride + stride] = line
        else:  # channels == 4
            for x in range(width):
                r, g, b, a = line[x * 4 : x * 4 + 4]
                o = (y * width + x) * 3
                out[o : o + 3] = bytes((r, g, b))
                if alpha is not None:
                    alpha[y * width + x] = a
    return DecodedImage(
        width=width, height=height, pixels=bytes(out),
        alpha=bytes(alpha) if alpha is not None else None,
    )


def _unfilter(
    line: bytearray, prev: bytearray, filter_type: int, bpp: int
) -> None:
    """Apply PNG scanline filters in place."""
    if filter_type == 0:
        return
    if filter_type == 1:  # Sub
        for i in range(bpp, len(line)):
            line[i] = (line[i] + line[i - bpp]) & 0xFF
    elif filter_type == 2:  # Up
        for i in range(len(line)):
            line[i] = (line[i] + prev[i]) & 0xFF
    elif filter_type == 3:  # Average
        for i in range(len(line)):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
    elif filter_type == 4:  # Paeth
        for i in range(len(line)):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            line[i] = (line[i] + pred) & 0xFF
    # Unknown filter types leave the line as-is (tolerant).


def is_jpeg(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff"


def jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    """Return (width, height) for a JPEG stream, or ``None``."""
    pos = 2
    while pos + 9 < len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        pos += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        length = struct.unpack(">H", data[pos : pos + 2])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height, width = struct.unpack(">HH", data[pos + 3 : pos + 7])
            return width, height
        pos += length
    return None
