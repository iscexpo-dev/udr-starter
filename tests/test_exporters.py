# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""M5 exporter infrastructure and round-trip tests."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from test_golden import parse_fixture, signature

from udr_core.exporters import (
    ExporterError,
    ExporterRegistry,
    MarkdownExporter,
)
from udr_core.exporters.markdown import MarkdownOptions
from udr_core.exporters.registry import guess_exporter_for_path
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import (
    GroupItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.parsers.base import ParserContext
from udr_core.parsers.registry import ParserRegistry


def export(doc: Document, exporter: str, options: dict | None = None) -> str:
    buf = io.BytesIO()
    ExporterRegistry.builtin().export(
        doc, buf, exporter_name=exporter, options=options
    )
    return buf.getvalue().decode("utf-8")


def reparse(text: str, name: str) -> Document:
    return ParserRegistry.builtin().parse(
        io.BytesIO(text.encode()),
        source_name=name,
        context=ParserContext(source_name=name),
    )


class TestRegistry:
    def test_builtin_exporters(self) -> None:
        registry = ExporterRegistry.builtin()
        assert registry.exporters() == (
            "html", "markdown", "pdf", "plaintext"
        )

    def test_unknown_exporter(self) -> None:
        with pytest.raises(ExporterError) as exc:
            export(Document(), "nope")
        assert exc.value.code == "unknown-exporter"

    def test_exporter_required(self) -> None:
        registry = ExporterRegistry()
        with pytest.raises(ExporterError) as exc:
            registry.export(Document(), io.BytesIO())
        assert exc.value.code == "exporter-required"

    def test_duplicate_register_rejected(self) -> None:
        registry = ExporterRegistry()
        registry.register(MarkdownExporter())
        with pytest.raises(ValueError, match="already registered"):
            registry.register(MarkdownExporter())

    def test_invalid_options(self) -> None:
        with pytest.raises(ExporterError) as exc:
            export(Document(), "markdown", {"bogus": 1})
        assert exc.value.code == "invalid-options"

    def test_options_model_instance(self) -> None:
        buf = io.BytesIO()
        ExporterRegistry.builtin().export(
            Document(),
            buf,
            exporter_name="markdown",
            options=MarkdownOptions(bullet_marker="*"),
        )
        assert buf.getvalue() == b"\n"

    def test_exporter_error_wrapped(self) -> None:
        class Boom:
            name = "boom"
            options_model = MarkdownOptions

            def export(self, document, destination, *, options=None):
                raise RuntimeError("kaput")

        registry = ExporterRegistry()
        registry.register(Boom())  # type: ignore[arg-type]
        with pytest.raises(ExporterError) as exc:
            registry.export(Document(), io.BytesIO())
        assert exc.value.code == "exporter-error"
        assert "kaput" in exc.value.message

    def test_guess_exporter_for_path(self) -> None:
        assert guess_exporter_for_path("out.md") == "markdown"
        assert guess_exporter_for_path("out.HTML") == "html"
        assert guess_exporter_for_path("out.txt") == "plaintext"
        assert guess_exporter_for_path("out.bin") is None


class TestMarkdownExporter:
    def test_headings_and_paragraphs(self) -> None:
        sec = SectionItem(level=1, title="Title", children=[])
        text = TextItem(text="Body text.")
        doc = Document(items=[sec, text], body=[sec.id, text.id])
        out = export(doc, "markdown")
        assert "# Title" in out
        assert "Body text." in out

    def test_unordered_and_ordered_lists(self) -> None:
        t1 = TextItem(text="one", role="list_item")
        t2 = TextItem(text="two", role="list_item")
        group = GroupItem(
            role="list",
            metadata={"list_style": "unordered"},
            children=[t1.id, t2.id],
        )
        doc = Document(items=[group, t1, t2], body=[group.id])
        out = export(doc, "markdown")
        assert "- one" in out and "- two" in out

    def test_ordered_list_start(self) -> None:
        t1 = TextItem(text="a", role="list_item")
        t2 = TextItem(text="b", role="list_item")
        group = GroupItem(
            role="list",
            metadata={"list_style": "ordered", "start": 3},
            children=[t1.id, t2.id],
        )
        doc = Document(items=[group, t1, t2], body=[group.id])
        out = export(doc, "markdown")
        assert "3. a" in out and "4. b" in out

    def test_task_list_items(self) -> None:
        t1 = TextItem(
            text="done", role="list_item", metadata={"task_state": "checked"}
        )
        group = GroupItem(
            role="list",
            metadata={"list_style": "unordered"},
            children=[t1.id],
        )
        doc = Document(items=[group, t1], body=[group.id])
        out = export(doc, "markdown")
        assert "- [x] done" in out

    def test_gfm_table(self) -> None:
        table = TableItem(
            rows=[
                TableRow(
                    cells=[
                        TableCell(text="H1", is_header=True),
                        TableCell(text="H2", is_header=True),
                    ]
                ),
                TableRow(cells=[TableCell(text="a"), TableCell(text="b")]),
            ],
            header_row_count=1,
        )
        doc = Document(items=[table], body=[table.id])
        out = export(doc, "markdown")
        assert "| H1 | H2 |" in out
        assert "| --- | --- |" in out
        assert "| a | b |" in out

    def test_table_without_header_uses_html(self) -> None:
        table = TableItem(
            rows=[TableRow(cells=[TableCell(text="x")])],
            header_row_count=0,
        )
        doc = Document(items=[table], body=[table.id])
        out = export(doc, "markdown")
        assert "<table>" in out

    def test_table_spans_use_html(self) -> None:
        table = TableItem(
            rows=[
                TableRow(
                    cells=[
                        TableCell(text="wide", column_span=2),
                        TableCell(text="h", is_header=True),
                    ]
                )
            ],
            header_row_count=1,
        )
        doc = Document(items=[table], body=[table.id])
        out = export(doc, "markdown")
        assert 'colspan="2"' in out

    def test_picture(self) -> None:
        pic = PictureItem(asset_id="a1", alt_text="Alt", caption="Cap")
        asset = Asset(
            id="a1", uri="img/pic.png", media_type="image/png", sha256="0" * 64
        )
        doc = Document(items=[pic], assets=[asset], body=[pic.id])
        out = export(doc, "markdown")
        assert "![Alt](img/pic.png)" in out
        assert "*Cap*" in out

    def test_quote_and_runs(self) -> None:
        quote = TextItem(
            text="said",
            role="quote",
            runs=[TextRun(text="said", bold=True)],
        )
        doc = Document(items=[quote], body=[quote.id])
        out = export(doc, "markdown")
        assert out.startswith("> ")
        assert "**said**" in out

    def test_furniture_skipped_by_default(self) -> None:
        header = TextItem(text="Running head", layer="header")
        doc = Document(items=[header], furniture=[header.id])
        assert "Running head" not in export(doc, "markdown")
        out = export(doc, "markdown", {"include_furniture": True})
        assert "udr:furniture header" in out
        assert "Running head" in out

    def test_does_not_mutate_document(self) -> None:
        doc = parse_fixture("sample.md")
        before = doc.model_dump_json()
        export(doc, "markdown")
        export(doc, "html")
        export(doc, "plaintext")
        assert doc.model_dump_json() == before


class TestHtmlExporter:
    def test_document_shell(self) -> None:
        doc = Document(title="My Doc", language="en")
        out = export(doc, "html")
        assert out.startswith("<!DOCTYPE html>")
        assert '<html lang="en">' in out
        assert "<title>My Doc</title>" in out

    def test_fragment_option(self) -> None:
        doc = Document(title="T")
        out = export(doc, "html", {"fragment": True})
        assert "<!DOCTYPE" not in out
        assert "<html" not in out

    def test_nested_sections_use_div(self) -> None:
        inner = SectionItem(level=2, title="Inner", children=[])
        outer = SectionItem(level=1, title="Outer", children=[inner.id])
        doc = Document(items=[outer, inner], body=[outer.id])
        out = export(doc, "html")
        assert "<h1>Outer</h1>" in out
        assert "<h2>Inner</h2>" in out
        assert "<section>" not in out  # div keeps re-import clean

    def test_list_and_table(self) -> None:
        t1 = TextItem(text="item", role="list_item")
        group = GroupItem(
            role="list",
            metadata={"list_style": "ordered", "start": 2},
            children=[t1.id],
        )
        table = TableItem(
            rows=[
                TableRow(
                    cells=[
                        TableCell(text="H", is_header=True),
                        TableCell(text="V", is_header=True),
                    ]
                ),
                TableRow(cells=[TableCell(text="a"), TableCell(text="b")]),
            ],
            header_row_count=1,
        )
        doc = Document(items=[group, t1, table], body=[group.id, table.id])
        out = export(doc, "html")
        assert '<ol start="2"><li><p>item</p></li></ol>' in out
        assert "<thead>" in out and "<th>H</th>" in out
        assert "<td>a</td>" in out

    def test_runs_become_inline_tags(self) -> None:
        text = TextItem(
            text="x",
            runs=[
                TextRun(text="bold", bold=True),
                TextRun(text="link", link="https://example.com"),
                TextRun(text="code", code=True),
            ],
        )
        doc = Document(items=[text], body=[text.id])
        out = export(doc, "html")
        assert "<strong>bold</strong>" in out
        assert '<a href="https://example.com">link</a>' in out
        assert "<code>code</code>" in out

    def test_picture_figure_and_bare_img(self) -> None:
        asset = Asset(
            id="a1", uri="pic.png", media_type="image/png", sha256="0" * 64
        )
        plain = PictureItem(asset_id="a1", alt_text="plain")
        cap = PictureItem(asset_id="a1", alt_text="cap", caption="A caption")
        doc = Document(
            items=[plain, cap], assets=[asset], body=[plain.id, cap.id]
        )
        out = export(doc, "html")
        assert '<img src="pic.png" alt="plain">' in out
        assert "<figure>" in out and "<figcaption>A caption</figcaption>" in out

    def test_escaping(self) -> None:
        text = TextItem(text='<script>alert("x")</script> & <b>')
        doc = Document(items=[text], body=[text.id])
        out = export(doc, "html")
        assert "<script>" not in out.split("<body>")[1]
        assert "&lt;script&gt;" in out


class TestPlaintextExporter:
    def test_visible_text(self) -> None:
        doc = parse_fixture("sample.md")
        out = export(doc, "plaintext")
        assert "Golden Sample" in out
        assert "The quick brown fox" in out
        assert "Name | Value" in out
        assert "#" not in out  # no markup


class TestRoundTrip:
    """UDR -> export -> re-parse should preserve the semantic signature."""

    @pytest.mark.parametrize(
        "fixture,exporter,out_name",
        [
            ("sample.md", "markdown", "rt.md"),
            ("sample.html", "markdown", "rt.md"),
            ("sample.md", "html", "rt.html"),
            ("sample.html", "html", "rt.html"),
            ("sample.epub", "markdown", "rt.md"),
            ("sample.epub", "html", "rt.html"),
        ],
    )
    def test_signature_preserved(
        self, fixture: str, exporter: str, out_name: str
    ) -> None:
        doc = parse_fixture(fixture)
        text = export(doc, exporter)
        rt = reparse(text, out_name)
        assert signature(doc) == signature(rt)

    def test_markdown_export_is_valid_markdown(self) -> None:
        doc = parse_fixture("sample.docx")
        text = export(doc, "markdown")
        rt = reparse(text, "rt.md")
        assert rt.items  # parses without error

    def test_double_round_trip_stable(self) -> None:
        doc = parse_fixture("sample.md")
        once = export(doc, "markdown")
        twice = export(reparse(once, "rt.md"), "markdown")
        assert once == twice


class TestExportCli:
    def _udr_file(self, tmp_path: Path) -> Path:
        doc = parse_fixture("sample.md")
        path = tmp_path / "doc.udr.json"
        path.write_text(doc.model_dump_json())
        return path

    def test_export_to_file_infers_markdown(self, tmp_path: Path) -> None:
        from udr_core.exporters.cli import main as export_main

        src = self._udr_file(tmp_path)
        out = tmp_path / "out.md"
        assert export_main([str(src), "-o", str(out)]) == 0
        text = out.read_text()
        assert "# Golden Sample" in text
        assert "| Name | Value |" in text

    def test_export_stdout_with_explicit_exporter(
        self, tmp_path: Path, capsys
    ) -> None:
        from udr_core.exporters.cli import main as export_main

        src = self._udr_file(tmp_path)
        assert export_main([str(src), "--exporter", "plaintext"]) == 0
        out = capsys.readouterr().out
        assert "The quick brown fox" in out
        assert "<!DOCTYPE" not in out

    def test_export_missing_input(self, tmp_path: Path, capsys) -> None:
        from udr_core.exporters.cli import main as export_main

        code = export_main([str(tmp_path / "nope.json")])
        assert code == 2
        assert "error" in capsys.readouterr().err

    def test_export_invalid_udr(self, tmp_path: Path, capsys) -> None:
        from udr_core.exporters.cli import main as export_main

        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        code = export_main([str(bad), "--exporter", "markdown"])
        assert code == 2

    def test_export_unknown_exporter(self, tmp_path: Path, capsys) -> None:
        from udr_core.exporters.cli import main as export_main

        src = self._udr_file(tmp_path)
        code = export_main([str(src), "--exporter", "docx"])
        assert code == 3
        assert "unknown-exporter" in capsys.readouterr().err
