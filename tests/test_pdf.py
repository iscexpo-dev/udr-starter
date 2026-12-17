"""Acceptance tests for the M4.4 PDF parser."""

from __future__ import annotations

import io
from typing import Any

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from udr_core.models.document import Document
from udr_core.models.elements import TextItem
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.pdf import PdfOptions, PdfParser
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html

# PDF text ops are placed in bottom-left user space; these helpers take
# "top-down" y coordinates (points from the top of the page) to match
# how documents are usually described.
PAGE_W, PAGE_H = 612.0, 792.0

FONTS = {
    "F1": "/Helvetica",
    "F2": "/Helvetica-Bold",
    "F3": "/Helvetica-Oblique",
}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _content_stream(ops: list[dict[str, Any]]) -> bytes:
    parts: list[str] = []
    for op in ops:
        font = op.get("font", "F1")
        size = op.get("size", 12)
        x = op.get("x", 72)
        y_top = op.get("y", 72)  # distance from top of page
        y_pdf = PAGE_H - y_top
        parts.append(
            f"BT /{font} {size} Tf {x} {y_pdf:.2f} Td "
            f"({_escape(op['text'])}) Tj ET"
        )
    return "\n".join(parts).encode("latin-1")


def make_pdf(
    pages: list[list[dict[str, Any]]],
    *,
    title: str | None = None,
    width: float = PAGE_W,
    height: float = PAGE_H,
    encrypt: str | None = None,
) -> bytes:
    """Build a minimal valid PDF; each op is a text show operation."""
    writer = PdfWriter()
    for ops in pages:
        page = writer.add_blank_page(width=width, height=height)
        if ops:
            stream = DecodedStreamObject()
            stream.set_data(_content_stream(ops))
            page[NameObject("/Contents")] = stream
            fonts = DictionaryObject(
                {
                    NameObject(f"/{key}"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject(base),
                        }
                    )
                    for key, base in FONTS.items()
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): fonts}
            )
    if title is not None:
        writer.add_metadata({"/Title": title})
    if encrypt is not None:
        writer.encrypt(user_password=encrypt, owner_password=encrypt)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def parse_pdf(
    data: bytes,
    *,
    options: PdfOptions | None = None,
    name: str = "doc.pdf",
) -> Document:
    registry = ParserRegistry([PdfParser()])
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def texts(document: Document) -> list[str]:
    return [
        item.text
        for item in document.items
        if isinstance(item, TextItem) and item.layer == "body"
    ]


class TestDocumentStructure:
    def test_title_from_pdf_metadata(self) -> None:
        data = make_pdf([[{"text": "Body.", "y": 100}]], title="Report Q3")
        doc = parse_pdf(data)
        assert doc.title == "Report Q3"

    def test_title_falls_back_to_first_heading(self) -> None:
        data = make_pdf(
            [[{"text": "Big Title", "y": 100, "size": 24},
              {"text": "body", "y": 140}]]
        )
        doc = parse_pdf(data)
        assert doc.title == "Big Title"

    def test_pages_recorded_with_geometry(self) -> None:
        data = make_pdf(
            [[{"text": "p1", "y": 100}], [{"text": "p2", "y": 100}]]
        )
        doc = parse_pdf(data)
        assert len(doc.pages) == 2
        assert doc.pages[0].page_number == 1
        assert doc.pages[0].width == PAGE_W
        assert doc.pages[0].height == PAGE_H
        assert doc.pages[0].unit == "pt"

    def test_items_have_layout_and_provenance(self) -> None:
        data = make_pdf([[{"text": "Hello", "y": 100, "x": 72}]])
        doc = parse_pdf(data)
        item = next(i for i in doc.items if isinstance(i, TextItem))
        assert item.layout
        ref = item.layout[0]
        assert ref.page_id == doc.pages[0].id
        assert ref.unit == "pt" and ref.coordinate_space == "page"
        assert ref.bbox.x == pytest.approx(72)
        assert ref.bbox.y == pytest.approx(100)
        assert item.provenance[0].source_page == 1
        assert item.provenance[0].extractor == "pdf"
        assert item.provenance[0].source_id == doc.sources[0].id

    def test_multi_page_items_keep_page_numbers(self) -> None:
        data = make_pdf(
            [[{"text": "first", "y": 100}], [{"text": "second", "y": 100}]]
        )
        doc = parse_pdf(data)
        by_text = {i.text: i for i in doc.items if isinstance(i, TextItem)}
        assert by_text["first"].provenance[0].source_page == 1
        assert by_text["second"].provenance[0].source_page == 2

    def test_source_sha256_and_media_type(self) -> None:
        doc = parse_pdf(make_pdf([[{"text": "x", "y": 100}]]), name="r.pdf")
        source = doc.sources[0]
        assert len(source.sha256) == 64
        assert source.media_type == "application/pdf"
        assert source.filename == "r.pdf"


class TestTextExtraction:
    def test_paragraph_text(self) -> None:
        doc = parse_pdf(make_pdf([[{"text": "Hello world", "y": 100}]]))
        assert texts(doc) == ["Hello world"]

    def test_close_lines_merge_into_one_block(self) -> None:
        data = make_pdf(
            [[
                {"text": "line one", "y": 100},
                {"text": "line two", "y": 118},
            ]]
        )
        doc = parse_pdf(data)
        assert texts(doc) == ["line one\nline two"]

    def test_distant_lines_become_separate_blocks(self) -> None:
        data = make_pdf(
            [[
                {"text": "para one", "y": 100},
                {"text": "para two", "y": 300},
            ]]
        )
        doc = parse_pdf(data)
        assert texts(doc) == ["para one", "para two"]

    def test_heading_by_font_size(self) -> None:
        data = make_pdf(
            [[
                {"text": "Document Title", "y": 80, "size": 24},
                {"text": "body copy", "y": 140, "size": 12},
                {"text": "more body", "y": 160, "size": 12},
            ]]
        )
        doc = parse_pdf(data)
        heading = next(
            i for i in doc.items
            if isinstance(i, TextItem) and i.role == "heading"
        )
        assert heading.text == "Document Title"
        assert heading.heading_level is not None
        assert heading.heading_level <= 2
        assert all(
            i.role == "paragraph"
            for i in doc.items
            if isinstance(i, TextItem) and i.text != "Document Title"
        )

    def test_same_size_text_is_not_heading(self) -> None:
        data = make_pdf(
            [[{"text": f"line {i}", "y": 100 + i * 20} for i in range(4)]]
        )
        doc = parse_pdf(data)
        assert all(i.role == "paragraph" for i in doc.items)

    def test_bold_and_italic_runs(self) -> None:
        data = make_pdf(
            [[
                {"text": "plain ", "y": 100},
                {"text": "bold", "y": 100, "x": 130, "font": "F2"},
                {"text": " ", "y": 100, "x": 165},
                {"text": "ital", "y": 100, "x": 175, "font": "F3"},
            ]]
        )
        doc = parse_pdf(data)
        item = next(i for i in doc.items if isinstance(i, TextItem))
        assert item.runs is not None
        by_text = {r.text.strip(): r for r in item.runs}
        assert by_text["bold"].bold
        assert by_text["ital"].italic
        assert not by_text["plain"].bold

    def test_plain_text_has_no_runs(self) -> None:
        doc = parse_pdf(make_pdf([[{"text": "plain", "y": 100}]]))
        item = next(i for i in doc.items if isinstance(i, TextItem))
        assert item.runs is None


class TestFurniture:
    def _two_page_doc(self, *, repeated_margins: bool = True) -> Document:
        header = {"text": "ACME Corp Confidential", "y": 30}
        footer = {"text": "Page footer text", "y": 770}
        body = {"text": "Body content", "y": 400}
        data = make_pdf(
            [
                [header, body, footer],
                [header, {"text": "More body", "y": 400}, footer],
            ]
        )
        return parse_pdf(data, options=PdfOptions(repeated_margins=repeated_margins))

    def test_repeated_header_footer_become_furniture(self) -> None:
        doc = self._two_page_doc()
        layers = {i.layer for i in doc.items}
        assert "header" in layers and "footer" in layers
        assert doc.furniture
        header_items = [
            i for i in doc.items if getattr(i, "layer", "") == "header"
        ]
        assert {i.text for i in header_items} == {"ACME Corp Confidential"}
        # Furniture roots are not in body.
        body_texts = texts(doc)
        assert "ACME Corp Confidential" not in body_texts
        assert "Body content" in body_texts

    def test_page_numbers_normalize_in_margin_matching(self) -> None:
        data = make_pdf(
            [
                [{"text": "Confidential - Page 1", "y": 770},
                 {"text": "b1", "y": 400}],
                [{"text": "Confidential - Page 2", "y": 770},
                 {"text": "b2", "y": 400}],
            ]
        )
        doc = parse_pdf(data)
        footers = [
            i for i in doc.items if getattr(i, "layer", "") == "footer"
        ]
        assert len(footers) == 2

    def test_margin_detection_disabled(self) -> None:
        doc = self._two_page_doc(repeated_margins=False)
        assert all(i.layer == "body" for i in doc.items)
        assert not doc.furniture

    def test_single_page_margin_text_stays_body(self) -> None:
        data = make_pdf(
            [[{"text": "Only once header", "y": 30},
              {"text": "body", "y": 400}]]
        )
        doc = parse_pdf(data)
        assert all(i.layer == "body" for i in doc.items)


class TestRobustness:
    def test_blank_pdf_warns_no_text_layer(self) -> None:
        data = make_pdf([[], []])
        doc = parse_pdf(data)
        assert doc.items == []
        assert doc.body == []
        assert len(doc.pages) == 2
        warnings = doc.metadata["warnings"]
        assert any(w["code"] == "no-text-layer" for w in warnings)

    def test_garbage_bytes_raise_parse_error(self) -> None:
        with pytest.raises(ParseError) as excinfo:
            parse_pdf(b"this is not a pdf at all")
        assert excinfo.value.code == "parse-error"

    def test_encrypted_pdf_raises_parse_error(self) -> None:
        data = make_pdf(
            [[{"text": "secret", "y": 100}]], encrypt="userpass"
        )
        with pytest.raises(ParseError) as excinfo:
            parse_pdf(data)
        assert excinfo.value.code == "encrypted"

    def test_max_pages_truncates_with_warning(self) -> None:
        data = make_pdf(
            [[{"text": f"page {i}", "y": 100}] for i in range(3)]
        )
        doc = parse_pdf(data, options=PdfOptions(max_pages=2))
        assert len(doc.pages) == 2
        warnings = doc.metadata["warnings"]
        assert any(w["code"] == "page-limit" for w in warnings)

    def test_empty_pdf_pages(self) -> None:
        data = make_pdf([[]])
        doc = parse_pdf(data)
        assert len(doc.pages) == 1
        assert doc.items == []

    def test_deterministic_across_runs(self) -> None:
        data = make_pdf(
            [[{"text": "Title", "y": 80, "size": 20},
              {"text": "body", "y": 120}]]
        )
        first = parse_pdf(data)
        second = parse_pdf(data)
        sig1 = [
            (i.kind, getattr(i, "role", ""), getattr(i, "text", ""))
            for i in first.items
        ]
        sig2 = [
            (i.kind, getattr(i, "role", ""), getattr(i, "text", ""))
            for i in second.items
        ]
        assert sig1 == sig2

    def test_unicode_text(self) -> None:
        data = make_pdf([[{"text": "caf\u00e9 na\u00efve", "y": 100}]])
        doc = parse_pdf(data)
        assert any("caf" in t for t in texts(doc))


class TestThemeRendering:
    def test_renders_through_default_theme(self) -> None:
        data = make_pdf(
            [[{"text": "Doc Title", "y": 80, "size": 22},
              {"text": "Hello world", "y": 120}]]
        )
        doc = parse_pdf(data)
        html = render_html(doc, "udr-default")
        assert "Doc Title" in html
        assert "Hello world" in html

    def test_renders_dark_variant(self) -> None:
        doc = parse_pdf(make_pdf([[{"text": "x", "y": 100}]]))
        light = render_html(doc, "udr-default")
        dark = render_html(doc, "udr-default", design_system="editorial-dark")
        assert light != dark
