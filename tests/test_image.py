# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.7 image parser."""

from __future__ import annotations

import base64
import io
import struct
from pathlib import Path

import pytest

from udr_core.models.assets import Asset
from udr_core.models.elements import PictureItem
from udr_core.parsers.base import ParserContext
from udr_core.parsers.image import ImageOptions, ImageParser
from udr_core.parsers.registry import ParserRegistry

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _jpeg(width: int, height: int, orientation: int | None = None) -> bytes:
    """Minimal JPEG: SOI + optional EXIF APP1 + SOF0 + EOI."""
    out = bytearray(b"\xff\xd8")
    if orientation is not None:
        # TIFF header (little-endian), IFD0 with tag 0x0112.
        tiff = bytearray(b"II\x2a\x00")
        tiff += struct.pack("<I", 8)  # IFD0 offset
        tiff += struct.pack("<H", 1)  # entry count
        tiff += struct.pack("<HHI", 0x0112, 3, 1)
        tiff += struct.pack("<H", orientation) + b"\x00\x00"
        tiff += struct.pack("<I", 0)  # next IFD
        exif = b"Exif\x00\x00" + bytes(tiff)
        out += b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif
    sof = (
        b"\xff\xc0"
        + struct.pack(">H", 17)
        + bytes([8])
        + struct.pack(">HH", height, width)
        + bytes([3])
        + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    )
    out += sof + b"\xff\xd9"
    return bytes(out)


def _gif(width: int, height: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00" * 32


def _bmp(width: int, height: int) -> bytes:
    header = bytearray(54)
    header[0:2] = b"BM"
    struct.pack_into("<I", header, 2, 54 + 4)
    struct.pack_into("<I", header, 10, 54)
    struct.pack_into("<I", header, 14, 40)  # DIB header size
    struct.pack_into("<i", header, 18, width)
    struct.pack_into("<i", header, 22, height)
    struct.pack_into("<H", header, 26, 1)
    struct.pack_into("<H", header, 28, 24)
    return bytes(header) + b"\x00" * 4


def _webp_vp8x(width: int, height: int) -> bytes:
    # width-1 / height-1 as 24-bit LE.
    w = (width - 1).to_bytes(3, "little")
    h = (height - 1).to_bytes(3, "little")
    return (
        b"RIFF"
        + struct.pack("<I", 20)
        + b"WEBP"
        + b"VP8X"
        + struct.pack("<I", 10)
        + b"\x00" * 4
        + w
        + h
    )


def _tiff(width: int, height: int) -> bytes:
    out = bytearray(b"II\x2a\x00")
    out += struct.pack("<I", 8)
    out += struct.pack("<H", 2)
    out += struct.pack("<HHI", 256, 4, 1) + struct.pack("<I", width)
    out += struct.pack("<HHI", 257, 4, 1) + struct.pack("<I", height)
    out += struct.pack("<I", 0)
    return bytes(out)


def parse_image(
    data: bytes,
    *,
    name: str = "pic.png",
    media_type: str | None = None,
    assets_dir: Path | None = None,
):
    parser = ImageParser()
    context = ParserContext(
        source_name=name,
        media_type=media_type,
        assets_dir=assets_dir,
    )
    return parser.parse(
        io.BytesIO(data),
        options=ImageOptions(),
        context=context,
    )


class TestSniffing:
    @pytest.mark.parametrize(
        "data,name,media,w,h",
        [
            (PNG_BYTES, "a.png", "image/png", 1, 1),
            (_jpeg(640, 480), "a.jpg", "image/jpeg", 640, 480),
            (_gif(320, 200), "a.gif", "image/gif", 320, 200),
            (_bmp(100, 50), "a.bmp", "image/bmp", 100, 50),
            (_webp_vp8x(800, 600), "a.webp", "image/webp", 800, 600),
            (_tiff(1024, 768), "a.tif", "image/tiff", 1024, 768),
        ],
    )
    def test_dimensions(
        self, data: bytes, name: str, media: str, w: int, h: int
    ) -> None:
        doc = parse_image(data, name=name)
        assert doc.metadata["media_type"] == media
        assert doc.metadata["width"] == w
        assert doc.metadata["height"] == h
        assert doc.metadata["format"] != "unknown"

    def test_exif_orientation(self) -> None:
        doc = parse_image(_jpeg(100, 50, orientation=6), name="rot.jpg")
        assert doc.metadata["exif_orientation"] == 6

    def test_no_exif(self) -> None:
        doc = parse_image(_jpeg(100, 50), name="plain.jpg")
        assert "exif_orientation" not in doc.metadata

    def test_unrecognized_image_warns(self) -> None:
        doc = parse_image(b"definitely not an image!!", name="x.png")
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "unrecognized-image" for w in warnings)
        # Still produces a usable asset + picture.
        assert doc.assets and doc.items

    def test_truncated_header(self) -> None:
        doc = parse_image(b"\x89PNG\r\n\x1a\nshort", name="t.png")
        assert doc.assets  # asset exists even without dimensions


class TestDocumentShape:
    def test_picture_item_and_asset(self) -> None:
        doc = parse_image(PNG_BYTES, name="photo.png")
        assert len(doc.items) == 1
        picture = doc.items[0]
        assert isinstance(picture, PictureItem)
        assert doc.body == [picture.id]
        asset = doc.assets[0]
        assert isinstance(asset, Asset)
        assert asset.id == picture.asset_id
        assert asset.media_type == "image/png"
        assert asset.sha256 and len(asset.sha256) == 64
        assert asset.byte_size == len(PNG_BYTES)
        assert asset.width == 1 and asset.height == 1
        assert picture.provenance[0].extraction_method == "image"

    def test_title_is_filename_stem(self) -> None:
        doc = parse_image(PNG_BYTES, name="My Photo.PNG")
        assert doc.title == "My Photo"

    def test_assets_dir_writes_file(self, tmp_path: Path) -> None:
        doc = parse_image(PNG_BYTES, name="p.png", assets_dir=tmp_path)
        written = list(tmp_path.iterdir())
        assert written and written[0].read_bytes() == PNG_BYTES
        assert doc.assets[0].uri == str(written[0])

    def test_data_uri_without_assets_dir(self) -> None:
        doc = parse_image(PNG_BYTES, name="p.png")
        assert doc.assets[0].uri.startswith("data:image/png;base64,")

    def test_media_type_from_context(self) -> None:
        doc = parse_image(b"\x00" * 32, name="blob.bin",
                          media_type="image/png")
        assert doc.assets[0].media_type == "image/png"

    def test_deterministic(self) -> None:
        first = parse_image(PNG_BYTES, name="d.png")
        second = parse_image(PNG_BYTES, name="d.png")
        assert first.metadata == second.metadata
        assert [a.sha256 for a in first.assets] == [
            a.sha256 for a in second.assets
        ]


class TestRegistry:
    def test_select_by_extension(self) -> None:
        parser = ParserRegistry.builtin().select(source_name="x.png")
        assert parser.metadata.name == "image"

    def test_select_by_media_type(self) -> None:
        parser = ParserRegistry.builtin().select(
            source_name="blob", media_type="image/webp"
        )
        assert parser.metadata.name == "image"

    def test_registry_parse_end_to_end(self) -> None:
        registry = ParserRegistry.builtin()
        doc = registry.parse(
            io.BytesIO(PNG_BYTES), source_name="via-registry.jpg"
        )
        assert doc.metadata["parser"] == "image"
