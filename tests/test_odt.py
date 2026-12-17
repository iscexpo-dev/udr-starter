# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M12.2 ODT parser."""

# ruff: noqa: E501 - XML fixture strings run long by nature

from __future__ import annotations

import io
import zipfile

import pytest

from udr_core.models.document import Document as UDRDocument
from udr_core.models.elements import (
    GroupItem,
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.odt import OdtOptions, OdtParser
from udr_core.parsers.registry import ParserRegistry

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
XLINK = "http://www.w3.org/1999/xlink"
DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
DC = "http://purl.org/dc/elements/1.1/"

NS = (
    f'xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
    f'xmlns:table="{TABLE}" xmlns:style="{STYLE}" '
    f'xmlns:fo="{FO}" xmlns:xlink="{XLINK}" xmlns:draw="{DRAW}"'
)

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d49444154789c626001000000ffff030000060005"
    "57bfabd40000000049454e44ae426082"
)

CONTENT_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content {NS} office:version="1.2">
<office:automatic-styles>
  <style:style style:name="Bold" style:family="text">
    <style:text-properties fo:font-weight="bold" fo:font-size="14pt"/>
  </style:style>
  <style:style style:name="Ital" style:family="paragraph">
    <style:text-properties fo:font-style="italic"/>
  </style:style>
  <text:list-style style:name="NumList">
    <text:list-level-style-number text:level="1" style:num-format="1"/>
  </text:list-style>
  <text:list-style style:name="BulList">
    <text:list-level-style-bullet text:level="1"/>
  </text:list-style>
</office:automatic-styles>
<office:body><office:text>
  <text:h text:outline-level="1">Alpha</text:h>
  <text:p text:style-name="Ital">Italic <text:span text:style-name="Bold">bold</text:span> <text:a xlink:href="https://example.com" text:style-name="Bold">link</text:a> <text:line-break/>next<text:s text:c="2"/>sp</text:p>
  <text:h text:outline-level="2">Beta</text:h>
  <text:p>under beta</text:p>
  <text:h text:outline-level="1">Gamma</text:h>
  <text:p>after gamma</text:p>
  <text:list text:style-name="NumList">
    <text:list-item><text:p>first</text:p>
      <text:list><text:list-item><text:p>nested</text:p></text:list-item></text:list>
    </text:list-item>
    <text:list-item><text:p>second</text:p></text:list-item>
  </text:list>
  <text:list text:style-name="BulList">
    <text:list-item><text:p>bullet</text:p></text:list-item>
  </text:list>
  <table:table table:name="Grid">
    <table:table-header-rows>
      <table:table-row>
        <table:table-cell><text:p>H1</text:p></table:table-cell>
        <table:table-cell><text:p>H2</text:p></table:table-cell>
      </table:table-row>
    </table:table-header-rows>
    <table:table-row>
      <table:table-cell table:number-columns-spanned="2"><text:p>wide</text:p></table:table-cell>
      <table:covered-table-cell/>
    </table:table-row>
    <table:table-row>
      <table:table-cell table:number-rows-spanned="2"><text:p>tall</text:p></table:table-cell>
      <table:table-cell><text:p>x</text:p></table:table-cell>
    </table:table-row>
    <table:table-row>
      <table:covered-table-cell/>
      <table:table-cell><text:p>y</text:p></table:table-cell>
    </table:table-row>
    <table:table-row>
      <table:table-cell table:number-columns-repeated="3"><text:p>r</text:p></table:table-cell>
    </table:table-row>
  </table:table>
  <text:p>see note<office:footnote>
    <text:note text:note-class="footnote">
      <text:note-citation>1</text:note-citation>
      <text:note-body><text:p>footnote text</text:p></text:note-body>
    </text:note></office:footnote> end</text:p>
  <text:p>anno<office:annotation>
    <text:note text:note-class="annotation">
      <text:note-citation text:author="Alice">1</text:note-citation>
      <text:note-body><text:p>comment body</text:p></text:note-body>
    </text:note></office:annotation> here</text:p>
  <draw:frame draw:name="Logo">
    <draw:image xlink:href="Pictures/logo.png" xlink:type="simple"
      xlink:show="embed" xlink:actuate="onLoad"/>
  </draw:frame>
  <text:section text:name="Part One" text:style-name="Standard">
    <text:p>section body</text:p>
  </text:section>
</office:text></office:body>
</office:document-content>"""

STYLES_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles {NS} office:version="1.2">
<office:styles/>
<office:automatic-styles/>
<office:master-styles>
  <style:master-page style:name="Standard" style:page-layout-name="pm1">
    <style:header><text:p>Running head</text:p></style:header>
    <style:footer><text:p>Page footer</text:p></style:footer>
  </style:master-page>
  <style:page-layout style:name="pm1"/>
</office:master-styles>
</office:document-styles>"""

MANIFEST_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="{MANIFEST}" manifest:version="1.2">
  <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="Pictures/logo.png" manifest:media-type="image/png"/>
</manifest:manifest>"""

META_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta {NS} office:version="1.2"
  xmlns:dc="{DC}">
<office:meta><dc:title>ODT Report</dc:title></office:meta>
</office:document-meta>"""


def make_odt(members: dict[str, bytes | str] | None = None) -> bytes:
    files: dict[str, bytes | str] = {
        "mimetype": "application/vnd.oasis.opendocument.text",
        "content.xml": CONTENT_XML,
        "styles.xml": STYLES_XML,
        "META-INF/manifest.xml": MANIFEST_XML,
        "meta.xml": META_XML,
        "Pictures/logo.png": PNG_1PX,
    }
    if members:
        files.update(members)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            content = files[name]
            # mimetype must be first & stored; rewriting sorted order
            # is fine for our parser but keep it anyway.
            if name == "mimetype":
                archive.writestr(
                    name,
                    content.encode() if isinstance(content, str) else content,
                    compress_type=zipfile.ZIP_STORED,
                )
            else:
                archive.writestr(
                    name,
                    content.encode() if isinstance(content, str) else content,
                    compress_type=zipfile.ZIP_DEFLATED,
                )
    return buffer.getvalue()


def parse_odt(
    data: bytes,
    *,
    options: OdtOptions | None = None,
    name: str = "doc.odt",
) -> UDRDocument:
    registry = ParserRegistry([OdtParser()])
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def items_by_id(doc: UDRDocument):
    return {item.id: item for item in doc.items}


def children_of(doc: UDRDocument, item) -> list:
    by_id = items_by_id(doc)
    return [by_id[cid] for cid in item.children]


def texts(item) -> str:
    return getattr(item, "text", None) or getattr(item, "title", None) or ""


class TestDocument:
    def test_title_from_meta(self) -> None:
        assert parse_odt(make_odt()).title == "ODT Report"

    def test_heading_hierarchy(self) -> None:
        doc = parse_odt(make_odt())
        secs = [i for i in doc.items if isinstance(i, SectionItem)]
        by_title = {s.title: s for s in secs}
        assert set(by_title) == {"Alpha", "Beta", "Gamma", "Part One"}
        assert by_title["Alpha"].level == 1
        assert by_title["Beta"].level == 2
        # Beta nests under Alpha; Gamma is a body-level sibling.
        alpha_kids = {texts(c) for c in children_of(doc, by_title["Alpha"])}
        assert "Beta" in alpha_kids
        gamma_parent = [
            s for s in secs
            if by_title["Gamma"].id in s.children
        ]
        assert gamma_parent == []
        assert by_title["Gamma"].id in doc.body

    def test_paragraph_after_heading_nests(self) -> None:
        doc = parse_odt(make_odt())
        by_id = items_by_id(doc)
        gamma = next(
            s for s in doc.items
            if isinstance(s, SectionItem) and s.title == "Gamma"
        )
        kid_texts = [texts(by_id[c]) for c in gamma.children]
        assert "after gamma" in kid_texts


class TestInline:
    def test_runs_styles_links_breaks(self) -> None:
        doc = parse_odt(make_odt())
        para = next(
            i for i in doc.items
            if isinstance(i, TextItem) and i.text.startswith("Italic")
        )
        assert para.text.startswith("Italic bold link \nnext  sp")
        runs = para.runs or []
        assert any(r.bold and r.text == "bold" for r in runs)
        linked = [r for r in runs if r.link]
        assert linked and linked[0].link == "https://example.com"
        # Paragraph style Ital -> italic base on unstyled runs.
        assert any(r.italic and not r.bold for r in runs)

    def test_style_name_metadata(self) -> None:
        doc = parse_odt(make_odt())
        para = next(
            i for i in doc.items
            if isinstance(i, TextItem) and i.text.startswith("Italic")
        )
        assert para.metadata["style_name"] == "Ital"


class TestListsTablesMedia:
    def test_nested_ordered_list(self) -> None:
        doc = parse_odt(make_odt())
        groups = [i for i in doc.items if isinstance(i, GroupItem)]
        ordered = [g for g in groups if g.metadata.get("list_style") == "ordered"]
        assert len(ordered) == 1
        outer = ordered[0]
        kids = children_of(doc, outer)
        texts_kids = [texts(k) for k in kids]
        assert "first" in texts_kids and "second" in texts_kids
        nested = [k for k in kids if isinstance(k, GroupItem)]
        assert nested and texts(nested[0].children and
                                items_by_id(doc)[nested[0].children[0]]) == "nested"

    def test_bullet_list(self) -> None:
        doc = parse_odt(make_odt())
        groups = [i for i in doc.items if isinstance(i, GroupItem)]
        bullets = [
            g for g in groups if g.metadata.get("list_style") == "bullet"
        ]
        assert bullets

    def test_table_spans_repeats_header(self) -> None:
        doc = parse_odt(make_odt())
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.metadata["table_name"] == "Grid"
        assert table.header_row_count == 1
        rows = table.rows
        assert rows[0].cells[0].is_header
        # colspan=2 + covered cell skipped.
        assert rows[1].cells[0].column_span == 2
        assert len(rows[1].cells) == 1
        # rowspan=2 origin; covered cell omitted in next row.
        assert rows[2].cells[0].row_span == 2
        assert [c.text for c in rows[3].cells] == ["y"]
        # repeated cell expands to 3.
        assert len(rows[4].cells) == 3
        assert all(c.text == "r" for c in rows[4].cells)

    def test_picture_asset(self) -> None:
        doc = parse_odt(make_odt())
        pics = [i for i in doc.items if isinstance(i, PictureItem)]
        assert len(pics) == 1
        assert pics[0].alt_text == "Logo"
        assets = {a.id: a for a in doc.assets}
        assert assets[pics[0].asset_id].media_type == "image/png"

    def test_odf_section_container(self) -> None:
        doc = parse_odt(make_odt())
        part = next(
            s for s in doc.items
            if isinstance(s, SectionItem) and s.title == "Part One"
        )
        assert part.metadata["section_name"] == "Part One"
        kids = children_of(doc, part)
        assert any(texts(k) == "section body" for k in kids)


class TestNotesAndFurniture:
    def test_footnote_and_annotation(self) -> None:
        doc = parse_odt(make_odt())
        notes = [
            i for i in doc.items
            if isinstance(i, TextItem)
            and i.metadata.get("note_kind") == "footnote"
        ]
        assert len(notes) == 1
        assert notes[0].text == "footnote text"
        assert notes[0].metadata["note_label"] == "1"
        # Footnote reference appears inline in the paragraph.
        para = next(
            i for i in doc.items
            if isinstance(i, TextItem) and "see note" in i.text
        )
        assert any(r.footnote == "1" for r in para.runs or [])
        # Annotation gated by include_notes.
        ann = [
            i for i in doc.items if i.metadata.get("annotation")
        ]
        assert len(ann) == 1
        assert ann[0].metadata["annotation_author"] == "Alice"

    def test_annotations_disabled(self) -> None:
        doc = parse_odt(
            make_odt(), options=OdtOptions(include_notes=False)
        )
        assert not [i for i in doc.items if i.metadata.get("annotation")]
        # Footnotes are content, not annotations — still emitted.
        assert [
            i for i in doc.items
            if i.metadata.get("note_kind") == "footnote"
        ]

    def test_headers_footers_furniture(self) -> None:
        doc = parse_odt(make_odt())
        furn = [items_by_id(doc)[fid] for fid in doc.furniture]
        texts_f = [texts(i) for i in furn]
        assert "Running head" in texts_f
        assert "Page footer" in texts_f
        assert all(i.layer in ("header", "footer") for i in furn)
        layouts = doc.metadata["page_layouts"]
        assert layouts["Standard"]["page_layout"] == "pm1"
        assert layouts["Standard"]["has_header"] is True

    def test_headers_footers_disabled(self) -> None:
        doc = parse_odt(
            make_odt(), options=OdtOptions(include_headers_footers=False)
        )
        assert doc.furniture == []


class TestRobustness:
    def test_ole_container_is_encrypted(self) -> None:
        data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
        with pytest.raises(ParseError) as exc:
            parse_odt(data)
        assert exc.value.code == "encrypted"

    def test_not_a_zip_is_parse_error(self) -> None:
        with pytest.raises(ParseError):
            parse_odt(b"plain text, not a package")

    def test_missing_content_xml(self) -> None:
        data = make_odt()
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(
            buffer, "w"
        ) as dst:
            for name in src.namelist():
                if name != "content.xml":
                    dst.writestr(name, src.read(name))
        with pytest.raises(ParseError):
            parse_odt(buffer.getvalue())

    def test_corrupt_content_warns_not_fails(self) -> None:
        # Corrupt styles.xml only -> content still parses.
        doc = parse_odt(make_odt({"styles.xml": b"<office:broken"}))
        assert doc.title == "ODT Report"
        assert any(
            isinstance(i, SectionItem) and i.title == "Alpha"
            for i in doc.items
        )

    def test_corrupt_content_is_parse_error(self) -> None:
        with pytest.raises(ParseError):
            parse_odt(make_odt({"content.xml": b"<office:document><x"}))

    def test_registry_selects_by_extension(self) -> None:
        parser = ParserRegistry.builtin().select(source_name="doc.odt")
        assert parser.metadata.name == "odt"

    def test_deterministic_structure(self) -> None:
        doc1 = parse_odt(make_odt())
        doc2 = parse_odt(make_odt())

        def signature(doc: UDRDocument) -> list[tuple[str, str]]:
            by_id = items_by_id(doc)
            out = []

            def walk(ids):
                for iid in ids:
                    item = by_id[iid]
                    out.append((type(item).__name__, texts(item)))
                    kids = getattr(item, "children", None)
                    if kids:
                        walk(kids)

            walk(doc.body)
            return out

        assert signature(doc1) == signature(doc2)

    def test_all_items_reachable(self) -> None:
        doc = parse_odt(make_odt())
        doc.validate_document_graph()
