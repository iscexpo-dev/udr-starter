# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.6 EPUB parser."""

from __future__ import annotations

# Same 1x1 PNG used by the DOCX tests.
import base64
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from udr_core.models.document import Document as UDRDocument
from udr_core.models.elements import (
    PictureItem,
    SectionItem,
    TextItem,
)
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.epub import EpubOptions, EpubParser
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
)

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
    <dc:identifier id="bookid">urn:uuid:test-book</dc:identifier>
    <dc:title>Test Book</dc:title>
    <dc:language>en</dc:language>
    <dc:creator>Jane Doe</dc:creator>
    <dc:publisher>Test Press</dc:publisher>
    <dc:date>2024-05-01</dc:date>
    <meta refines="#ch1" property="title">Chapter One</meta>
    <meta refines="#ch2" property="title">Chapter Two</meta>
  </metadata>
  <manifest>
    <item id="ch1" href="Text/ch1.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="ch2" href="Text/ch2.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="img" href="images/pic.png" media-type="image/png"
      properties="cover-image"/>
    <item id="css" href="style.css" media-type="text/css"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>"""

CH1_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head><title>Chapter 1</title></head>
<body>
<h1>Opening</h1>
<p>Hello <strong>bold</strong> world.</p>
<p><img src="../images/pic.png" alt="A pic"/></p>
</body>
</html>"""

CH2_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head><title>Chapter 2</title></head>
<body>
<h2>Details</h2>
<ul><li>first</li><li>second</li></ul>
</body>
</html>"""


def make_epub(members: dict[str, bytes | str] | None = None) -> bytes:
    """Build a minimal EPUB zip from ``{member_path: content}``."""
    files: dict[str, bytes | str] = {
        "mimetype": "application/epub+zip",
        "META-INF/container.xml": CONTAINER_XML,
        "OEBPS/content.opf": OPF_XML,
        "OEBPS/Text/ch1.xhtml": CH1_XHTML,
        "OEBPS/Text/ch2.xhtml": CH2_XHTML,
        "OEBPS/images/pic.png": PNG_BYTES,
        "OEBPS/style.css": "body { color: black; }",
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


def parse_epub(
    data: bytes,
    *,
    options: EpubOptions | None = None,
    name: str = "book.epub",
    assets_dir: Path | None = None,
) -> UDRDocument:
    registry = ParserRegistry([EpubParser()])
    context = ParserContext(source_name=name, assets_dir=assets_dir)
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=context,
    )


def item_by_id(doc: UDRDocument, item_id: Any):
    return next(i for i in doc.items if i.id == item_id)


class TestMetadata:
    def test_opf_metadata_maps_to_document(self) -> None:
        doc = parse_epub(make_epub())
        assert doc.title == "Test Book"
        assert doc.language == "en"
        opf = doc.metadata["opf"]
        assert opf["identifier"] == "urn:uuid:test-book"
        assert opf["publisher"] == "Test Press"
        assert opf["date"] == "2024-05-01"
        assert opf["creators"] == ["Jane Doe"]
        assert doc.metadata["parser"] == "epub"
        assert doc.metadata["spine_count"] == 2

    def test_language_falls_back_to_chapter(self) -> None:
        opf = OPF_XML.replace(
            "<dc:language>en</dc:language>", ""
        )
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        assert doc.language == "en"  # from chapter <html xml:lang>

    def test_title_falls_back_to_first_chapter(self) -> None:
        opf = OPF_XML.replace("<dc:title>Test Book</dc:title>", "")
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        assert doc.title == "Chapter One"


class TestSpineAndChapters:
    def test_chapter_sections_in_spine_order(self) -> None:
        doc = parse_epub(make_epub())
        sections = [
            item_by_id(doc, bid) for bid in doc.body
        ]
        assert all(isinstance(s, SectionItem) for s in sections)
        assert [s.title for s in sections] == ["Chapter One", "Chapter Two"]

    def test_chapter_items_nested_under_section(self) -> None:
        doc = parse_epub(make_epub())
        section = item_by_id(doc, doc.body[0])
        descendants = _descendants(doc, section)
        child_kinds = [i.kind for i in descendants]
        # ch1: h1 -> SectionItem, then paragraphs nested beneath it
        # (the HTML section stack claims following flow content).
        assert "section" in child_kinds
        assert "text" in child_kinds
        assert "picture" in child_kinds

    def test_chapter_html_semantics_preserved(self) -> None:
        doc = parse_epub(make_epub())
        section = item_by_id(doc, doc.body[0])
        descendants = _descendants(doc, section)
        texts = [
            i.text for i in descendants if isinstance(i, TextItem)
        ]
        assert any("Hello" in t and "bold" in t for t in texts)
        bold = [
            r for i in descendants if isinstance(i, TextItem)
            for r in (i.runs or []) if r.bold
        ]
        assert bold and bold[0].text == "bold"

    def test_nested_list_from_chapter(self) -> None:
        doc = parse_epub(make_epub())
        section = item_by_id(doc, doc.body[1])
        descendants = _descendants(doc, section)
        list_texts = [
            i.text for i in descendants
            if isinstance(i, TextItem) and i.text in {"first", "second"}
        ]
        assert list_texts == ["first", "second"]

    def test_chapter_sections_disabled(self) -> None:
        doc = parse_epub(
            make_epub(), options=EpubOptions(chapter_sections=False)
        )
        assert all(
            not isinstance(item_by_id(doc, bid), SectionItem)
            or item_by_id(doc, bid).title not in {"Chapter One", "Chapter Two"}
            for bid in doc.body
        )
        # Chapter headings still produce their own sections.
        texts = [
            getattr(item_by_id(doc, bid), "title", None) for bid in doc.body
        ]
        assert "Opening" in texts

    def test_missing_spine_member_warns(self) -> None:
        opf = OPF_XML.replace(
            'href="Text/ch2.xhtml"', 'href="Text/gone.xhtml"'
        )
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-member" for w in warnings)
        # ch1 still parsed.
        assert doc.body

    def test_missing_manifest_itemref_warns(self) -> None:
        opf = OPF_XML.replace('<itemref idref="ch2"/>', '<itemref idref="nope"/>')
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-manifest-item" for w in warnings)

    def test_non_xhtml_spine_item_skipped(self) -> None:
        opf = OPF_XML.replace(
            '<itemref idref="ch2"/>', '<itemref idref="css"/>'
        )
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "skipped-spine-item" for w in warnings)
        assert doc.metadata["spine_count"] == 1

    def test_deterministic(self) -> None:
        data = make_epub()
        first = parse_epub(data)
        second = parse_epub(data)
        sig1 = [(i.kind, getattr(i, "text", getattr(i, "title", "")))
                for i in first.items]
        sig2 = [(i.kind, getattr(i, "text", getattr(i, "title", "")))
                for i in second.items]
        assert sig1 == sig2


def _descendants(doc: UDRDocument, root) -> list[Any]:
    """All items reachable from ``root`` (BFS over children)."""
    by_id = {i.id: i for i in doc.items}
    out = []
    queue = list(getattr(root, "children", []))
    while queue:
        item = by_id[queue.pop(0)]
        out.append(item)
        queue.extend(getattr(item, "children", []))
    return out


class TestAssets:
    def test_chapter_image_extracted_to_assets_dir(
        self, tmp_path: Path
    ) -> None:
        doc = parse_epub(make_epub(), assets_dir=tmp_path)
        assert doc.assets
        image_assets = [
            a for a in doc.assets if a.media_type == "image/png"
        ]
        assert image_assets
        pictures = [i for i in doc.items if isinstance(i, PictureItem)]
        assert pictures
        by_id = {a.id: a for a in doc.assets}
        asset = by_id[pictures[0].asset_id]
        assert asset.sha256 and len(asset.sha256) == 64
        written = list(tmp_path.iterdir())
        assert written and written[0].read_bytes() == PNG_BYTES

    def test_image_without_assets_dir_uses_data_uri(self) -> None:
        doc = parse_epub(make_epub())
        image = next(a for a in doc.assets if a.media_type == "image/png")
        assert image.uri and image.uri.startswith("data:image/png;base64,")

    def test_cover_image_becomes_asset(self, tmp_path: Path) -> None:
        doc = parse_epub(make_epub(), assets_dir=tmp_path)
        cover = doc.metadata.get("cover")
        assert cover is not None
        assert cover["asset_id"].startswith("epub-cover-")
        assert cover["member"] == "OEBPS/images/pic.png"
        cover_asset = next(
            a for a in doc.assets if a.id == cover["asset_id"]
        )
        assert cover_asset.uri

    def test_missing_image_member_warns(self) -> None:
        ch1 = CH1_XHTML.replace(
            'src="../images/pic.png"', 'src="../images/gone.png"'
        )
        doc = parse_epub(make_epub({"OEBPS/Text/ch1.xhtml": ch1}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-asset" for w in warnings)


class TestRobustness:
    def test_garbage_bytes(self) -> None:
        with pytest.raises(ParseError) as excinfo:
            parse_epub(b"not a zip at all")
        assert excinfo.value.code == "parse-error"

    def test_zip_without_container(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "hi")
        with pytest.raises(ParseError) as excinfo:
            parse_epub(buffer.getvalue())
        assert excinfo.value.code == "not-epub"

    def test_container_without_rootfile(self) -> None:
        container = CONTAINER_XML.replace(
            'full-path="OEBPS/content.opf"', 'full-path=""'
        )
        with pytest.raises(ParseError) as excinfo:
            parse_epub(make_epub({"META-INF/container.xml": container}))
        assert excinfo.value.code == "not-epub"

    def test_missing_opf_member(self) -> None:
        buffer = io.BytesIO()
        data = make_epub()
        with zipfile.ZipFile(io.BytesIO(data)) as src:
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as dst:
                for info in src.infolist():
                    if info.filename != "OEBPS/content.opf":
                        dst.writestr(info, src.read(info.filename))
        with pytest.raises(ParseError) as excinfo:
            parse_epub(buffer.getvalue())
        assert excinfo.value.code == "not-epub"

    def test_malformed_opf(self) -> None:
        with pytest.raises(ParseError) as excinfo:
            parse_epub(make_epub({"OEBPS/content.opf": "<package><broken"}))
        assert excinfo.value.code == "parse-error"

    def test_corrupt_zip(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("META-INF/container.xml", CONTAINER_XML)
        data = bytearray(buffer.getvalue())
        data[-20:] = b"\x00" * 20
        with pytest.raises(ParseError):
            parse_epub(bytes(data))

    def test_zip_bomb_rejected(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", CONTAINER_XML)
            archive.writestr("OEBPS/content.opf", OPF_XML)
            archive.writestr("OEBPS/big.bin", b"\x00" * (40 * 1024 * 1024))
        with pytest.raises(ParseError) as excinfo:
            parse_epub(buffer.getvalue())
        assert excinfo.value.code == "archive-bomb"

    def test_max_spine_items(self) -> None:
        doc = parse_epub(make_epub(), options=EpubOptions(max_spine_items=1))
        assert doc.metadata["spine_count"] == 1
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "spine-limit" for w in warnings)

    def test_empty_spine_warns(self) -> None:
        opf = (
            OPF_XML.replace('<itemref idref="ch1"/>', "")
            .replace('<itemref idref="ch2"/>', "")
        )
        doc = parse_epub(make_epub({"OEBPS/content.opf": opf}))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "empty-spine" for w in warnings)


class TestRegistryAndRendering:
    def test_registry_selects_epub(self) -> None:
        registry = ParserRegistry.builtin()
        parser = registry.select(source_name="book.epub")
        assert parser.metadata.name == "epub"

    def test_media_type_selection(self) -> None:
        registry = ParserRegistry.builtin()
        parser = registry.select(
            source_name="book.bin",
            media_type="application/epub+zip",
        )
        assert parser.metadata.name == "epub"

    def test_builtin_registry_names(self) -> None:
        names = [
            p.metadata.name for p in ParserRegistry.builtin().parsers()
        ]
        assert names == [
            "docx", "epub", "html", "image", "markdown", "odt", "pdf",
            "plaintext", "pptx", "xlsx",
        ]

    def test_renders_light_and_dark(self) -> None:
        doc = parse_epub(make_epub())
        light = render_html(doc, "udr-default")
        dark = render_html(doc, "udr-default", design_system="editorial-dark")
        assert "Test Book" in light or "Chapter One" in light
        assert "Opening" in light
        assert light != dark


NAV_XHTML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml"
  xmlns:epub="http://www.idpf.org/2007/ops" lang="en">
<head><title>Contents</title></head>
<body>
<nav epub:type="toc" id="toc">
  <h1>Contents</h1>
  <ol>
    <li><a href="Text/ch1.xhtml">Chapter One</a></li>
    <li><a href="Text/ch2.xhtml#details">Chapter Two</a>
      <ol><li><a href="Text/ch2.xhtml#list">The List</a></li></ol>
    </li>
  </ol>
</nav>
</body>
</html>"""

OPF_WITH_NAV = OPF_XML.replace(
    '<item id="css" href="style.css" media-type="text/css"/>',
    '<item id="css" href="style.css" media-type="text/css"/>\n'
    '    <item id="nav" href="nav.xhtml"\n'
    '      media-type="application/xhtml+xml" properties="nav"/>',
)

OPF_NCX = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0"
  unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">urn:uuid:test-book</dc:identifier>
    <dc:title>Test Book</dc:title>
    <dc:language>en</dc:language>
  </metadata>
  <manifest>
    <item id="ch1" href="Text/ch1.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="ch2" href="Text/ch2.xhtml"
      media-type="application/xhtml+xml"/>
    <item id="ncx" href="toc.ncx"
      media-type="application/x-dtbncx+xml"/>
  </manifest>
  <spine toc="ncx">
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>"""

NCX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="urn:uuid:test-book"/></head>
  <docTitle><text>Test Book</text></docTitle>
  <navMap>
    <navPoint id="np1" playOrder="1">
      <navLabel><text>Chapter One</text></navLabel>
      <content src="Text/ch1.xhtml"/>
      <navPoint id="np2" playOrder="2">
        <navLabel><text>Chapter Two</text></navLabel>
        <content src="Text/ch2.xhtml#details"/>
      </navPoint>
    </navPoint>
  </navMap>
</ncx>"""


class TestToc:
    def test_epub3_nav_document(self) -> None:
        doc = parse_epub(
            make_epub(
                {
                    "OEBPS/content.opf": OPF_WITH_NAV,
                    "OEBPS/nav.xhtml": NAV_XHTML,
                }
            )
        )
        toc = doc.metadata["toc"]
        assert toc == [
            {
                "title": "Chapter One",
                "href": "OEBPS/Text/ch1.xhtml",
                "depth": 0,
            },
            {
                "title": "Chapter Two",
                "href": "OEBPS/Text/ch2.xhtml",
                "depth": 0,
                "fragment": "details",
            },
            {
                "title": "The List",
                "href": "OEBPS/Text/ch2.xhtml",
                "depth": 1,
                "fragment": "list",
            },
        ]

    def test_epub2_ncx(self) -> None:
        doc = parse_epub(
            make_epub(
                {
                    "OEBPS/content.opf": OPF_NCX,
                    "OEBPS/toc.ncx": NCX_XML,
                }
            )
        )
        toc = doc.metadata["toc"]
        assert toc[0]["title"] == "Chapter One"
        assert toc[0]["href"] == "OEBPS/Text/ch1.xhtml"
        assert toc[1]["title"] == "Chapter Two"
        assert toc[1]["href"] == "OEBPS/Text/ch2.xhtml"
        assert toc[1]["fragment"] == "details"
        assert toc[1]["depth"] == 1

    def test_include_toc_disabled(self) -> None:
        doc = parse_epub(
            make_epub(
                {
                    "OEBPS/content.opf": OPF_WITH_NAV,
                    "OEBPS/nav.xhtml": NAV_XHTML,
                }
            ),
            options=EpubOptions(include_toc=False),
        )
        assert "toc" not in doc.metadata

    def test_no_toc_is_absent_not_empty(self) -> None:
        doc = parse_epub(make_epub())
        assert "toc" not in doc.metadata

    def test_missing_nav_member_warns(self) -> None:
        doc = parse_epub(
            make_epub({"OEBPS/content.opf": OPF_WITH_NAV})
        )
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-member" for w in warnings)
        assert "toc" not in doc.metadata

    def test_missing_nav_member_falls_back_to_ncx(self) -> None:
        # OPF declares both a nav item and spine toc; the nav member is
        # absent so the NCX is used instead.
        opf = OPF_WITH_NAV.replace(
            '<spine>', '<spine toc="ncx">'
        ).replace(
            '</manifest>',
            '    <item id="ncx" href="toc.ncx"\n'
            '      media-type="application/x-dtbncx+xml"/>\n  </manifest>',
        )
        doc = parse_epub(
            make_epub(
                {
                    "OEBPS/content.opf": opf,
                    "OEBPS/toc.ncx": NCX_XML,
                }
            )
        )
        toc = doc.metadata["toc"]
        assert toc[0]["title"] == "Chapter One"
        assert toc[1]["title"] == "Chapter Two"
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "missing-member" for w in warnings)
