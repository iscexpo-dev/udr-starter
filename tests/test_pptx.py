# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M12.1 PPTX parser."""

# ruff: noqa: E501 - XML fixture strings run long by nature

from __future__ import annotations

import io
import zipfile

import pytest

from udr_core.models.document import Document as UDRDocument
from udr_core.models.elements import (
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.models.layout import LayoutReference
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.pptx import PptxOptions, PptxParser
from udr_core.parsers.registry import ParserRegistry

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = (
    "http://schemas.openxmlformats.org/package/2006/relationships"
)

P = f'xmlns:p="{P_NS}"'
A = f'xmlns:a="{A_NS}"'
R = f'xmlns:r="{R_NS}"'

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d49444154789c626001000000ffff030000060005"
    "57bfabd40000000049454e44ae426082"
)

CONTENT_TYPES = """<?xml version="1.0"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
</Types>"""

ROOT_RELS = f"""<?xml version="1.0"?>
<Relationships {f'xmlns="{PKG_REL_NS}"'}>
  <Relationship Id="rId1" Type="{R_NS}/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"""

PRESENTATION_XML = f"""<?xml version="1.0"?>
<p:presentation {P} {R}>
  <p:sldIdLst>
    <p:sldId id="256" r:id="rId2"/>
    <p:sldId id="257" r:id="rId3"/>
  </p:sldIdLst>
  <p:sldSz cx="9144000" cy="6858000"/>
</p:presentation>"""

PRES_RELS = f"""<?xml version="1.0"?>
<Relationships xmlns="{PKG_REL_NS}">
  <Relationship Id="rId2" Type="{R_NS}/slide" Target="slides/slide1.xml"/>
  <Relationship Id="rId3" Type="{R_NS}/slide" Target="slides/slide2.xml"/>
</Relationships>"""

SLIDE1_XML = f"""<?xml version="1.0"?>
<p:sld {P} {A} {R}>
  <p:cSld><p:spTree><p:nvGrpSpPr/><p:grpSpPr/>
    <p:sp>
      <p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr><p:cNvSpPr name="Title"/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="457200" y="274638"/><a:ext cx="8229600" cy="1143000"/></a:xfrm></p:spPr>
      <p:txBody><a:bodyPr/><a:lstStyle/>
        <a:p><a:r><a:rPr lang="en-US" sz="4400" b="1"/><a:t>Deck Title</a:t></a:r></a:p>
      </p:txBody>
    </p:sp>
    <p:sp>
      <p:nvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr><p:cNvSpPr name="Body"/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="914400" y="1828800"/><a:ext cx="2743200" cy="914400"/></a:xfrm></p:spPr>
      <p:txBody><a:bodyPr/><a:lstStyle/>
        <a:p><a:pPr algn="ctr" lvl="1"/>
          <a:r><a:rPr i="1"/><a:t>Italic </a:t></a:r>
          <a:r><a:rPr><a:hlinkClick r:id="rId1"/></a:rPr><a:t>linked</a:t></a:r>
          <a:br/><a:r><a:t>second line</a:t></a:r>
        </a:p>
      </p:txBody>
    </p:sp>
  </p:spTree></p:cSld>
</p:sld>"""

SLIDE1_RELS = f"""<?xml version="1.0"?>
<Relationships xmlns="{PKG_REL_NS}">
  <Relationship Id="rId1" Type="{R_NS}/hyperlink" Target="https://example.com" TargetMode="External"/>
  <Relationship Id="rId2" Type="{R_NS}/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>"""

SLIDE2_XML = f"""<?xml version="1.0"?>
<p:sld {P} {A} {R}>
  <p:cSld><p:spTree><p:nvGrpSpPr/><p:grpSpPr/>
    <p:grpSp>
      <p:nvGrpSpPr><p:cNvPr id="2" name="Group"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="9144000" cy="6858000"/></a:xfrm></p:grpSpPr>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr><p:cNvSpPr name="Inner"/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="2000000" cy="500000"/></a:xfrm></p:spPr>
        <p:txBody><a:bodyPr/><a:p><a:r><a:t>Grouped text</a:t></a:r></a:p></p:txBody>
      </p:sp>
    </p:grpSp>
    <p:pic>
      <p:nvPicPr><p:cNvPr id="4" name="Logo"/><p:cNvPicPr/></p:nvPicPr>
      <p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
      <p:spPr><a:xfrm><a:off x="6000000" y="1000000"/><a:ext cx="914400" cy="914400"/></a:xfrm></p:spPr>
    </p:pic>
    <p:graphicFrame>
      <p:nvGraphicFramePr><p:cNvPr id="5" name="Table"/><p:cNvGraphicFramePr/></p:nvGraphicFramePr>
      <p:xfrm><a:off x="1000000" y="3000000"/><a:ext cx="4000000" cy="800000"/></p:xfrm>
      <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">
        <a:tbl><a:tblGrid><a:gridCol w="2000000"/><a:gridCol w="2000000"/></a:tblGrid>
          <a:tr h="400000">
            <a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>H1</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
            <a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>H2</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
          </a:tr>
          <a:tr h="400000">
            <a:tc gridSpan="2" rowSpan="1"><a:txBody><a:bodyPr/><a:p><a:r><a:t>wide</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
            <a:tc hMerge="1"><a:txBody><a:bodyPr/></a:txBody><a:tcPr/></a:tc>
          </a:tr>
          <a:tr h="400000">
            <a:tc rowSpan="2"><a:txBody><a:bodyPr/><a:p><a:r><a:t>tall</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
            <a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>a</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
          </a:tr>
          <a:tr h="400000">
            <a:tc vMerge="1"><a:txBody><a:bodyPr/></a:txBody><a:tcPr/></a:tc>
            <a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>b</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
          </a:tr>
        </a:tbl>
      </a:graphicData></a:graphic>
    </p:graphicFrame>
  </p:spTree></p:cSld>
</p:sld>"""

SLIDE2_RELS = f"""<?xml version="1.0"?>
<Relationships xmlns="{PKG_REL_NS}">
  <Relationship Id="rId1" Type="{R_NS}/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="{R_NS}/image" Target="../media/image1.png"/>
  <Relationship Id="rId3" Type="{R_NS}/notesSlide" Target="../notesSlides/notesSlide1.xml"/>
</Relationships>"""

NOTES_XML = f"""<?xml version="1.0"?>
<p:notes {P} {A}>
  <p:cSld><p:spTree><p:sp>
    <p:nvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr><p:cNvSpPr name="Notes"/></p:nvSpPr>
    <p:txBody><a:bodyPr/><a:p><a:r><a:t>Remember the demo</a:t></a:r></a:p></p:txBody>
  </p:sp></p:spTree></p:cSld>
</p:notes>"""

LAYOUT_XML = f"""<?xml version="1.0"?>
<p:sldLayout {P} {A}>
  <p:cSld name="Title and Content"><p:spTree><p:nvGrpSpPr/><p:grpSpPr/></p:spTree></p:cSld>
</p:sldLayout>"""

CORE_XML = """<?xml version="1.0"?>
<cp:coreProperties
  xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>Budget Review</dc:title>
</cp:coreProperties>"""


def make_pptx(members: dict[str, bytes | str] | None = None) -> bytes:
    files: dict[str, bytes | str] = {
        "[Content_Types].xml": CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS,
        "ppt/presentation.xml": PRESENTATION_XML,
        "ppt/_rels/presentation.xml.rels": PRES_RELS,
        "ppt/slides/slide1.xml": SLIDE1_XML,
        "ppt/slides/_rels/slide1.xml.rels": SLIDE1_RELS,
        "ppt/slides/slide2.xml": SLIDE2_XML,
        "ppt/slides/_rels/slide2.xml.rels": SLIDE2_RELS,
        "ppt/notesSlides/notesSlide1.xml": NOTES_XML,
        "ppt/slideLayouts/slideLayout1.xml": LAYOUT_XML,
        "ppt/media/image1.png": PNG_1PX,
        "docProps/core.xml": CORE_XML,
    }
    if members:
        files.update(members)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            content = files[name]
            archive.writestr(
                name, content.encode() if isinstance(content, str) else content
            )
    return buffer.getvalue()


def parse_pptx(
    data: bytes,
    *,
    options: PptxOptions | None = None,
    name: str = "deck.pptx",
) -> UDRDocument:
    registry = ParserRegistry([PptxParser()])
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def items_by_id(doc: UDRDocument):
    return {item.id: item for item in doc.items}


def section_children(doc: UDRDocument, section: SectionItem):
    by_id = items_by_id(doc)
    return [by_id[cid] for cid in section.children]


def sections(doc: UDRDocument) -> list[SectionItem]:
    return [i for i in doc.items if isinstance(i, SectionItem)]


class TestSlides:
    def test_slide_sections_and_pages(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        assert len(secs) == 2
        assert [p.page_number for p in doc.pages] == [1, 2]
        assert doc.pages[0].id.version == 4  # random UUID
        assert doc.metadata["slide_count"] == 2

    def test_slide_dimensions_from_sldsz(self) -> None:
        doc = parse_pptx(make_pptx())
        page = doc.pages[0]
        # 9144000 x 6858000 EMU -> 720 x 540 pt
        assert page.width == pytest.approx(720.0)
        assert page.height == pytest.approx(540.0)
        assert page.unit == "pt"

    def test_title_from_core_properties(self) -> None:
        assert parse_pptx(make_pptx()).title == "Budget Review"

    def test_title_falls_back_to_first_slide_title(self) -> None:
        doc = parse_pptx(make_pptx({"docProps/core.xml": b"not xml"}))
        assert doc.title == "Deck Title"

    def test_slide_without_title_uses_layout_name(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        # Slide 2 has no title placeholder; layout name becomes title.
        assert secs[1].title == "Title and Content"
        assert secs[1].metadata["layout"] == "Title and Content"


class TestShapes:
    def test_title_and_body_items_with_geometry(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        children = section_children(doc, secs[0])
        texts = [c for c in children if isinstance(c, TextItem)]
        assert [t.text for t in texts] == [
            "Deck Title",
            "Italic linked\nsecond line",
        ]
        title, body = texts
        assert title.role == "title"
        assert body.role == "paragraph"
        # 457200 / 274638 EMU -> pt via /12700.
        assert title.layout[0].bbox.x == pytest.approx(457200 / 12700)
        assert title.layout[0].bbox.y == pytest.approx(274638 / 12700)
        assert title.layout[0].coordinate_space == "page"
        assert title.layout[0].page_id == doc.pages[0].id

    def test_run_styles_and_hyperlink(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        body = [
            c
            for c in section_children(doc, secs[0])
            if isinstance(c, TextItem) and c.role == "paragraph"
        ][0]
        # <a:br/> joins paragraphs into one text with newline.
        assert body.text == "Italic linked\nsecond line"
        links = [r.link for r in body.runs if r.link]
        assert links == ["https://example.com"]
        italics = [r for r in body.runs if r.italic]
        assert italics and "Italic" in italics[0].text
        # pPr lvl -> indent_level metadata
        assert body.metadata.get("indent_level") == 1

    def test_grouped_shape_geometry(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        texts = [
            c
            for c in section_children(doc, secs[1])
            if isinstance(c, TextItem)
        ]
        grouped = [t for t in texts if t.text == "Grouped text"]
        assert grouped, "grouped shape text missing"
        # 914400 EMU -> 72 pt on both axes.
        assert grouped[0].layout[0].bbox.x == pytest.approx(72.0)
        assert grouped[0].layout[0].bbox.y == pytest.approx(72.0)


class TestMediaAndTables:
    def test_picture_materializes_asset(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        pics = [
            c
            for c in section_children(doc, secs[1])
            if isinstance(c, PictureItem)
        ]
        assert len(pics) == 1
        assert pics[0].alt_text == "Logo"
        assert pics[0].layout[0].bbox.x == pytest.approx(6000000 / 12700)
        assets = {a.id: a for a in doc.assets}
        asset = assets[pics[0].asset_id]
        assert asset.media_type == "image/png"
        assert asset.sha256

    def test_table_spans(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        tables = [
            c
            for c in section_children(doc, secs[1])
            if isinstance(c, TableItem)
        ]
        assert len(tables) == 1
        table = tables[0]
        assert table.layout[0].bbox.x == pytest.approx(1000000 / 12700)
        rows = table.rows
        assert [[c.text for c in r.cells] for r in rows] == [
            ["H1", "H2"],
            ["wide"],
            ["tall", "a"],
            ["b"],
        ]
        # gridSpan=2 + hMerge -> column_span 2 (not 3).
        assert rows[1].cells[0].column_span == 2
        # rowSpan=2 -> tall cell spans two rows; vMerge row omits it.
        assert rows[2].cells[0].row_span == 2
        assert rows[3].cells[0].text == "b"

    def test_notes_and_layout_metadata(self) -> None:
        doc = parse_pptx(make_pptx())
        secs = sections(doc)
        assert secs[1].metadata["speaker_notes"] == "Remember the demo"
        assert "speaker_notes" not in secs[0].metadata

    def test_include_notes_disabled(self) -> None:
        doc = parse_pptx(make_pptx(), options=PptxOptions(include_notes=False))
        secs = sections(doc)
        assert all("speaker_notes" not in s.metadata for s in secs)


class TestRobustness:
    def test_ole_container_is_encrypted(self) -> None:
        data = (
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
        )
        with pytest.raises(ParseError) as exc:
            parse_pptx(data)
        assert exc.value.code == "encrypted"

    def test_not_a_zip_is_parse_error(self) -> None:
        with pytest.raises(ParseError):
            parse_pptx(b"this is not a zip file at all")

    def test_missing_presentation_part(self) -> None:
        data = make_pptx()
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(
            buffer, "w"
        ) as dst:
            for name in src.namelist():
                if name != "ppt/presentation.xml":
                    dst.writestr(name, src.read(name))
        with pytest.raises(ParseError):
            parse_pptx(buffer.getvalue())

    def test_corrupt_slide_warns_not_fails(self) -> None:
        doc = parse_pptx(
            make_pptx({"ppt/slides/slide2.xml": b"<p:sld><broken"})
        )
        # Corrupt slide is skipped; slide 1 still parses.
        assert len(sections(doc)) == 1
        assert doc.metadata["slide_count"] == 1
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "parse-error" for w in warnings)

    def test_max_slides_truncates(self) -> None:
        doc = parse_pptx(make_pptx(), options=PptxOptions(max_slides=1))
        assert len(sections(doc)) == 1
        assert doc.metadata["slide_count"] == 1

    def test_unsupported_graphic_warns(self) -> None:
        chart_frame = """
        <p:graphicFrame>
          <p:nvGraphicFramePr><p:cNvPr id="9" name="Chart"/><p:cNvGraphicFramePr/></p:nvGraphicFramePr>
          <p:xfrm><a:off x="0" y="0"/><a:ext cx="100" cy="100"/></p:xfrm>
          <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"/></a:graphic>
        </p:graphicFrame>"""
        slide = SLIDE2_XML.replace("</p:spTree>", chart_frame + "</p:spTree>")
        doc = parse_pptx(make_pptx({"ppt/slides/slide2.xml": slide}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "unsupported-graphic" for w in warnings)

    def test_registry_selects_by_extension(self) -> None:
        parser = ParserRegistry.builtin().select(source_name="deck.pptx")
        assert parser.metadata.name == "pptx"

    def test_deterministic_structure(self) -> None:
        doc1 = parse_pptx(make_pptx())
        doc2 = parse_pptx(make_pptx())

        def signature(doc: UDRDocument) -> list[tuple[str, str]]:
            by_id = items_by_id(doc)
            out = []
            for iid in doc.body:
                sec = by_id[iid]
                out.append(("section", sec.title or ""))
                for cid in sec.children:
                    item = by_id[cid]
                    out.append(
                        (
                            type(item).__name__,
                            getattr(item, "text", None)
                            or getattr(item, "title", None)
                            or "",
                        )
                    )
            return out

        assert signature(doc1) == signature(doc2)


class TestLayoutReferences:
    def test_all_leaf_items_have_page_layout(self) -> None:
        doc = parse_pptx(make_pptx())
        by_id = items_by_id(doc)
        for iid in doc.body:
            sec = by_id[iid]
            for cid in sec.children:
                item = by_id[cid]
                assert item.layout, f"{type(item).__name__} lacks layout"
                for ref in item.layout:
                    assert isinstance(ref, LayoutReference)
                    assert ref.page_id in {p.id for p in doc.pages}
                    assert ref.unit == "pt"
                    assert ref.coordinate_space == "page"
