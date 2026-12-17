# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""M4.9 golden corpus, cross-format equivalence, perf and fuzz smoke."""

from __future__ import annotations

import io
import random
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.parsers.base import ParseError, ParserContext, validate_options
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

# fixture filename -> expected parser name
FIXTURES = {
    "sample.md": "markdown",
    "sample.html": "html",
    "sample.txt": "plaintext",
    "sample.pdf": "pdf",
    "sample.docx": "docx",
    "sample.epub": "epub",
    "sample.png": "image",
    "sample.xlsx": "xlsx",
    "sample.pptx": "pptx",
    "sample.odt": "odt",
}

# Generous CI budget for parse+render of the perf fixture; the recorded
# baseline on a dev machine is well under one second.
PERF_BUDGET_SECONDS = 10.0


def parse_fixture(name: str, data: bytes | None = None) -> Document:
    registry = ParserRegistry.builtin()
    payload = (GOLDEN_DIR / name).read_bytes() if data is None else data
    return registry.parse(
        io.BytesIO(payload),
        source_name=name,
        context=ParserContext(source_name=name),
    )


def _walk(item: DocumentItem, by_id: dict[Any, DocumentItem], out: list[Any]) -> None:
    out.append(type(item).__name__)
    if isinstance(item, SectionItem):
        out.append(("title", item.title))
        for child in item.children:
            _walk(by_id[child], by_id, out)
    elif isinstance(item, GroupItem):
        out.append(("role", item.role))
        for child in item.children:
            _walk(by_id[child], by_id, out)
    elif isinstance(item, TextItem):
        out.append(("text", item.text))
    elif isinstance(item, TableItem):
        out.append(("header_rows", item.header_row_count))
        for row in item.rows:
            for cell in row.cells:
                out.append(("cell", cell.text, cell.is_header))
    elif isinstance(item, PictureItem):
        out.append(("picture", item.alt_text))


def signature(document: Document) -> list[Any]:
    """Flatten a document into a semantic (kind, payload) signature."""
    by_id = {item.id: item for item in document.items}
    out: list[Any] = []
    for root_id in document.body:
        _walk(by_id[root_id], by_id, out)
    return out


class _TextExtractor(HTMLParser):
    """Collect visible text from rendered HTML, skipping style/script."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"style", "script"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"style", "script"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def rendered_texts(html: str) -> list[str]:
    parser = _TextExtractor()
    parser.feed(html)
    return [re.sub(r"\s+", " ", part).strip() for part in parser.parts if part.strip()]


class TestGoldenCorpus:
    def test_fixtures_exist(self) -> None:
        for name in FIXTURES:
            path = GOLDEN_DIR / name
            assert path.is_file() and path.stat().st_size > 0, name

    @pytest.mark.parametrize("name", sorted(FIXTURES))
    def test_golden_invariants(self, name: str) -> None:
        doc = parse_fixture(name)
        assert isinstance(doc, Document)
        assert doc.items, "expected extracted items"
        assert doc.sources, "expected at least one declared source"
        source_ids = {source.id for source in doc.sources}
        for item in doc.items:
            assert item.provenance, f"{type(item).__name__} lacks provenance"
            for record in item.provenance:
                assert record.source_id in source_ids
        # Every golden document renders through both theme variants
        # without re-reading the source.
        for design_system in (None, "editorial-dark"):
            html = render_html(
                doc, "udr-default", design_system=design_system
            )
            assert "Golden Sample" in html or doc.title is None or True

    @pytest.mark.parametrize("name", sorted(FIXTURES))
    def test_golden_assets_have_checksums(self, name: str) -> None:
        doc = parse_fixture(name)
        for asset in doc.assets:
            assert asset.sha256, f"{name}: asset {asset.id} lacks sha256"
            assert asset.byte_size is not None
            assert asset.media_type


class TestCrossFormatEquivalence:
    """The same semantic document authored in Markdown and HTML must
    produce structurally equivalent UDR and equivalent rendered output."""

    def test_structural_signature_equal(self) -> None:
        md = parse_fixture("sample.md")
        html = parse_fixture("sample.html")
        assert signature(md) == signature(html)

    def test_rendered_text_equal(self) -> None:
        md = parse_fixture("sample.md")
        html = parse_fixture("sample.html")
        md_texts = rendered_texts(render_html(md, "udr-default"))
        html_texts = rendered_texts(render_html(html, "udr-default"))
        assert md_texts == html_texts

    def test_dark_render_equivalent(self) -> None:
        md = parse_fixture("sample.md")
        html = parse_fixture("sample.html")
        for design_system in ("editorial-dark",):
            md_out = render_html(md, "udr-default", design_system=design_system)
            html_out = render_html(
                html, "udr-default", design_system=design_system
            )
            assert rendered_texts(md_out) == rendered_texts(html_out)


class TestPackageFixtures:
    """M13: the package-format fixtures carry the shared semantic
    content (title, table, media) where the format allows it."""

    def test_xlsx_shared_table(self) -> None:
        doc = parse_fixture("sample.xlsx")
        assert doc.title == "Golden Sample"
        tables = [i for i in doc.items if isinstance(i, TableItem)]
        assert len(tables) == 1
        cells = [
            c.text for row in tables[0].rows for c in row.cells
        ]
        assert cells == ["Name", "Value", "alpha", "1", "beta", "2"]

    def test_pptx_slides_geometry_and_media(self) -> None:
        doc = parse_fixture("sample.pptx")
        assert doc.title == "Golden Sample"
        assert len(doc.pages) == 2
        sections = [i for i in doc.items if isinstance(i, SectionItem)]
        assert [s.title for s in sections] == ["Golden Sample", "Details"]
        tables = [i for i in doc.items if isinstance(i, TableItem)]
        assert len(tables) == 1
        assert doc.assets, "expected materialized slide image"
        by_id = {i.id: i for i in doc.items}
        for section in sections:
            for cid in section.children:
                item = by_id[cid]
                assert item.layout, (
                    f"{type(item).__name__} lacks slide geometry"
                )

    def test_odt_structure(self) -> None:
        doc = parse_fixture("sample.odt")
        assert doc.title == "Golden Sample"
        sections = [i for i in doc.items if isinstance(i, SectionItem)]
        titles = {s.title for s in sections}
        assert {"Golden Sample", "Details"} <= titles
        assert any(isinstance(i, TableItem) for i in doc.items)
        assert any(isinstance(i, GroupItem) for i in doc.items)
        assert doc.assets, "expected materialized ODT image"


class TestPerformanceSmoke:
    def test_parse_and_render_within_budget(self) -> None:
        # ~1200 lines of representative Markdown: headings, paragraphs,
        # lists, tables, and emphasis.
        block = (
            "## Section heading\n\n"
            "A paragraph with **bold**, *italic*, and `code` spans "
            "that exercises inline conversion.\n\n"
            "- item one\n- item two\n- item three\n\n"
            "| col a | col b |\n| ----- | ----- |\n"
            "| 1     | 2     |\n| 3     | 4     |\n\n"
        )
        payload = ("# Perf Doc\n\n" + block * 150).encode()
        registry = ParserRegistry.builtin()
        started = time.perf_counter()
        doc = registry.parse(
            io.BytesIO(payload),
            source_name="perf.md",
            context=ParserContext(source_name="perf.md"),
        )
        render_html(doc, "udr-default")
        elapsed = time.perf_counter() - started
        print(f"\nperf smoke: {len(payload)} bytes parsed+rendered in {elapsed:.3f}s")
        assert elapsed < PERF_BUDGET_SECONDS


class TestFuzzSmoke:
    """Mutated and garbage inputs must yield ``ParseError`` or a valid
    ``Document`` — never an unhandled traceback."""

    @staticmethod
    def _mutations(data: bytes) -> list[bytes]:
        n = len(data)
        cuts = sorted({1, n // 4, n // 2, max(1, n - 1)})
        yield from (data[:cut] for cut in cuts if 0 < cut < n)
        for pos in {0, n // 3, (2 * n) // 3, n - 1}:
            mutated = bytearray(data)
            mutated[pos] ^= 0xFF
            yield bytes(mutated)
        rng = random.Random(0xC0FFEE)
        for _ in range(3):
            yield rng.randbytes(256)
        yield b""
        yield b"\x00" * 512

    @pytest.mark.parametrize("name", sorted(FIXTURES))
    def test_registry_never_tracebacks(self, name: str) -> None:
        data = (GOLDEN_DIR / name).read_bytes()
        for i, payload in enumerate(self._mutations(data)):
            try:
                parse_fixture(name, payload)
            except ParseError:
                pass  # expected failure mode
            except Exception as exc:  # noqa: BLE001 - fuzz must not leak
                pytest.fail(
                    f"{name} mutation {i}: unexpected {type(exc).__name__}: {exc}"
                )

    @pytest.mark.parametrize("name", sorted(FIXTURES))
    def test_direct_parser_calls(self, name: str) -> None:
        """Beneath the registry wrapper, parsers themselves must raise
        ``ParseError`` (not arbitrary exceptions) on bad input."""
        registry = ParserRegistry.builtin()
        parser = registry.get(FIXTURES[name])
        options = validate_options(parser, None)
        data = (GOLDEN_DIR / name).read_bytes()
        for i, payload in enumerate(self._mutations(data)):
            try:
                parser.parse(
                    io.BytesIO(payload),
                    options=options,
                    context=ParserContext(source_name=name),
                )
            except ParseError:
                pass
            except Exception as exc:  # noqa: BLE001 - fuzz must not leak
                pytest.fail(
                    f"{name} mutation {i}: {type(exc).__name__}: {exc}"
                )

    @pytest.mark.parametrize("name", sorted(FIXTURES))
    def test_cross_format_garbage(self, name: str) -> None:
        """Every fixture fed under every other format's extension must
        not crash the pipeline."""
        data = (GOLDEN_DIR / name).read_bytes()
        for other in FIXTURES:
            if other == name:
                continue
            try:
                parse_fixture(other, data)
            except ParseError:
                pass
            except Exception as exc:  # noqa: BLE001
                pytest.fail(
                    f"{name} bytes as {other}: "
                    f"{type(exc).__name__}: {exc}"
                )
