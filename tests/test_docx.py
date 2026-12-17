# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.5 DOCX parser."""

from __future__ import annotations

import base64
import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import XmlPart
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn

from udr_core.models.document import Document as UDRDocument
from udr_core.models.elements import (
    ExtensionItem,
    GroupItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.docx import DocxOptions, DocxParser
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html

# Smallest valid PNG (1x1, base64-decoded).
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
)

DocxBuilder = Callable[[Document], None]


def make_docx(build: DocxBuilder | None = None) -> bytes:
    doc = Document()
    if build is not None:
        build(doc)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def parse_docx(
    data: bytes,
    *,
    options: DocxOptions | None = None,
    name: str = "doc.docx",
    assets_dir: Path | None = None,
) -> UDRDocument:
    registry = ParserRegistry([DocxParser()])
    context = ParserContext(source_name=name, assets_dir=assets_dir)
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=context,
    )


def texts(document: UDRDocument) -> list[str]:
    return [
        item.text
        for item in document.items
        if isinstance(item, TextItem) and item.layer == "body"
    ]


def add_numpr(paragraph: Any, num_id: int, ilvl: int = 0) -> None:
    """Attach ``w:numPr`` list membership to a paragraph."""
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl_el = OxmlElement("w:ilvl")
    ilvl_el.set(qn("w:val"), str(ilvl))
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl_el)
    num_pr.append(num_id_el)
    p_pr.append(num_pr)


def append_xml(paragraph: Any, xml: str) -> None:
    """Append an OOXML fragment to a paragraph element."""
    paragraph._p.append(parse_xml(xml))


def add_two_level_numbering(document: Document) -> None:
    """Inject a 2-level decimal abstractNum + numId=50 into numbering.xml."""
    for part in document.part.package.parts:
        if str(part.partname) == "/word/numbering.xml":
            root = part.element
            abstract = parse_xml(
                '<w:abstractNum xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:abstractNumId="50">'
                '<w:lvl w:ilvl="0"><w:start w:val="1"/>'
                '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
                '<w:lvl w:ilvl="1"><w:start w:val="1"/>'
                '<w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%1.%2"/></w:lvl>'
                "</w:abstractNum>"
            )
            num = parse_xml(
                '<w:num xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:numId="50">'
                '<w:abstractNumId w:val="50"/></w:num>'
            )
            root.append(abstract)
            root.append(num)
            return
    raise AssertionError("no numbering part")


def add_xml_part(
    document: Document,
    partname: str,
    content_type: str,
    rel_type: str,
    xml: str,
) -> None:
    """Add an arbitrary XML part (footnotes/comments) + relationship."""
    element = parse_xml(xml)
    part = XmlPart(PackURI(partname), content_type, element, document.part.package)
    document.part.relate_to(part, rel_type)


FOOTNOTES_XML = (
    '<w:footnotes xmlns:w="http://schemas.openxmlformats.org'
    '/wordprocessingml/2006/main">'
    '<w:footnote w:type="separator" w:id="-1"><w:p><w:r>'
    "<w:separator/></w:r></w:p></w:footnote>"
    '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r>'
    "<w:continuationSeparator/></w:r></w:p></w:footnote>"
    '<w:footnote w:id="2"><w:p><w:r><w:rPr>'
    '<w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/></w:r>'
    '<w:r><w:t xml:space="preserve"> Footnote body text.</w:t></w:r>'
    "</w:p></w:footnote>"
    "</w:footnotes>"
)

COMMENTS_XML = (
    '<w:comments xmlns:w="http://schemas.openxmlformats.org'
    '/wordprocessingml/2006/main">'
    '<w:comment w:id="0" w:author="Ada" w:date="2024-01-01T00:00:00Z" w:initials="A">'
    '<w:p><w:r><w:t>Comment body.</w:t></w:r></w:p></w:comment>'
    "</w:comments>"
)

FOOTNOTES_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
)
COMMENTS_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)


class TestDocumentStructure:
    def test_title_from_core_properties(self) -> None:
        def build(doc: Document) -> None:
            doc.core_properties.title = "Annual Report"
            doc.add_paragraph("body")

        doc = parse_docx(make_docx(build))
        assert doc.title == "Annual Report"

    def test_title_falls_back_to_heading(self) -> None:
        doc = parse_docx(make_docx(lambda d: d.add_heading("Doc Title", 0)))
        assert doc.title == "Doc Title"

    def test_title_falls_back_to_first_text(self) -> None:
        doc = parse_docx(make_docx(lambda d: d.add_paragraph("First words")))
        assert doc.title == "First words"

    def test_sections_metadata(self) -> None:
        def build(doc: Document) -> None:
            section = doc.sections[0]
            section.page_width = 7772400  # A4 width EMU
            section.page_height = 10058400
            section.orientation = 1  # landscape
            doc.add_paragraph("x")

        doc = parse_docx(make_docx(build))
        sections = doc.metadata["sections"]
        assert len(sections) == 1
        assert sections[0]["orientation"] == "landscape"
        assert sections[0]["page_width_pt"] == pytest.approx(612.0, abs=0.1)
        assert "margins_pt" in sections[0]

    def test_provenance_part_and_index(self) -> None:
        doc = parse_docx(
            make_docx(lambda d: (d.add_paragraph("one"), d.add_paragraph("two")))
        )
        items = [i for i in doc.items if isinstance(i, TextItem)]
        assert items[0].metadata["part"] == "word/document.xml"
        assert items[0].metadata["paragraph_index"] == 1
        assert items[0].provenance[0].extractor == "docx"
        assert items[0].provenance[0].extraction_method == "docx"

    def test_deterministic(self) -> None:
        data = make_docx(
            lambda d: (
                d.add_heading("T", 1),
                d.add_paragraph("body"),
            )
        )
        first = parse_docx(data)
        second = parse_docx(data)
        sig1 = [(i.kind, getattr(i, "text", "")) for i in first.items]
        sig2 = [(i.kind, getattr(i, "text", "")) for i in second.items]
        assert sig1 == sig2


class TestParagraphsAndRuns:
    def test_plain_paragraph(self) -> None:
        doc = parse_docx(make_docx(lambda d: d.add_paragraph("hello")))
        assert texts(doc) == ["hello"]

    def test_heading_hierarchy(self) -> None:
        def build(doc: Document) -> None:
            doc.add_heading("A", 1)
            doc.add_paragraph("a-body")
            doc.add_heading("B", 2)
            doc.add_paragraph("b-body")
            doc.add_heading("C", 1)

        doc = parse_docx(make_docx(build))
        sections = {s.title: s for s in doc.items if isinstance(s, SectionItem)}
        assert set(sections) == {"A", "B", "C"}
        assert sections["B"].level == 2
        items = {i.id: i for i in doc.items}
        b_body = next(i for i in items.values() if getattr(i, "text", "") == "b-body")
        assert b_body.id in sections["B"].children

    def test_inline_formatting(self) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("plain ")
            p.add_run("bold").bold = True
            p.add_run(" ")
            p.add_run("ital").italic = True
            p.add_run(" ")
            run = p.add_run("under")
            run.underline = True
            p.add_run(" ")
            p.add_run("gone").font.strike = True

        doc = parse_docx(make_docx(build))
        item = next(i for i in doc.items if isinstance(i, TextItem))
        assert item.runs is not None
        by_text = {r.text.strip(): r for r in item.runs}
        assert by_text["bold"].bold
        assert by_text["ital"].italic
        assert by_text["under"].underline
        assert by_text["gone"].strike
        assert not by_text["plain"].bold
        assert "".join(r.text for r in item.runs) == item.text

    def test_plain_paragraph_has_no_runs(self) -> None:
        doc = parse_docx(make_docx(lambda d: d.add_paragraph("plain")))
        item = next(i for i in doc.items if isinstance(i, TextItem))
        assert item.runs is None

    def test_style_roles(self) -> None:
        def build(doc: Document) -> None:
            doc.add_paragraph("Cap", style="Caption")
            doc.add_paragraph("quo", style="Quote")

        doc = parse_docx(make_docx(build))
        by_text = {i.text: i for i in doc.items if isinstance(i, TextItem)}
        assert by_text["Cap"].role == "caption"
        assert by_text["quo"].role == "quote"

    def test_hyperlink_run(self) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("before ")
            rel_id = p.part.relate_to(
                "https://example.com/page", RT.HYPERLINK, is_external=True
            )
            append_xml(
                p,
                f'<w:hyperlink xmlns:w="http://schemas.openxmlformats.org'
                f'/wordprocessingml/2006/main" '
                f'xmlns:r="http://schemas.openxmlformats.org'
                f'/officeDocument/2006/relationships" r:id="{rel_id}">'
                "<w:r><w:t>linked</w:t></w:r></w:hyperlink>",
            )
            p.add_run(" after")

        doc = parse_docx(make_docx(build))
        item = next(i for i in doc.items if isinstance(i, TextItem))
        linked = [r for r in (item.runs or []) if r.link]
        assert linked and linked[0].link == "https://example.com/page"
        assert "linked" in item.text

    def test_page_break_flags_next_item(self) -> None:
        from docx.enum.text import WD_BREAK

        def build(doc: Document) -> None:
            p1 = doc.add_paragraph("first")
            p1.add_run().add_break(WD_BREAK.PAGE)
            doc.add_paragraph("second")

        doc = parse_docx(make_docx(build))
        by_text = {i.text: i for i in doc.items if isinstance(i, TextItem)}
        assert "page_break_before" not in by_text["first"].metadata
        assert by_text["second"].metadata.get("page_break_before") is True

    def test_unicode_text(self) -> None:
        doc = parse_docx(make_docx(lambda d: d.add_paragraph("বাংলা café")))
        assert "বাংলা" in texts(doc)[0]


class TestLists:
    def test_ordered_list(self) -> None:
        def build(doc: Document) -> None:
            for i in range(3):
                p = doc.add_paragraph(f"item {i + 1}")
                add_numpr(p, num_id=9)  # decimal abstractNum in template

        doc = parse_docx(make_docx(build))
        group = next(i for i in doc.items if isinstance(i, GroupItem))
        assert group.role == "list"
        assert group.metadata["list_style"] == "ordered"
        markers = [
            items.metadata.get("list_marker")
            for items in doc.items
            if isinstance(items, TextItem)
        ]
        assert markers == ["1.", "2.", "3."]

    def test_bullet_list(self) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph("bullet")
            add_numpr(p, num_id=1)  # bullet abstractNum in template

        doc = parse_docx(make_docx(build))
        group = next(i for i in doc.items if isinstance(i, GroupItem))
        assert group.metadata["list_style"] == "bullet"

    def test_nested_list_levels(self) -> None:
        def build(doc: Document) -> None:
            add_two_level_numbering(doc)
            p1 = doc.add_paragraph("top")
            add_numpr(p1, num_id=50, ilvl=0)
            p2 = doc.add_paragraph("sub")
            add_numpr(p2, num_id=50, ilvl=1)
            p3 = doc.add_paragraph("top2")
            add_numpr(p3, num_id=50, ilvl=0)

        doc = parse_docx(make_docx(build))
        groups = [i for i in doc.items if isinstance(i, GroupItem)]
        outer = groups[0]
        texts_in = {
            item.id: item.text
            for item in doc.items
            if isinstance(item, TextItem)
        }
        # children: [top TextItem, inner GroupItem, top2 TextItem]
        assert len(outer.children) == 3
        assert texts_in[outer.children[0]] == "top"
        inner = next(i for i in doc.items if i.id == outer.children[1])
        assert isinstance(inner, GroupItem)
        assert texts_in[inner.children[0]] == "sub"
        assert texts_in[outer.children[2]] == "top2"
        marker_sub = next(
            item for item in doc.items
            if isinstance(item, TextItem) and item.text == "sub"
        )
        assert marker_sub.metadata["list_marker"] == "1.a"

    def test_list_interrupted_by_paragraph(self) -> None:
        def build(doc: Document) -> None:
            p1 = doc.add_paragraph("one")
            add_numpr(p1, num_id=9)
            doc.add_paragraph("break")
            p2 = doc.add_paragraph("two")
            add_numpr(p2, num_id=9)

        doc = parse_docx(make_docx(build))
        groups = [i for i in doc.items if isinstance(i, GroupItem)]
        assert len(groups) == 2
        assert "break" in texts(doc)


class TestTables:
    def test_simple_table(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "H1"
            table.cell(0, 1).text = "H2"
            table.cell(1, 0).text = "a"
            table.cell(1, 1).text = "b"

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert len(table.rows) == 2
        assert table.rows[0].cells[0].text == "H1"
        assert table.rows[1].cells[1].text == "b"

    def test_merged_cells_spans(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "wide"
            table.cell(0, 0).merge(table.cell(0, 1))
            table.cell(1, 0).text = "tall"
            table.cell(1, 0).merge(table.cell(1, 1))

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        row0 = table.rows[0].cells
        assert row0[0].column_span == 2
        # Vertical merge across the row boundary.
        all_cells = [c for r in table.rows for c in r.cells]
        texts_cells = [c.text for c in all_cells]
        assert "wide" in texts_cells and "tall" in texts_cells

    def test_vertical_merge_row_span(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=3, cols=2)
            table.cell(0, 0).text = "merged"
            table.cell(0, 0).merge(table.cell(2, 0))
            table.cell(0, 1).text = "r0"
            table.cell(1, 1).text = "r1"
            table.cell(2, 1).text = "r2"

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        origin = table.rows[0].cells[0]
        assert origin.row_span == 3
        # Continuation rows must not duplicate the merged text.
        all_text = " ".join(c.text for r in table.rows for c in r.cells)
        assert all_text.count("merged") == 1

    def test_empty_cell(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=1, cols=2)
            table.cell(0, 0).text = "x"

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.rows[0].cells[1].text == ""

    def test_header_row(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=2, cols=1)
            table.cell(0, 0).text = "head"
            table.cell(1, 0).text = "body"
            tr = table.rows[0]._tr
            tr_pr = tr.get_or_add_trPr()
            tr_pr.append(OxmlElement("w:tblHeader"))

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.header_row_count == 1
        assert table.rows[0].cells[0].is_header

    def test_nested_table(self) -> None:
        def build(doc: Document) -> None:
            outer = doc.add_table(rows=1, cols=1)
            cell = outer.cell(0, 0)
            cell.text = "outer"
            inner = cell.add_table(rows=1, cols=1)
            inner.cell(0, 0).text = "inner"

        doc = parse_docx(make_docx(build))
        tables = [i for i in doc.items if isinstance(i, TableItem)]
        assert len(tables) == 2
        nested = [t for t in tables if t.metadata.get("nested_table")]
        assert len(nested) == 1
        outer_tbl = [t for t in tables if not t.metadata.get("nested_table")][0]
        assert outer_tbl.rows[0].cells[0].text == "outer"

    def test_cell_inline_runs(self) -> None:
        def build(doc: Document) -> None:
            table = doc.add_table(rows=1, cols=1)
            p = table.cell(0, 0).paragraphs[0]
            p.add_run("bold").bold = True

        doc = parse_docx(make_docx(build))
        table = next(i for i in doc.items if isinstance(i, TableItem))
        cell = table.rows[0].cells[0]
        assert cell.runs is not None
        assert any(r.bold for r in cell.runs)
        assert "".join(r.text for r in cell.runs) == cell.text

    def test_reading_order_interleaved(self) -> None:
        def build(doc: Document) -> None:
            doc.add_paragraph("before")
            table = doc.add_table(rows=1, cols=1)
            table.cell(0, 0).text = "cell"
            doc.add_paragraph("after")

        doc = parse_docx(make_docx(build))
        # body order: paragraph, table, paragraph
        body_items = [
            next(i for i in doc.items if i.id == bid) for bid in doc.body
        ]
        assert [i.kind for i in body_items] == ["text", "table", "text"]


class TestImagesAndAssets:
    def test_inline_image_creates_asset(self, tmp_path: Path) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("pic: ")
            p.add_run().add_picture(io.BytesIO(PNG_BYTES))

        doc = parse_docx(make_docx(build), assets_dir=tmp_path)
        assert doc.assets
        asset = doc.assets[0]
        assert asset.media_type == "image/png"
        assert asset.sha256 and len(asset.sha256) == 64
        written = list(tmp_path.iterdir())
        assert written and written[0].read_bytes() == PNG_BYTES
        item = next(i for i in doc.items if isinstance(i, TextItem))
        images = [r for r in (item.runs or []) if r.image]
        assert images and images[0].image == asset.uri

    def test_image_without_assets_dir_uses_data_uri(self) -> None:
        def build(doc: Document) -> None:
            doc.add_paragraph().add_run().add_picture(io.BytesIO(PNG_BYTES))

        doc = parse_docx(make_docx(build))
        asset = doc.assets[0]
        assert asset.uri and asset.uri.startswith("data:image/png;base64,")

    def test_missing_image_relationship_warns(self) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph("x")
            append_xml(
                p,
                '<w:r xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org'
                '/officeDocument/2006/relationships">'
                "<w:drawing><wp:inline xmlns:wp='http://schemas.openxmlformats.org"
                "/drawingml/2006/wordprocessingDrawing'>"
                "<a:blip r:embed='rId999'/></wp:inline></w:drawing></w:r>",
            )

        doc = parse_docx(make_docx(build))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-relationship" for w in warnings)


class TestHeadersFooters:
    def test_header_and_footer_become_furniture(self) -> None:
        def build(doc: Document) -> None:
            section = doc.sections[0]
            section.header.is_linked_to_previous = False
            section.header.paragraphs[0].text = "Running head"
            section.footer.is_linked_to_previous = False
            section.footer.paragraphs[0].text = "Page bottom"
            doc.add_paragraph("body text")

        doc = parse_docx(make_docx(build))
        layers = {i.layer for i in doc.items if isinstance(i, TextItem)}
        assert "header" in layers and "footer" in layers
        assert doc.furniture
        body_texts = texts(doc)
        assert "Running head" not in body_texts
        assert "body text" in body_texts

    def test_linked_header_not_duplicated(self) -> None:
        def build(doc: Document) -> None:
            doc.sections[0].header.is_linked_to_previous = False
            doc.sections[0].header.paragraphs[0].text = "Shared head"
            doc.add_section()
            doc.add_paragraph("body")

        doc = parse_docx(make_docx(build))
        headers = [
            i for i in doc.items
            if getattr(i, "layer", "") == "header"
            and getattr(i, "text", "") == "Shared head"
        ]
        assert len(headers) == 1

    def test_headers_disabled(self) -> None:
        def build(doc: Document) -> None:
            doc.sections[0].header.is_linked_to_previous = False
            doc.sections[0].header.paragraphs[0].text = "Head"
            doc.add_paragraph("body")

        doc = parse_docx(
            make_docx(build), options=DocxOptions(extract_headers_footers=False)
        )
        assert all(i.layer == "body" for i in doc.items)


class TestNotesAndComments:
    def _doc_with_footnote(self) -> bytes:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("text")
            append_xml(
                p,
                '<w:r xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main"><w:footnoteReference w:id="2"/></w:r>',
            )
            add_xml_part(
                doc,
                "/word/footnotes.xml",
                FOOTNOTES_CT,
                RT.FOOTNOTES,
                FOOTNOTES_XML,
            )

        return make_docx(build)

    def test_footnote_reference_and_definition(self) -> None:
        doc = parse_docx(self._doc_with_footnote())
        refs = [
            r for i in doc.items if isinstance(i, TextItem)
            for r in (i.runs or []) if r.footnote
        ]
        assert refs and refs[0].footnote == "2"
        notes = [
            i for i in doc.items
            if isinstance(i, TextItem) and i.role == "footnote"
        ]
        assert notes and "Footnote body text." in notes[0].text
        assert notes[0].metadata["note_kind"] == "footnote"

    def test_comment_becomes_extension_item(self) -> None:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("annotated")
            append_xml(
                p,
                '<w:commentRangeStart xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:id="0"/>',
            )
            append_xml(
                p,
                '<w:r xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main"><w:commentReference w:id="0"/></w:r>',
            )
            append_xml(
                p,
                '<w:commentRangeEnd xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:id="0"/>',
            )
            add_xml_part(
                doc, "/word/comments.xml", COMMENTS_CT, RT.COMMENTS, COMMENTS_XML
            )

        doc = parse_docx(make_docx(build))
        comments = [
            i for i in doc.items
            if isinstance(i, ExtensionItem) and i.plugin == "udr.docx"
        ]
        assert comments
        assert comments[0].name == "comment"
        assert comments[0].data["author"] == "Ada"
        assert "Comment body." in comments[0].data["text"]

    def test_comments_disabled(self) -> None:
        def build(doc: Document) -> None:
            add_xml_part(
                doc, "/word/comments.xml", COMMENTS_CT, RT.COMMENTS, COMMENTS_XML
            )
            doc.add_paragraph("body")

        doc = parse_docx(
            make_docx(build), options=DocxOptions(include_comments=False)
        )
        assert not any(
            isinstance(i, ExtensionItem) for i in doc.items
        )


class TestTrackedChanges:
    def _revision_doc(self) -> bytes:
        def build(doc: Document) -> None:
            p = doc.add_paragraph()
            p.add_run("keep ")
            append_xml(
                p,
                '<w:ins xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:id="1" w:author="A">'
                "<w:r><w:t>inserted</w:t></w:r></w:ins>",
            )
            append_xml(
                p,
                '<w:del xmlns:w="http://schemas.openxmlformats.org'
                '/wordprocessingml/2006/main" w:id="2" w:author="A">'
                "<w:r><w:delText>deleted</w:delText></w:r></w:del>",
            )
            p.add_run(" end")

        return make_docx(build)

    def _text(self, doc: UDRDocument) -> str:
        return next(i.text for i in doc.items if isinstance(i, TextItem))

    def test_accept_drops_deletions(self) -> None:
        doc = parse_docx(self._revision_doc(), options=DocxOptions(revisions="accept"))
        text = self._text(doc)
        assert "inserted" in text and "deleted" not in text

    def test_reject_drops_insertions(self) -> None:
        doc = parse_docx(self._revision_doc(), options=DocxOptions(revisions="reject"))
        text = self._text(doc)
        assert "deleted" in text and "inserted" not in text

    def test_preserve_keeps_both(self) -> None:
        doc = parse_docx(
            self._revision_doc(), options=DocxOptions(revisions="preserve")
        )
        text = self._text(doc)
        assert "inserted" in text and "deleted" in text
        item = next(i for i in doc.items if isinstance(i, TextItem))
        struck = [r for r in (item.runs or []) if r.strike]
        assert struck


class TestSecurityAndRobustness:
    def test_garbage_bytes(self) -> None:
        with pytest.raises(ParseError) as excinfo:
            parse_docx(b"this is not a docx")
        assert excinfo.value.code == "parse-error"

    def test_ole_container_is_encrypted(self) -> None:
        with pytest.raises(ParseError) as excinfo:
            parse_docx(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)
        assert excinfo.value.code == "encrypted"

    def test_zip_without_document_part(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "hi")
        with pytest.raises(ParseError) as excinfo:
            parse_docx(buffer.getvalue())
        assert excinfo.value.code == "not-docx"

    def test_corrupt_zip(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("word/document.xml", "<x/>")
        data = bytearray(buffer.getvalue())
        data[-20:] = b"\x00" * 20  # corrupt the central directory tail
        with pytest.raises(ParseError):
            parse_docx(bytes(data))

    def test_zip_bomb_rejected(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", b"<doc/>" * 10)
            archive.writestr("word/media/big.bin", b"\x00" * (40 * 1024 * 1024))
        with pytest.raises(ParseError) as excinfo:
            parse_docx(buffer.getvalue())
        assert excinfo.value.code == "archive-bomb"

    def test_empty_document(self) -> None:
        doc = parse_docx(make_docx())
        assert doc.items == []
        assert doc.body == []

    def test_max_paragraphs_warning(self) -> None:
        def build(doc: Document) -> None:
            for i in range(10):
                doc.add_paragraph(f"p{i}")

        doc = parse_docx(make_docx(build), options=DocxOptions(max_paragraphs=3))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "paragraph-limit" for w in warnings)
        assert len(texts(doc)) == 3


class TestThemeRendering:
    def test_renders_light_and_dark(self) -> None:
        def build(doc: Document) -> None:
            doc.add_heading("Title", 1)
            p = doc.add_paragraph()
            p.add_run("bold").bold = True
            doc.add_table(rows=1, cols=1).cell(0, 0).text = "cell"

        doc = parse_docx(make_docx(build))
        light = render_html(doc, "udr-default")
        dark = render_html(doc, "udr-default", design_system="editorial-dark")
        assert "Title" in light and "<strong>bold</strong>" in light
        assert light != dark
