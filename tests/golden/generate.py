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
    for path in sorted(OUT.iterdir()):
        if path.name != "generate.py":
            print(f"{path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
