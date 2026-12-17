# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Minimal PDF writer (M6).

Hand-rolled PDF 1.4 output: catalog/pages/page objects, content
streams, base-14 font resources, and image XObjects (JPEG passthrough,
PNG decoded to Flate). Coordinates inside ``_Page`` helpers are
PDF-native (origin bottom-left); callers convert from top-left layout
space via ``y_pdf = height - y_top``.
"""

from __future__ import annotations

import hashlib
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

from udr_core.renderers.pdf.fonts import (
    FontTable,
    PdfFont,
    escape_pdf_text,
)
from udr_core.urls import is_safe_link


@dataclass
class _Image:
    """An image XObject payload ready for serialization."""

    name: str
    width: int
    height: int
    color_space: str  # "/DeviceRGB" or "/DeviceGray"
    bits: int
    payload: bytes
    filter_name: str  # "/DCTDecode" or "/FlateDecode"
    smask: bytes | None = None  # grayscale alpha sample data (Flate)


@dataclass
class _Page:
    width: float
    height: float
    ops: list[str] = field(default_factory=list)
    images: dict[str, _Image] = field(default_factory=dict)
    # (x0, y0, x1, y1, uri) link rects in top-left layout coordinates.
    links: list[tuple[float, float, float, float, str]] = field(
        default_factory=list
    )

    # -- content helpers -------------------------------------------------

    def text(
        self,
        x: float,
        y_baseline_top: float,
        text: str,
        font: PdfFont,
        size: float,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> None:
        """Draw ``text`` with its baseline ``y_baseline_top`` below the
        top edge (top-left layout coordinates)."""
        if not text:
            return
        y = self.height - y_baseline_top
        self.ops.append(
            f"BT {_n(size)} {_n(color[0])} {_n(color[1])} {_n(color[2])} rg "
            f"{font.resource_name} Tf 1 0 0 1 {_n(x)} {_n(y)} Tm "
            f"{font.pdf_token(text)} Tj ET"
        )

    def fill_rect(
        self,
        x: float,
        y_top: float,
        w: float,
        h: float,
        color: tuple[float, float, float],
    ) -> None:
        """Fill a rectangle given in top-left coordinates."""
        y = self.height - y_top - h
        self.ops.append(
            f"{_n(color[0])} {_n(color[1])} {_n(color[2])} rg "
            f"{_n(x)} {_n(y)} {_n(w)} {_n(h)} re f"
        )

    def stroke_rect(
        self,
        x: float,
        y_top: float,
        w: float,
        h: float,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
        width: float = 0.5,
    ) -> None:
        y = self.height - y_top - h
        self.ops.append(
            f"{_n(width)} w {_n(color[0])} {_n(color[1])} {_n(color[2])} RG "
            f"{_n(x)} {_n(y)} {_n(w)} {_n(h)} re S"
        )

    def line(
        self,
        x1: float,
        y1_top: float,
        x2: float,
        y2_top: float,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
        width: float = 0.5,
    ) -> None:
        """Stroke a line between two top-left-space points."""
        y1 = self.height - y1_top
        y2 = self.height - y2_top
        self.ops.append(
            f"{_n(width)} w {_n(color[0])} {_n(color[1])} {_n(color[2])} RG "
            f"{_n(x1)} {_n(y1)} m {_n(x2)} {_n(y2)} l S"
        )

    def link(
        self,
        x0: float,
        y0_top: float,
        x1: float,
        y1_top: float,
        uri: str,
    ) -> None:
        """Register a URI link annotation over a top-left-space rect."""
        if (
            uri
            and is_safe_link(uri)
            and x1 > x0
            and y1_top > y0_top
        ):
            self.links.append((x0, y0_top, x1, y1_top, uri))

    def image(
        self, image: _Image, x: float, y_top: float, w: float, h: float
    ) -> None:
        """Draw ``image`` scaled into the top-left-space rect."""
        y = self.height - y_top - h
        self.ops.append(
            f"q {_n(w)} 0 0 {_n(h)} {_n(x)} {_n(y)} cm "
            f"{image.name} Do Q"
        )


def _n(value: float) -> str:
    """Format a PDF number compactly."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text if text not in {"", "-0"} else "0"


class PDFWriter:
    """Accumulate pages and serialize a complete PDF document."""

    def __init__(self) -> None:
        self._pages: list[_Page] = []
        self._images: dict[bytes, _Image] = {}
        self._image_counter = 0
        self.title: str | None = None

    def add_page(self, width: float, height: float) -> _Page:
        page = _Page(width=width, height=height)
        self._pages.append(page)
        return page

    def add_image(
        self,
        page: _Page,
        *,
        width: int,
        height: int,
        pixels: bytes | None = None,
        color_space: str = "/DeviceRGB",
        jpeg: bytes | None = None,
    ) -> _Image | None:
        """Register an image XObject; returns ``None`` on bad input."""
        if jpeg is not None:
            key = hashlib.sha256(jpeg).digest()
            image = self._images.get(key)
            if image is None:
                self._image_counter += 1
                name = f"/Im{self._image_counter}"
                image = _Image(
                    name=name,
                    width=width,
                    height=height,
                    color_space=color_space,
                    bits=8,
                    payload=jpeg,
                    filter_name="/DCTDecode",
                )
                self._images[key] = image
            page.images[name] = image
            return image
        if pixels is not None:
            key = hashlib.sha256(pixels + width.to_bytes(4, "big")
                                 + height.to_bytes(4, "big")).digest()
            image = self._images.get(key)
            if image is None:
                self._image_counter += 1
                name = f"/Im{self._image_counter}"
                image = _Image(
                    name=name,
                    width=width,
                    height=height,
                    color_space=color_space,
                    bits=8,
                    payload=zlib.compress(pixels, 6),
                    filter_name="/FlateDecode",
                )
                self._images[key] = image
            page.images[name] = image
            return image
        return None

    def add_image_smask(
        self, image: _Image, alpha: bytes, width: int, height: int
    ) -> None:
        """Attach an 8-bit grayscale ``/SMask`` to ``image``."""
        image.smask = zlib.compress(alpha, 6)

    def build(
        self, fonts: FontTable, *, producer: str = "udr-core"
    ) -> bytes:
        """Serialize all pages to PDF bytes.

        Object ids are assigned deterministically: 1 = catalog,
        2 = pages tree, then fonts, images, content streams, page
        objects, info — matching the order bodies are registered.
        """
        bodies: dict[int, bytes] = {}
        next_id = 1

        def reserve() -> int:
            nonlocal next_id
            next_id += 1
            return next_id - 1

        catalog_id = reserve()
        pages_id = reserve()
        assert catalog_id == 1 and pages_id == 2

        font_refs: dict[str, int] = {}
        for font in fonts.fonts():
            font_refs[font.resource_name] = reserve()
            font_id = font_refs[font.resource_name]
            if font.embedded is None:
                bodies[font_id] = (
                    f"<< /Type /Font /Subtype /Type1 "
                    f"/BaseFont /{font.base_font} "
                    f"/Encoding /WinAnsiEncoding >>".encode()
                )
                continue
            self._write_embedded_font(bodies, reserve, font, font_id)

        image_refs: dict[str, int] = {}
        for image in self._images.values():
            extra = ""
            if image.smask is not None:
                smask_id = reserve()
                bodies[smask_id] = (
                    b"<< /Type /XObject /Subtype /Image "
                    + f"/Width {image.width} /Height {image.height} "
                    .encode()
                    + b"/ColorSpace /DeviceGray /BitsPerComponent 8 "
                    + b"/Filter /FlateDecode /Length "
                    + str(len(image.smask)).encode()
                    + b" >>\nstream\n" + image.smask + b"\nendstream"
                )
                extra = f" /SMask {smask_id} 0 R"
            image_refs[image.name] = reserve()
            bodies[image_refs[image.name]] = (
                f"<< /Type /XObject /Subtype /Image "
                f"/Width {image.width} /Height {image.height} "
                f"/ColorSpace {image.color_space} "
                f"/BitsPerComponent {image.bits} "
                f"/Filter {image.filter_name} /Length {len(image.payload)}"
                f"{extra} >>\nstream\n".encode()
                + image.payload
                + b"\nendstream"
            )

        font_dict = " ".join(
            f"{name} {font_refs[name]} 0 R"
            for name in sorted(font_refs)
        )
        page_ids: list[int] = []
        for page in self._pages:
            stream = "\n".join(page.ops).encode("latin-1", "replace")
            content_id = reserve()
            bodies[content_id] = (
                b"<< /Length " + str(len(stream)).encode()
                + b" >>\nstream\n" + stream + b"\nendstream"
            )
            xobjects = " ".join(
                f"{name} {image_refs[image.name]} 0 R"
                for name, image in sorted(page.images.items())
            )
            annot_refs: list[int] = []
            for lx0, ly0, lx1, ly1, uri in page.links:
                # Stored top-left; PDF rects are bottom-left.
                rect = (
                    f"{_n(lx0)} {_n(page.height - ly1)} "
                    f"{_n(lx1)} {_n(page.height - ly0)}"
                )
                annot_id = reserve()
                bodies[annot_id] = (
                    f"<< /Type /Annot /Subtype /Link /Rect [{rect}] "
                    f"/Border [0 0 0] "
                    f"/A << /S /URI /URI ({escape_pdf_text(uri)}) >> >>"
                ).encode()
                annot_refs.append(annot_id)
            resources = f"<< /Font << {font_dict} >>"
            if xobjects:
                resources += f" /XObject << {xobjects} >>"
            resources += " >>"
            annots = (
                f" /Annots [{' '.join(f'{i} 0 R' for i in annot_refs)}]"
                if annot_refs
                else ""
            )
            page_id = reserve()
            bodies[page_id] = (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 {_n(page.width)} {_n(page.height)}] "
                f"/Resources {resources} /Contents {content_id} 0 R{annots} >>"
            ).encode()
            page_ids.append(page_id)

        bodies[pages_id] = (
            f"<< /Type /Pages /Kids "
            f"[{' '.join(f'{i} 0 R' for i in page_ids)}] "
            f"/Count {len(page_ids)} >>"
        ).encode()
        bodies[catalog_id] = (
            f"<< /Type /Catalog /Pages {pages_id} 0 R >>"
        ).encode()
        info_bits = f"/Producer ({producer})"
        if self.title:
            info_bits += f" /Title ({escape_pdf_text(self.title)})"
        info_id = reserve()
        bodies[info_id] = f"<< {info_bits} >>".encode()

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: dict[int, int] = {}
        for obj_id in sorted(bodies):
            offsets[obj_id] = len(out)
            out += f"{obj_id} 0 obj\n".encode() + bodies[obj_id] + b"\nendobj\n"
        xref_pos = len(out)
        size = next_id
        out += f"xref\n0 {size}\n".encode()
        out += b"0000000000 65535 f \n"
        for obj_id in range(1, size):
            offset = offsets.get(obj_id)
            if offset is None:
                out += b"0000000000 65535 f \n"
            else:
                out += f"{offset:010d} 00000 n \n".encode()
        out += (
            f"trailer\n<< /Size {size} /Root {catalog_id} 0 R "
            f"/Info {info_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode()
        return bytes(out)

    @staticmethod
    def _write_embedded_font(
        bodies: dict[int, bytes],
        reserve: Callable[[], int],
        font: PdfFont,
        font_id: int,
    ) -> None:
        """Emit the Type0 + CIDFont + descriptor + fontfile + ToUnicode.

        The whole TTF program is embedded unsubsetted; CIDs are glyph
        ids (``/CIDToGIDMap /Identity``) and ``/W``/``/ToUnicode`` cover
        only the glyphs actually drawn.
        """
        embedded = font.embedded
        assert embedded is not None
        cid_id = reserve()
        descriptor_id = reserve()
        fontfile_id = reserve()
        tounicode_id = reserve()
        base = font.base_font
        bodies[font_id] = (
            f"<< /Type /Font /Subtype /Type0 /BaseFont /{base} "
            f"/Encoding /Identity-H "
            f"/DescendantFonts [{cid_id} 0 R] "
            f"/ToUnicode {tounicode_id} 0 R >>"
        ).encode()
        widths = font.widths_entry()
        bodies[cid_id] = (
            f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{base} "
            f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) "
            f"/Supplement 0 >> "
            f"/FontDescriptor {descriptor_id} 0 R /DW 1000 "
            f"/CIDToGIDMap /Identity"
            + (f" /W [{widths}]" if widths else "")
            + " >>"
        ).encode()

        def scaled(value: int) -> int:
            return round(value * 1000 / embedded.units_per_em)

        x_min, y_min, x_max, y_max = embedded.bbox
        bodies[descriptor_id] = (
            f"<< /Type /FontDescriptor /FontName /{base} /Flags 4 "
            f"/FontBBox [{scaled(x_min)} {scaled(y_min)} "
            f"{scaled(x_max)} {scaled(y_max)}] "
            f"/ItalicAngle 0 /Ascent {scaled(embedded.ascent)} "
            f"/Descent {scaled(embedded.descent)} "
            f"/CapHeight {scaled(embedded.ascent)} /StemV 80 "
            f"/FontFile2 {fontfile_id} 0 R >>"
        ).encode()
        payload = embedded.data
        bodies[fontfile_id] = (
            b"<< /Length " + str(len(payload)).encode()
            + b" /Length1 " + str(len(payload)).encode()
            + b" >>\nstream\n" + payload + b"\nendstream"
        )
        cmap = font.tounicode_cmap()
        bodies[tounicode_id] = (
            b"<< /Length " + str(len(cmap)).encode()
            + b" >>\nstream\n" + cmap + b"endstream"
        )
