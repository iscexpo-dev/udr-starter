# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import BinaryIO, ClassVar

import pytest
from pydantic import BaseModel

from udr_core import Document
from udr_core.parsers import (
    BaseParser,
    ParseError,
    ParserContext,
    ParserMetadata,
    ParserOptions,
    ParserRegistry,
)
from udr_core.parsers.cli import main as convert_main
from udr_core.parsers.plaintext import PlainTextParser


def parse_text(text: str, **kwargs) -> Document:
    registry = ParserRegistry.builtin()
    return registry.parse(
        io.BytesIO(text.encode()),
        source_name=kwargs.pop("source_name", "notes.txt"),
        **kwargs,
    )


class TestPlainTextParser:
    def test_paragraphs_become_text_items(self) -> None:
        doc = parse_text("First paragraph.\n\nSecond paragraph.\n\nThird.")
        assert doc.title == "First paragraph."
        assert len(doc.items) == 3
        assert [item.text for item in doc.items] == [  # type: ignore[attr-defined]
            "First paragraph.",
            "Second paragraph.",
            "Third.",
        ]
        assert len(doc.body) == 3
        assert doc.sources[0].media_type == "text/plain"
        assert doc.sources[0].sha256 is not None

    def test_provenance_spans_resolve(self) -> None:
        doc = parse_text("Alpha.\n\nBeta.")
        for item in doc.items:
            record = item.provenance[0]
            assert record.source_id == doc.sources[0].id
            assert record.extraction_method == "text"
            assert record.extractor == "plaintext"
            assert record.source_span is not None
            span = record.source_span
            assert doc.sources[0].id
            # span must point into the original text
            source_text = "Alpha.\n\nBeta."
            assert source_text[span.start : span.end].strip() == item.text  # type: ignore[attr-defined]

    def test_single_block_no_trailing_newline(self) -> None:
        doc = parse_text("Only one block")
        assert len(doc.items) == 1
        assert doc.title == "Only one block"

    def test_empty_document_is_valid(self) -> None:
        doc = parse_text("")
        assert doc.items == []
        assert doc.body == []
        assert doc.sources

    def test_a_document_renders_through_theme(self) -> None:
        doc = parse_text("Rendered paragraph.")
        from udr_core.theme import render_html

        theme = Path(__file__).resolve().parents[1] / "themes" / "default"
        html = render_html(doc, theme)
        assert "Rendered paragraph." in html


class TestRegistry:
    def test_builtin_registry_has_plaintext(self) -> None:
        registry = ParserRegistry.builtin()
        names = [p.metadata.name for p in registry.parsers()]
        assert names == [
            "docx", "epub", "html", "image", "markdown", "odt", "pdf",
            "plaintext", "pptx", "xlsx",
        ]

    def test_select_by_extension(self) -> None:
        registry = ParserRegistry.builtin()
        parser = registry.select(source_name="doc.txt")
        assert parser.metadata.name == "plaintext"

    def test_select_by_media_type(self) -> None:
        registry = ParserRegistry.builtin()
        parser = registry.select(source_name="noext", media_type="text/plain")
        assert parser.metadata.name == "plaintext"

    def test_select_by_explicit_name(self) -> None:
        registry = ParserRegistry.builtin()
        parser = registry.select(source_name="x.bin", parser_name="plaintext")
        assert parser.metadata.name == "plaintext"

    def test_unknown_parser_name(self) -> None:
        registry = ParserRegistry.builtin()
        with pytest.raises(ParseError) as excinfo:
            registry.select(source_name="x.txt", parser_name="nope")
        assert excinfo.value.code == "unknown-parser"
        assert excinfo.value.phase == "select"

    def test_no_parser_for_unknown_type(self) -> None:
        registry = ParserRegistry.builtin()
        with pytest.raises(ParseError) as excinfo:
            registry.select(source_name="x.weird", media_type="application/x-weird")
        assert excinfo.value.code == "no-parser"

    def test_deterministic_selection_with_priority(self) -> None:
        class LowParser(PlainTextParser):
            metadata = ParserMetadata(
                name="low", media_types=["text/plain"], priority=1
            )

        class HighParser(PlainTextParser):
            metadata = ParserMetadata(
                name="aaa-high", media_types=["text/plain"], priority=10
            )

        registry = ParserRegistry([LowParser(), HighParser()])
        for _ in range(3):
            selected = registry.select(
                source_name="x", media_type="text/plain"
            )
            assert selected.metadata.name == "aaa-high"

    def test_duplicate_registration_rejected(self) -> None:
        registry = ParserRegistry([PlainTextParser()])
        with pytest.raises(ValueError, match="already registered"):
            registry.register(PlainTextParser())
        registry.register(PlainTextParser(), replace=True)

    def test_invalid_options_raise_parse_error(self) -> None:
        registry = ParserRegistry.builtin()
        with pytest.raises(ParseError) as excinfo:
            registry.parse(
                io.BytesIO(b"hi"),
                source_name="x.txt",
                options={"encoding": "utf-8", "bogus": 1},
            )
        assert excinfo.value.code == "invalid-options"
        assert excinfo.value.recoverable is True

    def test_options_model_instance_accepted(self) -> None:
        from udr_core.parsers.plaintext import PlainTextOptions

        registry = ParserRegistry.builtin()
        doc = registry.parse(
            io.BytesIO("héllo".encode("utf-16")),
            source_name="x.txt",
            options=PlainTextOptions(encoding="utf-16"),
        )
        assert doc.items[0].text == "héllo"  # type: ignore[attr-defined]

    def test_parser_exception_wrapped(self) -> None:
        class BoomParser(PlainTextParser):
            metadata = ParserMetadata(name="boom", extensions=[".boom"])

            def parse(self, source, *, options, context):  # type: ignore[override]
                raise RuntimeError("kaput")

        registry = ParserRegistry([BoomParser()])
        with pytest.raises(ParseError) as excinfo:
            registry.parse(io.BytesIO(b"x"), source_name="x.boom")
        assert excinfo.value.code == "parser-error"
        assert excinfo.value.parser == "boom"
        assert "kaput" in excinfo.value.message
        assert excinfo.value.recoverable is False

    def test_non_document_result_rejected(self) -> None:
        class BadParser(PlainTextParser):
            metadata = ParserMetadata(name="bad", extensions=[".bad"])

            def parse(self, source, *, options, context):  # type: ignore[override]
                return {"not": "a document"}  # type: ignore[return-value]

        registry = ParserRegistry([BadParser()])
        with pytest.raises(ParseError) as excinfo:
            registry.parse(io.BytesIO(b"x"), source_name="x.bad")
        assert excinfo.value.code == "invalid-result"

    def test_custom_parser_without_core_changes(self, tmp_path: Path) -> None:
        """A third-party-style parser registers and parses independently."""

        class ReversedOptions(ParserOptions):
            pass

        class ReversedParser(BaseParser):
            metadata: ClassVar[ParserMetadata] = ParserMetadata(
                name="reversed",
                extensions=[".rev"],
                media_types=["application/x-rev"],
            )
            options_model: ClassVar[type[BaseModel]] = ReversedOptions

            def parse(
                self,
                source: BinaryIO,
                *,
                options: BaseModel,
                context: ParserContext,
            ) -> Document:
                from udr_core.models.elements import TextItem
                from udr_core.models.provenance import Source

                data = self.read_source(source, context)
                text = data.decode("utf-8")[::-1]
                src = Source(id="rev:1", filename=context.source_name)
                item = TextItem(
                    text=text,
                    provenance=[self.provenance(src.id, method="reverse")],
                )
                return Document(
                    sources=[src], items=[item], body=[item.id]
                )

        registry = ParserRegistry([ReversedParser()])
        doc = registry.parse(
            io.BytesIO(b"abc"), source_name="x.rev"
        )
        assert doc.items[0].text == "cba"  # type: ignore[attr-defined]
        assert doc.items[0].provenance[0].extraction_method == "reverse"


class TestParseErrorContract:
    def test_fields_and_serialization(self) -> None:
        error = ParseError(
            code="x",
            message="m",
            parser="p",
            phase="read",
            source="s.txt",
            page_number=3,
            recoverable=True,
            details={"k": "v"},
        )
        payload = error.to_dict()
        assert payload == {
            "code": "x",
            "message": "m",
            "parser": "p",
            "phase": "read",
            "source": "s.txt",
            "page_number": 3,
            "recoverable": True,
            "details": {"k": "v"},
        }
        assert str(error) == "m"

    def test_no_traceback_in_contract(self) -> None:
        registry = ParserRegistry.builtin()
        with pytest.raises(ParseError) as excinfo:
            registry.parse(io.BytesIO(b"\xff\xfe"), source_name="x.txt")
        # utf-8 strict decode of \xff\xfe fails -> decode-error, structured
        assert excinfo.value.code == "decode-error"
        assert excinfo.value.phase == "decode"
        assert excinfo.value.recoverable is True


class TestCli:
    def test_convert_success_stdout(self, tmp_path: Path, capsys) -> None:
        src = tmp_path / "doc.txt"
        src.write_text("Hello world.\n\nSecond.")
        code = convert_main([str(src)])
        assert code == 0
        out = capsys.readouterr().out
        doc = Document.model_validate(json.loads(out))
        assert doc.title == "Hello world."

    def test_convert_output_file(self, tmp_path: Path) -> None:
        src = tmp_path / "doc.txt"
        src.write_text("Body text.")
        out = tmp_path / "out.udr.json"
        code = convert_main([str(src), "-o", str(out)])
        assert code == 0
        assert json.loads(out.read_text())["title"] == "Body text."

    def test_convert_missing_input(self, tmp_path: Path, capsys) -> None:
        code = convert_main([str(tmp_path / "nope.txt")])
        assert code == 2
        assert "not found" in capsys.readouterr().err

    def test_convert_no_parser(self, tmp_path: Path, capsys) -> None:
        src = tmp_path / "doc.weird"
        src.write_bytes(b"not a known format")
        code = convert_main([str(src)])
        assert code == 3
        err = capsys.readouterr().err
        payload = json.loads(err.split(": error: ", 1)[1])
        assert payload["code"] == "no-parser"

    def test_convert_explicit_parser(self, tmp_path: Path) -> None:
        src = tmp_path / "weird.bin"
        src.write_text("Forced parse.")
        out = tmp_path / "out.json"
        code = convert_main([str(src), "--parser", "plaintext", "-o", str(out)])
        assert code == 0
        assert "Forced parse." in out.read_text()

    def test_convert_bad_options_json(self, tmp_path: Path, capsys) -> None:
        src = tmp_path / "doc.txt"
        src.write_text("x")
        code = convert_main([str(src), "--options", "{bad json"])
        assert code == 2

    def test_convert_options_rejected_by_schema(self, tmp_path: Path, capsys) -> None:
        src = tmp_path / "doc.txt"
        src.write_text("x")
        code = convert_main(
            [str(src), "--options", json.dumps({"nope": 1})]
        )
        assert code == 3
        payload = json.loads(capsys.readouterr().err.split(": error: ", 1)[1])
        assert payload["code"] == "invalid-options"
