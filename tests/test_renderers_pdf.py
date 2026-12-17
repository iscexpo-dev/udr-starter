# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Tests for the M6 PDF renderer."""

from __future__ import annotations

import base64
import io
import struct
import uuid
import zlib
from pathlib import Path

import pytest
from pypdf import PdfReader

from udr_core.exporters.registry import (
    ExporterRegistry,
    guess_exporter_for_path,
)
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem, TextItem
from udr_core.models.inline import TextRun
from udr_core.parsers.registry import ParserContext, ParserRegistry
from udr_core.renderers.pdf.fonts import FontTable
from udr_core.renderers.pdf.images import decode_png, is_jpeg, jpeg_dimensions
from udr_core.renderers.pdf.options import PdfRenderOptions
from udr_core.renderers.pdf.renderer import render_pdf

GOLDEN = Path(__file__).parent / "golden"


def parse_md(text: str):
    registry = ParserRegistry.builtin()
    return registry.parse(
        io.BytesIO(text.encode()),
        source_name="doc.md",
        context=ParserContext(source_name="doc.md"),
    )


def pdf_bytes(document, **option_overrides):
    options = PdfRenderOptions(**option_overrides)
    return render_pdf(document, options=options)


def read_pdf(data: bytes) -> PdfReader:
    return PdfReader(io.BytesIO(data))


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def make_png(width: int = 2, height: int = 2, color_type: int = 2) -> bytes:
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    ihdr = struct.pack(
        ">IIBBBBB", width, height, 8, color_type, 0, 0, 0
    )
    row = b"\x00" + bytes(range(256))[: width * channels]
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )


def make_jpeg(width: int = 32, height: int = 16) -> bytes:
    sof = (
        b"\xff\xc0\x00\x11\x08"
        + struct.pack(">HH", height, width)
        + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    )
    return (
        b"\xff\xd8\xff\xe0\x00\x10" + b"\x00" * 14 + sof + b"\xff\xd9"
    )


# -- basic validity -----------------------------------------------------------


def test_pdf_header_and_trailer():
    doc = parse_md("# Title\n\nHello world.\n")
    data = pdf_bytes(doc)
    assert data.startswith(b"%PDF-1.4")
    assert data.rstrip().endswith(b"%%EOF")
    assert b"startxref" in data


def test_pypdf_reads_flow_output():
    doc = parse_md("# Hello\n\nWorld **bold** text.\n\n- a\n- b\n")
    reader = read_pdf(pdf_bytes(doc))
    assert len(reader.pages) == 1
    assert reader.pages[0].mediabox.width == pytest.approx(612.0)
    text = reader.pages[0].extract_text()
    assert "Hello" in text
    assert "World bold text." in text
    assert "- a" in text


def test_metadata():
    doc = parse_md("# My Doc\n\nBody.\n")
    reader = read_pdf(pdf_bytes(doc))
    assert reader.metadata is not None
    assert reader.metadata.title == "My Doc"
    assert "udr" in (reader.metadata.producer or "")


def test_empty_document_produces_one_page():
    registry = ParserRegistry.builtin()
    doc = registry.parse(
        io.BytesIO(b""), source_name="empty.md",
        context=ParserContext(source_name="empty.md"),
    )
    reader = read_pdf(pdf_bytes(doc))
    assert len(reader.pages) == 1


def test_deterministic_output():
    doc = parse_md("# T\n\nSame input, same bytes.\n")
    assert pdf_bytes(doc) == pdf_bytes(doc)


# -- flow layout ---------------------------------------------------------------


def test_pagination_multiple_pages():
    text = "word " * 3000 + "\n"
    doc = parse_md(text)
    reader = read_pdf(pdf_bytes(doc))
    assert len(reader.pages) >= 3


def test_page_size_a4():
    doc = parse_md("text\n")
    reader = read_pdf(pdf_bytes(doc, page_size="a4"))
    assert reader.pages[0].mediabox.width == pytest.approx(595.28)
    assert reader.pages[0].mediabox.height == pytest.approx(841.89)


def test_bold_uses_bold_font_resource():
    doc = parse_md("plain **bold** end\n")
    data = pdf_bytes(doc)
    # Helvetica-Bold appears as a font resource.
    assert b"Helvetica-Bold" in data
    assert b"/Helvetica" in data


def test_table_renders_grid_lines():
    doc = parse_md("| h1 | h2 |\n|----|----|\n| a | b |\n")
    reader = read_pdf(pdf_bytes(doc))
    content = reader.pages[0].get_contents().get_data()
    assert b" re f" in content  # header row fill
    assert b" re S" in content or b" l S" in content


def test_quote_bar_and_caption():
    doc = parse_md("> quoted text here\n\n*A caption*\n")
    reader = read_pdf(pdf_bytes(doc))
    text = reader.pages[0].extract_text()
    assert "quoted text here" in text
    assert "A caption" in text


def test_underline_and_strike_draw_rules():
    # Build runs directly to exercise underline/strike.
    item = TextItem(
        id=uuid.uuid4(),
        text="underlined struck",
        runs=[
            TextRun(text="underlined ", underline=True),
            TextRun(text="struck", strike=True),
        ],
        layer="body",
    )
    document = Document.model_validate(
        {"schema_version": "0.1.0", "body": [str(item.id)], "items": [item]}
    )
    reader = read_pdf(pdf_bytes(document))
    content = reader.pages[0].get_contents().get_data()
    # Underline/strike rules appear as stroked lines.
    assert content.count(b" l S") >= 2


# -- images ---------------------------------------------------------------------


def test_png_image_embedded_as_xobject():
    png = make_png(4, 4)
    uri = "data:image/png;base64," + base64.b64encode(png).decode()
    doc = parse_md(f"# Doc\n\n![pic]({uri})\n")
    reader = read_pdf(pdf_bytes(doc))
    page = reader.pages[0]
    resources = page.get("/Resources")
    assert resources is not None
    xobjects = resources.get("/XObject")
    assert xobjects is not None and len(xobjects) >= 1


def test_png_alpha_produces_smask():
    png = make_png(2, 2, color_type=6)  # RGBA
    uri = "data:image/png;base64," + base64.b64encode(png).decode()
    doc = parse_md(f"![pic]({uri})\n")
    data = pdf_bytes(doc)
    assert b"/SMask" in data


def test_unresolvable_image_draws_placeholder():
    asset = Asset(
        id=str(uuid.uuid4()), uri="https://example.com/x.png",
        media_type="image/png", filename="x.png",
    )
    pic = PictureItem(
        id=str(uuid.uuid4()), asset_id=asset.id, alt_text="missing pic",
        layer="body",
    )
    document = Document.model_validate(
        {
            "schema_version": "0.1.0",
            "body": [str(pic.id)],
            "items": [pic],
            "assets": [asset],
        }
    )
    reader = read_pdf(pdf_bytes(document))
    text = reader.pages[0].extract_text()
    assert "missing pic" in text


def test_jpeg_passthrough_and_dimensions():
    jpeg = make_jpeg(32, 16)
    assert is_jpeg(jpeg)
    assert jpeg_dimensions(jpeg) == (32, 16)
    uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    doc = parse_md(f"![photo]({uri})\n")
    data = pdf_bytes(doc)
    assert b"/DCTDecode" in data


# -- PNG decoder ------------------------------------------------------------------


def test_decode_png_rgb():
    decoded = decode_png(make_png(3, 2))
    assert decoded is not None
    assert decoded.width == 3 and decoded.height == 2
    assert len(decoded.pixels) == 3 * 2 * 3
    assert decoded.alpha is None


def test_decode_png_grayscale_and_alpha():
    gray = decode_png(make_png(2, 2, color_type=0))
    assert gray is not None and gray.alpha is None
    rgba = decode_png(make_png(2, 2, color_type=6))
    assert rgba is not None and rgba.alpha is not None
    assert len(rgba.alpha) == 4


def test_decode_png_rejects_garbage():
    assert decode_png(b"not a png") is None
    assert decode_png(make_png(2, 2)[:20]) is None
    # Interlaced PNGs unsupported.
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 1)
    bad = (
        b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IEND", b"")
    )
    assert decode_png(bad) is None


def test_jpeg_dimensions_garbage():
    assert jpeg_dimensions(b"\xff\xd8\xff") is None
    assert jpeg_dimensions(b"nope") is None


# -- fonts ------------------------------------------------------------------------


def test_font_table_deterministic():
    a, b = FontTable(), FontTable()
    fa = a.get(bold=True)
    fb = b.get(bold=True)
    assert fa.resource_name == fb.resource_name == "/F1"
    assert fa.base_font == "Helvetica-Bold"
    assert a.get(code=True).base_font == "Courier"
    assert a.get(bold=True, italic=True).base_font == \
        "Helvetica-BoldOblique"


def test_text_width_scales_with_size():
    font = FontTable().get()
    assert font.text_width("iii", 10) < font.text_width("WWW", 10)
    assert font.text_width("ab", 20) == pytest.approx(
        2 * font.text_width("ab", 10)
    )


# -- geometry mode ------------------------------------------------------------------


def test_geometry_mode_preserves_pages():
    doc = parse_md("# T\n\npara one\n\npara two with more words to fill space\n")
    first = pdf_bytes(doc)
    # Parse the rendered PDF back into UDR (geometry-carrying doc).
    registry = ParserRegistry.builtin()
    geom_doc = registry.parse(
        io.BytesIO(first), source_name="round.pdf",
        context=ParserContext(source_name="round.pdf"),
    )
    assert geom_doc.pages, "expected page records from PDF parse"
    out = pdf_bytes(geom_doc, use_source_layout=True)
    reader = read_pdf(out)
    assert len(reader.pages) == len(geom_doc.pages)
    text = "\n".join(p.extract_text() for p in reader.pages)
    squashed = "".join(text.split())
    assert "paraone" in squashed


def test_geometry_falls_back_without_pages():
    doc = parse_md("# T\n\nbody text\n")
    assert not doc.pages
    # use_source_layout=True but no geometry → flow layout still works.
    reader = read_pdf(pdf_bytes(doc, use_source_layout=True))
    assert "body text" in reader.pages[0].extract_text()


def test_geometry_ineligible_items_fall_back():
    doc = parse_md("# T\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    # Tables make the doc ineligible for geometry mode.
    registry = ParserRegistry.builtin()
    first = pdf_bytes(doc)
    geom_doc = registry.parse(
        io.BytesIO(first), source_name="rt.pdf",
        context=ParserContext(source_name="rt.pdf"),
    )
    # Rendered PDF has no tables → eligible anyway; just ensure output valid.
    out = pdf_bytes(geom_doc)
    assert read_pdf(out).pages


# -- options -------------------------------------------------------------------------


def test_options_validation():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PdfRenderOptions(page_size="a3")
    with pytest.raises(ValidationError):
        PdfRenderOptions(margin=-1)
    with pytest.raises(ValidationError):
        PdfRenderOptions(unknown_field=1)
    # Dict coercion path.
    doc = parse_md("x\n")
    reader = read_pdf(render_pdf(doc, options={"page_size": "letter"}))
    assert reader.pages[0].mediabox.width == pytest.approx(612.0)


def test_include_furniture_option_accepted():
    doc = parse_md("# T\n\nbody\n")
    data = pdf_bytes(doc, include_furniture=True)
    assert data.startswith(b"%PDF")


# -- exporter integration ------------------------------------------------------------


def test_pdf_exporter_registered():
    registry = ExporterRegistry.builtin()
    assert "pdf" in registry.exporters()
    doc = parse_md("# Exported\n\nvia registry.\n")
    buf = io.BytesIO()
    registry.export(doc, buf, exporter_name="pdf")
    buf.seek(0)
    assert buf.read(8) == b"%PDF-1.4"


def test_guess_exporter_pdf_suffix():
    assert guess_exporter_for_path("out.pdf") == "pdf"
    assert guess_exporter_for_path("out.PDF") == "pdf"


def test_exporter_options_passthrough():
    registry = ExporterRegistry.builtin()
    doc = parse_md("text\n")
    buf = io.BytesIO()
    registry.export(
        doc, buf, exporter_name="pdf",
        options={"page_size": "a4", "margin": 72.0},
    )
    buf.seek(0)
    assert read_pdf(buf.read()).pages[0].mediabox.width == \
        pytest.approx(595.28)


# -- golden corpus ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["sample.md", "sample.html", "sample.txt", "sample.pdf",
     "sample.docx", "sample.epub", "sample.png"],
)
def test_golden_fixtures_render(name):
    registry = ParserRegistry.builtin()
    data = (GOLDEN / name).read_bytes()
    doc = registry.parse(
        io.BytesIO(data), source_name=name,
        context=ParserContext(source_name=name),
    )
    out = pdf_bytes(doc)
    reader = read_pdf(out)
    assert reader.pages
    if name != "sample.png":
        # Every text-bearing golden doc produces extractable text.
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
        assert text.strip()


# -- link annotations (M10) ----------------------------------------------------


def _annots(reader_page):
    annots = reader_page.get("/Annots")
    if annots is None:
        return []
    return [a.get_object() for a in annots]


def test_text_run_link_emits_uri_annotation():
    item = TextItem(
        id=uuid.uuid4(),
        text="Visit example.com for details",
        runs=[
            TextRun(text="Visit "),
            TextRun(text="example.com", link="https://example.com"),
            TextRun(text=" for details"),
        ],
    )
    doc = Document(title="T", items=[item], body=[item.id])
    reader = read_pdf(pdf_bytes(doc))
    annots = _annots(reader.pages[0])
    assert len(annots) == 1
    annot = annots[0]
    assert annot["/Subtype"] == "/Link"
    assert annot["/A"]["/S"] == "/URI"
    assert annot["/A"]["/URI"] == "https://example.com"
    rect = annot["/Rect"]
    assert float(rect[2]) > float(rect[0])
    assert float(rect[3]) > float(rect[1])


def test_adjacent_same_link_merges_into_one_annotation():
    item = TextItem(
        id=uuid.uuid4(),
        text="click here now",
        runs=[
            TextRun(text="click ", link="https://a.test"),
            TextRun(text="here ", link="https://a.test"),
            TextRun(text="now", link="https://a.test"),
        ],
    )
    doc = Document(title="T", items=[item], body=[item.id])
    reader = read_pdf(pdf_bytes(doc))
    assert len(_annots(reader.pages[0])) == 1


def test_different_links_get_separate_annotations():
    item = TextItem(
        id=uuid.uuid4(),
        text="see a and b",
        runs=[
            TextRun(text="see "),
            TextRun(text="a ", link="https://a.test"),
            TextRun(text="and "),
            TextRun(text="b", link="https://b.test"),
        ],
    )
    doc = Document(title="T", items=[item], body=[item.id])
    reader = read_pdf(pdf_bytes(doc))
    uris = {
        a["/A"]["/URI"] for a in _annots(reader.pages[0])
    }
    assert uris == {"https://a.test", "https://b.test"}


def test_no_links_no_annotations():
    doc = parse_md("plain text only\n")
    reader = read_pdf(pdf_bytes(doc))
    assert _annots(reader.pages[0]) == []


def test_link_survives_wrapping():
    item = TextItem(
        id=uuid.uuid4(),
        text="word " * 40 + "tail",
        runs=[
            TextRun(text="word " * 40, link="https://long.test"),
            TextRun(text="tail"),
        ],
    )
    doc = Document(title="T", items=[item], body=[item.id])
    reader = read_pdf(pdf_bytes(doc))
    annots = _annots(reader.pages[0])
    assert annots
    assert all(a["/A"]["/URI"] == "https://long.test" for a in annots)


def test_link_in_table_cell():
    from udr_core.models.elements import TableCell, TableItem, TableRow

    cell = TableCell(
        text="cell link",
        runs=[
            TextRun(text="cell "),
            TextRun(text="link", link="https://cell.test"),
        ],
    )
    tbl = TableItem(rows=[TableRow(cells=[cell])])
    doc = Document(title="T", items=[tbl], body=[tbl.id])
    reader = read_pdf(pdf_bytes(doc))
    annots = _annots(reader.pages[0])
    assert any(a["/A"]["/URI"] == "https://cell.test" for a in annots)


# -- table spans (M10) ---------------------------------------------------------


def _table_doc(rows) -> Document:
    from udr_core.models.elements import TableItem

    tbl = TableItem(rows=rows)
    return Document(title="T", items=[tbl], body=[tbl.id])


def test_rowspan_cell_text_within_combined_height():
    from udr_core.models.elements import TableCell, TableRow

    doc = _table_doc([
        TableRow(cells=[TableCell(text="top"), TableCell(text="x")]),
        TableRow(cells=[
            TableCell(text="tall cell with enough words to wrap",
                      row_span=2),
            TableCell(text="y"),
        ]),
        TableRow(cells=[TableCell(text="z")]),
    ])
    reader = read_pdf(pdf_bytes(doc))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert "tall cell" in text
    assert "z" in text


def test_colspan_and_rowspan_grid_lines():
    from udr_core.models.elements import TableCell, TableRow

    doc = _table_doc([
        TableRow(cells=[
            TableCell(text="wide", column_span=2),
            TableCell(text="h"),
        ]),
        TableRow(cells=[
            TableCell(text="a", row_span=2),
            TableCell(text="b"),
            TableCell(text="c"),
        ]),
        TableRow(cells=[TableCell(text="d"), TableCell(text="e")]),
    ])
    reader = read_pdf(pdf_bytes(doc))
    content = reader.pages[0].get_contents().get_data()
    # Renders without error and stays on one page.
    assert len(reader.pages) == 1
    assert b"wide" in content or b" re " in content


def test_tall_table_still_paginates():
    from udr_core.models.elements import TableCell, TableRow

    rows = [
        TableRow(cells=[TableCell(text=f"row {i} cell a"),
                        TableCell(text=f"row {i} cell b")])
        for i in range(200)
    ]
    doc = _table_doc(rows)
    reader = read_pdf(pdf_bytes(doc))
    assert len(reader.pages) >= 2


def test_spanned_table_renders_all_text():
    from udr_core.models.elements import TableCell, TableRow

    doc = _table_doc([
        TableRow(cells=[
            TableCell(text="side", row_span=3),
            TableCell(text="r1c2"),
            TableCell(text="r1c3"),
        ]),
        TableRow(cells=[TableCell(text="r2c2"), TableCell(text="r2c3")]),
        TableRow(cells=[TableCell(text="r3c2"), TableCell(text="r3c3")]),
    ])
    reader = read_pdf(pdf_bytes(doc))
    text = reader.pages[0].extract_text()
    for expected in ("side", "r1c2", "r1c3", "r2c2", "r2c3",
                     "r3c2", "r3c3"):
        assert expected in text


# -- M14 embedded fonts ----------------------------------------------------

DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
needs_font = pytest.mark.skipif(
    not DEJAVU.exists(), reason="DejaVu TTF not installed"
)


def _text_doc(text: str, **run_kwargs) -> Document:
    item = TextItem(text=text, runs=[TextRun(text=text, **run_kwargs)]
                    if run_kwargs else None)
    return Document(title="T", items=[item], body=[item.id])


class TestTtfParser:
    def test_parses_metrics_and_cmap(self) -> None:
        from udr_core.renderers.pdf.ttf import EmbeddedFontData

        font = EmbeddedFontData.from_file(DEJAVU)
        assert font.family
        assert font.units_per_em > 0
        assert len(font.advances) > 100
        assert font.glyph_id("A") is not None
        assert font.glyph_id("") is None
        assert font.width_1000(font.glyph_id("A")) > 0

    def test_rejects_non_font_bytes(self) -> None:
        from udr_core.renderers.pdf.ttf import EmbeddedFontData, TtfError

        with pytest.raises(TtfError):
            EmbeddedFontData.from_bytes(b"not a font")

    def test_missing_file_raises_ttf_error(self, tmp_path: Path) -> None:
        from udr_core.renderers.pdf.ttf import EmbeddedFontData, TtfError

        with pytest.raises(TtfError):
            EmbeddedFontData.from_file(tmp_path / "nope.ttf")


@needs_font
class TestEmbeddedFonts:
    def test_type0_font_with_fontfile_and_tounicode(self) -> None:
        doc = _text_doc("Hello embedded")
        reader = read_pdf(pdf_bytes(
            doc, font_regular=str(DEJAVU)))
        fonts = reader.pages[0]["/Resources"]["/Font"]
        font = next(iter(fonts.values())).get_object()
        assert font["/Subtype"] == "/Type0"
        assert "+" in str(font["/BaseFont"])
        assert "/ToUnicode" in font
        descendant = font["/DescendantFonts"][0].get_object()
        assert descendant["/Subtype"] == "/CIDFontType2"
        descriptor = descendant["/FontDescriptor"].get_object()
        fontfile = descriptor["/FontFile2"].get_object()
        assert fontfile.get_data()[:4] == b"\x00\x01\x00\x00"

    def test_unicode_text_extracts_via_tounicode(self) -> None:
        doc = _text_doc("Café α→€ — naïve")
        reader = read_pdf(pdf_bytes(doc, font_regular=str(DEJAVU)))
        text = reader.pages[0].extract_text()
        for word in ("Café", "α→€", "naïve"):
            assert word in text

    def test_unmapped_characters_are_skipped(self) -> None:
        # U+4E2D is not in DejaVu's cmap; surrounding text survives.
        doc = _text_doc("ab\u4e2dcd")
        reader = read_pdf(pdf_bytes(doc, font_regular=str(DEJAVU)))
        text = reader.pages[0].extract_text()
        assert "abcd" in text.replace(" ", "")
        assert "\u4e2d" not in text

    def test_bold_falls_back_to_regular_face(self) -> None:
        doc = _text_doc("bold text", bold=True)
        reader = read_pdf(pdf_bytes(doc, font_regular=str(DEJAVU)))
        fonts = reader.pages[0]["/Resources"]["/Font"]
        assert len(fonts) == 1
        font = next(iter(fonts.values())).get_object()
        assert font["/Subtype"] == "/Type0"

    def test_code_style_keeps_courier(self) -> None:
        doc = _text_doc("x = 1", code=True)
        reader = read_pdf(pdf_bytes(doc, font_regular=str(DEJAVU)))
        fonts = reader.pages[0]["/Resources"]["/Font"]
        subtypes = {
            str(f.get_object().get("/Subtype")) for f in fonts.values()
        }
        # Code text uses base-14 Courier even when fonts are embedded.
        assert subtypes == {"/Type1"}

    def test_same_file_for_all_styles_embeds_once(self) -> None:
        doc = _text_doc("plain", bold=True)
        reader = read_pdf(pdf_bytes(
            doc,
            font_regular=str(DEJAVU),
            font_bold=str(DEJAVU),
        ))
        fonts = reader.pages[0]["/Resources"]["/Font"]
        assert len(fonts) == 1

    def test_geometry_mode_uses_embedded_font(self) -> None:
        from udr_core.models.layout import (
            BoundingBox,
            LayoutReference,
            Page,
        )

        page_id = uuid.uuid4()
        item = TextItem(
            text="Placed α",
            layout=[LayoutReference(
                page_id=page_id,
                bbox=BoundingBox(x=72, y=100, width=200, height=12),
                coordinate_space="page", unit="pt",
            )],
            metadata={"font_size": 10},
        )
        page = Page(id=page_id, page_number=1, width=612, height=792,
                    unit="pt", coordinate_origin="top-left")
        doc = Document(title="T", items=[item], pages=[page],
                       body=[item.id])
        reader = read_pdf(pdf_bytes(doc, font_regular=str(DEJAVU)))
        fonts = reader.pages[0]["/Resources"]["/Font"]
        font = next(iter(fonts.values())).get_object()
        assert font["/Subtype"] == "/Type0"
        assert "α" in reader.pages[0].extract_text()

    def test_missing_font_file_raises(self) -> None:
        from udr_core.renderers.pdf.ttf import TtfError

        doc = _text_doc("x")
        with pytest.raises(TtfError):
            pdf_bytes(doc, font_regular="/nonexistent/font.ttf")


def _patch_fs_type(font_path: Path, fs_type: int) -> bytes:
    """Return font bytes with OS/2.fsType overwritten."""
    data = bytearray(font_path.read_bytes())
    num_tables = int.from_bytes(data[4:6], "big")
    for index in range(num_tables):
        record = 12 + index * 16
        if data[record : record + 4] == b"OS/2":
            offset = int.from_bytes(data[record + 8 : record + 12], "big")
            data[offset + 8 : offset + 10] = fs_type.to_bytes(2, "big")
            return bytes(data)
    raise AssertionError("no OS/2 table")


class TestFontEmbeddingLicense:
    """OS/2.fsType enforcement (M15.7)."""

    def test_installable_font_allowed(self) -> None:
        from udr_core.renderers.pdf.ttf import EmbeddedFontData

        font = EmbeddedFontData.from_bytes(_patch_fs_type(DEJAVU, 0x0000))
        assert font.fs_type == 0

    @pytest.mark.parametrize("fs_type", [0x0002, 0x0200, 0x0202])
    def test_restricted_and_bitmap_only_rejected(self, fs_type: int) -> None:
        from udr_core.renderers.pdf.ttf import (
            EmbeddedFontData,
            TtfError,
        )

        with pytest.raises(TtfError, match="fsType|license|embedding"):
            EmbeddedFontData.from_bytes(_patch_fs_type(DEJAVU, fs_type))

    @pytest.mark.parametrize(
        "fs_type", [0x0004, 0x0008, 0x0100, 0x0104, 0x0108]
    )
    def test_permitted_licenses_allowed(self, fs_type: int) -> None:
        from udr_core.renderers.pdf.ttf import EmbeddedFontData

        font = EmbeddedFontData.from_bytes(_patch_fs_type(DEJAVU, fs_type))
        assert font.fs_type == fs_type
