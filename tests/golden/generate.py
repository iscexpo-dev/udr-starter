# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
# ruff: noqa: E501  (XML fixture strings exceed the line limit by nature)
"""Regenerate the M4.9 golden corpus fixtures.

Run from the repository root with the dev environment:

    .venv-new/bin/python tests/golden/generate.py

Each fixture is small and deterministic. Binary fixtures (PDF, DOCX,
EPUB, PNG) are produced with the same libraries the parsers target
(pypdf, python-docx, zipfile) plus hand-built OOXML/OPF where needed.
"""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

OUT = Path(__file__).resolve().parent

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
)

# -- shared semantic content (Markdown / HTML pair) ----------------------

MD_TEXT = """\
# Golden Sample

The quick brown fox jumps over the lazy dog.

## Details

- First item
- Second item

| Name  | Value |
| ----- | ----- |
| alpha | 1     |
| beta  | 2     |
"""

HTML_TEXT = """\
<!DOCTYPE html>
<html lang="en">
<head><title>Golden Sample</title></head>
<body>
<h1>Golden Sample</h1>
<p>The quick brown fox jumps over the lazy dog.</p>
<h2>Details</h2>
<ul><li>First item</li><li>Second item</li></ul>
<table>
<thead><tr><th>Name</th><th>Value</th></tr></thead>
<tbody>
<tr><td>alpha</td><td>1</td></tr>
<tr><td>beta</td><td>2</td></tr>
</tbody>
</table>
</body>
</html>
"""

TXT_TEXT = """\
Golden Sample

The quick brown fox jumps over the lazy dog.

Details

First item
Second item
"""

# -- PDF ------------------------------------------------------------------

PAGE_W, PAGE_H = 612.0, 792.0
FONTS = {
    "F1": "/Helvetica",
    "F2": "/Helvetica-Bold",
}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf() -> bytes:
    ops = [
        {"text": "Golden Sample", "y": 72, "size": 20, "font": "F2"},
        {"text": "Details", "y": 110, "size": 16, "font": "F2"},
        {
            "text": "The quick brown fox jumps over the lazy dog.",
            "y": 140,
            "size": 12,
        },
        {"text": "First item", "y": 170, "size": 12},
        {"text": "Second item", "y": 190, "size": 12},
        {"text": "Name  Value", "y": 230, "size": 12, "font": "F2"},
        {"text": "alpha 1", "y": 250, "size": 12},
        {"text": "beta 2", "y": 270, "size": 12},
    ]
    writer = PdfWriter()
    page = writer.add_blank_page(width=PAGE_W, height=PAGE_H)
    parts = []
    for op in ops:
        font = op.get("font", "F1")
        size = op.get("size", 12)
        y_pdf = PAGE_H - op["y"]
        parts.append(
            f"BT /{font} {size} Tf 72 {y_pdf:.2f} Td "
            f"({_escape(op['text'])}) Tj ET"
        )
    stream = DecodedStreamObject()
    stream.set_data("\n".join(parts).encode("latin-1"))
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
    writer.add_metadata({"/Title": "Golden Sample"})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


# -- DOCX -----------------------------------------------------------------


def make_docx() -> bytes:
    doc = DocxDocument()
    doc.core_properties.title = "Golden Sample"

    doc.add_heading("Golden Sample", level=0)
    doc.add_heading("Details", level=1)

    p = doc.add_paragraph()
    p.add_run("The quick ")
    p.add_run("brown").bold = True
    p.add_run(" fox ")
    p.add_run("jumps").italic = True
    p.add_run(" over the lazy dog.")
    p.add_run(" (annotated)").underline = True

    doc.add_paragraph("First item", style="List Bullet")
    doc.add_paragraph("Second item", style="List Bullet")

    table = doc.add_table(rows=3, cols=2)
    table.style = "Table Grid"
    for row_idx, cells in enumerate(
        (("Name", "Value"), ("alpha", "1"), ("beta", "2"))
    ):
        for col_idx, value in enumerate(cells):
            table.cell(row_idx, col_idx).text = value

    pic_para = doc.add_paragraph()
    pic_para.add_run("Figure: ")
    pic_para.add_run().add_picture(io.BytesIO(PNG_BYTES))

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# -- XLSX -----------------------------------------------------------------

XLSX_MAIN_NS = (
    'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
)
XLSX_REL_NS = (
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships"'
)
PKG_REL_NS = (
    'xmlns="http://schemas.openxmlformats.org/package/2006/'
    'relationships"'
)
OOXML_REL_NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
)


def make_xlsx() -> bytes:
    content_types = """<?xml version="1.0"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
    root_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId1" Type="{OOXML_REL_NS}/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    workbook = f"""<?xml version="1.0"?>
<workbook {XLSX_MAIN_NS} {XLSX_REL_NS}>
  <sheets><sheet name="Details" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    wb_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId1" Type="{OOXML_REL_NS}/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""
    sheet = f"""<?xml version="1.0"?>
<worksheet {XLSX_MAIN_NS}>
  <sheetData>
    <row r="1"><c r="A1" t="inlineStr"><is><t>Name</t></is></c><c r="B1" t="inlineStr"><is><t>Value</t></is></c></row>
    <row r="2"><c r="A2" t="inlineStr"><is><t>alpha</t></is></c><c r="B2"><v>1</v></c></row>
    <row r="3"><c r="A3" t="inlineStr"><is><t>beta</t></is></c><c r="B3"><v>2</v></c></row>
  </sheetData>
</worksheet>"""
    core = """<?xml version="1.0"?>
<cp:coreProperties
  xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>Golden Sample</dc:title>
</cp:coreProperties>"""
    files = {
        "[Content_Types].xml": content_types,
        "_rels/.rels": root_rels,
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": wb_rels,
        "xl/worksheets/sheet1.xml": sheet,
        "docProps/core.xml": core,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return buffer.getvalue()


# -- PPTX -----------------------------------------------------------------

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _pptx_slide(inner: str) -> str:
    return f"""<?xml version="1.0"?>
<p:sld xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">
  <p:cSld><p:spTree><p:nvGrpSpPr/><p:grpSpPr/>{inner}</p:spTree></p:cSld>
</p:sld>"""


def _pptx_shape(
    ph: str, x: int, y: int, cx: int, cy: int, paragraphs: str
) -> str:
    return f"""
    <p:sp>
      <p:nvSpPr><p:nvPr><p:ph type="{ph}"/></p:nvPr><p:cNvSpPr name="{ph}"/></p:nvSpPr>
      <p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm></p:spPr>
      <p:txBody><a:bodyPr/><a:lstStyle/>{paragraphs}</p:txBody>
    </p:sp>"""


def make_pptx() -> bytes:
    slide1 = _pptx_slide(
        _pptx_shape(
            "title", 457200, 274638, 8229600, 1143000,
            '<a:p><a:r><a:rPr sz="4400" b="1"/><a:t>Golden Sample</a:t></a:r></a:p>',
        )
        + _pptx_shape(
            "body", 914400, 1828800, 7315200, 2743200,
            '<a:p><a:r><a:t>The quick brown fox jumps over the lazy dog.</a:t></a:r></a:p>',
        )
        + """
    <p:pic>
      <p:nvPicPr><p:cNvPr id="4" name="Pic"/><p:cNvPicPr/></p:nvPicPr>
      <p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
      <p:spPr><a:xfrm><a:off x="6000000" y="4000000"/><a:ext cx="914400" cy="914400"/></a:xfrm></p:spPr>
    </p:pic>"""
    )
    slide2 = _pptx_slide(
        _pptx_shape(
            "title", 457200, 274638, 8229600, 1143000,
            '<a:p><a:r><a:t>Details</a:t></a:r></a:p>',
        )
        + _pptx_shape(
            "body", 914400, 1828800, 7315200, 3657600,
            '<a:p><a:r><a:t>First item</a:t></a:r></a:p>'
            '<a:p><a:r><a:t>Second item</a:t></a:r></a:p>',
        )
        + """
    <p:graphicFrame>
      <p:nvGraphicFramePr><p:cNvPr id="5" name="Tbl"/><p:cNvGraphicFramePr/></p:nvGraphicFramePr>
      <p:xfrm><a:off x="914400" y="4000000"/><a:ext cx="4000000" cy="1200000"/></p:xfrm>
      <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">
        <a:tbl><a:tblGrid><a:gridCol w="2000000"/><a:gridCol w="2000000"/></a:tblGrid>
          <a:tr h="370840"><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Name</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Value</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc></a:tr>
          <a:tr h="370840"><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>alpha</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>1</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc></a:tr>
          <a:tr h="370840"><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>beta</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>2</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc></a:tr>
        </a:tbl>
      </a:graphicData></a:graphic>
    </p:graphicFrame>"""
    )
    content_types = """<?xml version="1.0"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
  <Override PartName="/ppt/slides/slide2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
</Types>"""
    root_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId1" Type="{OOXML_REL_NS}/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"""
    presentation = f"""<?xml version="1.0"?>
<p:presentation xmlns:p="{P_NS}" xmlns:r="{R_NS}">
  <p:sldIdLst>
    <p:sldId id="256" r:id="rId2"/>
    <p:sldId id="257" r:id="rId3"/>
  </p:sldIdLst>
  <p:sldSz cx="9144000" cy="6858000"/>
</p:presentation>"""
    pres_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId2" Type="{OOXML_REL_NS}/slide" Target="slides/slide1.xml"/>
  <Relationship Id="rId3" Type="{OOXML_REL_NS}/slide" Target="slides/slide2.xml"/>
</Relationships>"""
    slide1_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId2" Type="{OOXML_REL_NS}/image" Target="../media/image1.png"/>
</Relationships>"""
    slide2_rels = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}/>
"""
    core = """<?xml version="1.0"?>
<cp:coreProperties
  xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>Golden Sample</dc:title>
</cp:coreProperties>"""
    files = {
        "[Content_Types].xml": content_types,
        "_rels/.rels": root_rels,
        "ppt/presentation.xml": presentation,
        "ppt/_rels/presentation.xml.rels": pres_rels,
        "ppt/slides/slide1.xml": slide1,
        "ppt/slides/_rels/slide1.xml.rels": slide1_rels,
        "ppt/slides/slide2.xml": slide2,
        "ppt/slides/_rels/slide2.xml.rels": slide2_rels,
        "ppt/media/image1.png": PNG_BYTES,
        "docProps/core.xml": core,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            content = files[name]
            archive.writestr(
                name, content.encode() if isinstance(content, str) else content
            )
    return buffer.getvalue()


# -- ODT ------------------------------------------------------------------

ODT_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
ODT_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
ODT_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
ODT_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
ODT_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
ODT_XLINK = "http://www.w3.org/1999/xlink"
ODT_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
ODT_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
ODT_DC = "http://purl.org/dc/elements/1.1/"

ODT_NS = (
    f'xmlns:office="{ODT_OFFICE}" xmlns:text="{ODT_TEXT}" '
    f'xmlns:table="{ODT_TABLE}" xmlns:style="{ODT_STYLE}" '
    f'xmlns:fo="{ODT_FO}" xmlns:xlink="{ODT_XLINK}" '
    f'xmlns:draw="{ODT_DRAW}"'
)


def make_odt() -> bytes:
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content {ODT_NS} office:version="1.2">
<office:body><office:text>
  <text:h text:outline-level="1">Golden Sample</text:h>
  <text:p>The quick brown fox jumps over the lazy dog.</text:p>
  <text:h text:outline-level="2">Details</text:h>
  <text:list>
    <text:list-item><text:p>First item</text:p></text:list-item>
    <text:list-item><text:p>Second item</text:p></text:list-item>
  </text:list>
  <table:table>
    <table:table-row>
      <table:table-cell><text:p>Name</text:p></table:table-cell>
      <table:table-cell><text:p>Value</text:p></table:table-cell>
    </table:table-row>
    <table:table-row>
      <table:table-cell><text:p>alpha</text:p></table:table-cell>
      <table:table-cell><text:p>1</text:p></table:table-cell>
    </table:table-row>
    <table:table-row>
      <table:table-cell><text:p>beta</text:p></table:table-cell>
      <table:table-cell><text:p>2</text:p></table:table-cell>
    </table:table-row>
  </table:table>
  <draw:frame draw:name="Pic">
    <draw:image xlink:href="Pictures/pic.png" xlink:type="simple"
      xlink:show="embed" xlink:actuate="onLoad"/>
  </draw:frame>
</office:text></office:body>
</office:document-content>"""
    styles = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles {ODT_NS} office:version="1.2">
<office:styles/><office:automatic-styles/><office:master-styles/>
</office:document-styles>"""
    manifest = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="{ODT_MANIFEST}" manifest:version="1.2">
  <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="Pictures/pic.png" manifest:media-type="image/png"/>
</manifest:manifest>"""
    meta = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta {ODT_NS} office:version="1.2"
  xmlns:dc="{ODT_DC}">
<office:meta><dc:title>Golden Sample</dc:title></office:meta>
</office:document-meta>"""
    files = {
        "mimetype": "application/vnd.oasis.opendocument.text",
        "content.xml": content,
        "styles.xml": styles,
        "META-INF/manifest.xml": manifest,
        "meta.xml": meta,
        "Pictures/pic.png": PNG_BYTES,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            data = files[name]
            payload = data.encode() if isinstance(data, str) else data
            if name == "mimetype":
                archive.writestr(name, payload, compress_type=zipfile.ZIP_STORED)
            else:
                archive.writestr(name, payload, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


# -- EPUB -----------------------------------------------------------------

CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0"
  xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf"
      media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

OPF_XML = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0"
  unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">urn:uuid:golden-sample</dc:identifier>
    <dc:title>Golden Sample</dc:title>
    <dc:language>en</dc:language>
    <dc:creator>UDR Project</dc:creator>
    <meta refines="#ch1" property="title">Opening</meta>
    <meta refines="#ch2" property="title">Details</meta>
  </metadata>
  <manifest>
    <item id="ch1" href="Text/ch1.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="ch2" href="Text/ch2.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="img" href="images/pic.png" media-type="image/png"/>
    <item id="nav" href="nav.xhtml"
      media-type="application/xhtml+xml" properties="nav"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>"""

CH1_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head><title>Opening</title></head>
<body>
<h1>Golden Sample</h1>
<p>The quick <strong>brown</strong> fox jumps over the lazy dog.</p>
<p><img src="../images/pic.png" alt="A pic"/></p>
</body>
</html>"""

NAV_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml"
  xmlns:epub="http://www.idpf.org/2007/ops" lang="en">
<head><title>Contents</title></head>
<body>
<nav epub:type="toc" id="toc">
  <h1>Contents</h1>
  <ol>
    <li><a href="Text/ch1.xhtml">Opening</a></li>
    <li><a href="Text/ch2.xhtml#details">Details</a>
      <ol><li><a href="Text/ch2.xhtml#items">Items</a></li></ol>
    </li>
  </ol>
</nav>
</body>
</html>"""

CH2_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head><title>Details</title></head>
<body>
<h2>Details</h2>
<ul><li>First item</li><li>Second item</li></ul>
</body>
</html>"""


def make_epub() -> bytes:
    files = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": CONTAINER_XML,
        "OEBPS/content.opf": OPF_XML,
        "OEBPS/Text/ch1.xhtml": CH1_XHTML,
        "OEBPS/Text/ch2.xhtml": CH2_XHTML,
        "OEBPS/nav.xhtml": NAV_XHTML,
        "OEBPS/images/pic.png": PNG_BYTES,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            content = files[name]
            archive.writestr(
                name, content.encode() if isinstance(content, str) else content
            )
    return buffer.getvalue()


def main() -> None:
    (OUT / "sample.md").write_text(MD_TEXT)
    (OUT / "sample.html").write_text(HTML_TEXT)
    (OUT / "sample.txt").write_text(TXT_TEXT)
    (OUT / "sample.png").write_bytes(PNG_BYTES)
    (OUT / "sample.pdf").write_bytes(make_pdf())
    (OUT / "sample.docx").write_bytes(make_docx())
    (OUT / "sample.epub").write_bytes(make_epub())
    (OUT / "sample.xlsx").write_bytes(make_xlsx())
    (OUT / "sample.pptx").write_bytes(make_pptx())
    (OUT / "sample.odt").write_bytes(make_odt())
    for path in sorted(OUT.iterdir()):
        if path.name != "generate.py":
            print(f"{path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
