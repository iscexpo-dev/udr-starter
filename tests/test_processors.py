# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.7 processor infrastructure + OCR."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem, SectionItem, TextItem
from udr_core.models.provenance import Source
from udr_core.processors import OcrProcessor, ProcessorRegistry
from udr_core.processors.ocr import OcrLine
from udr_core.processors.registry import ProcessorError

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE"
    "hQGAhKmMIQAAAABJRU5ErkJggg=="
)


class FakeEngine:
    name = "fake"

    def __init__(self, lines: list[OcrLine] | None = None) -> None:
        self.lines = lines if lines is not None else [
            OcrLine("hello world", 0.9),
            OcrLine("second line", 0.8),
        ]
        self.calls: list[bytes] = []

    def extract(self, image: bytes, *, media_type: str | None = None):
        self.calls.append(image)
        return self.lines


def make_doc(*, asset_uri: str | None = None) -> Document:
    """One-picture document: PictureItem in body referencing an asset."""
    asset = Asset(
        id="asset-1",
        uri=asset_uri
        if asset_uri is not None
        else f"data:image/png;base64,{PNG_B64}",
        media_type="image/png",
        filename="pic.png",
    )
    picture = PictureItem(asset_id=asset.id)
    source = Source(id="src-1", filename="doc.epub")
    return Document(
        title="scan",
        sources=[source],
        assets=[asset],
        items=[picture],
        body=[picture.id],
    )


class TestOcrProcessor:
    def test_emits_text_item_with_provenance(self) -> None:
        engine = FakeEngine()
        processor = OcrProcessor(engines={"fake": engine})
        doc = make_doc()
        result = processor.process(doc, options={"engine": "fake"})

        texts = [i for i in result.items if isinstance(i, TextItem)]
        assert len(texts) == 1
        assert texts[0].text == "hello world\nsecond line"
        assert texts[0].role == "other"
        prov = texts[0].provenance[0]
        assert prov.extraction_method == "ocr"
        assert prov.source_id == "src-1"
        # Inserted right after the picture in body order.
        assert result.body[0].__class__ is not str
        kinds = [
            next(i for i in result.items if i.id == bid).kind
            for bid in result.body
        ]
        assert kinds == ["picture", "text"]

    def test_transformation_record_appended(self) -> None:
        processor = OcrProcessor(engines={"fake": FakeEngine()})
        result = processor.process(make_doc(), options={"engine": "fake"})
        assert len(result.transformations) == 1
        record = result.transformations[0]
        assert record.plugin_id == "udr.ocr"
        assert record.operation == "ocr"
        assert len(record.input_item_ids) == 1
        assert len(record.output_item_ids) == 1

    def test_input_document_not_mutated(self) -> None:
        processor = OcrProcessor(engines={"fake": FakeEngine()})
        doc = make_doc()
        original_items = len(doc.items)
        processor.process(doc, options={"engine": "fake"})
        assert len(doc.items) == original_items
        assert len(doc.transformations) == 0

    def test_engine_receives_image_bytes(self) -> None:
        engine = FakeEngine()
        processor = OcrProcessor(engines={"fake": engine})
        processor.process(make_doc(), options={"engine": "fake"})
        assert engine.calls == [base64.b64decode(PNG_B64)]

    def test_file_asset_resolution(self, tmp_path: Path) -> None:
        image = tmp_path / "scan.png"
        image.write_bytes(base64.b64decode(PNG_B64))
        engine = FakeEngine([OcrLine("file text", 0.95)])
        processor = OcrProcessor(engines={"fake": engine})
        result = processor.process(
            make_doc(asset_uri=str(image)), options={"engine": "fake"}
        )
        texts = [i for i in result.items if isinstance(i, TextItem)]
        assert texts and texts[0].text == "file text"
        assert texts[0].metadata["mean_confidence"] == pytest.approx(0.95)

    def test_remote_asset_never_fetched(self) -> None:
        engine = FakeEngine()
        processor = OcrProcessor(engines={"fake": engine})
        doc = make_doc(asset_uri="https://example.com/x.png")
        result = processor.process(doc, options={"engine": "fake"})
        assert engine.calls == []
        assert not any(isinstance(i, TextItem) for i in result.items)
        warnings = result.metadata.get("warnings", [])
        assert any(w["code"] == "ocr-skipped" for w in warnings)

    def test_no_engine_warns(self) -> None:
        processor = OcrProcessor()  # no engines; tesseract not installed
        result = processor.process(make_doc())
        warnings = result.metadata.get("warnings", [])
        assert any(w["code"] == "ocr-engine-missing" for w in warnings)
        assert not any(isinstance(i, TextItem) for i in result.items)

    def test_unknown_engine_name_warns(self) -> None:
        processor = OcrProcessor(engines={"fake": FakeEngine()})
        result = processor.process(make_doc(), options={"engine": "nope"})
        warnings = result.metadata.get("warnings", [])
        assert any(w["code"] == "ocr-engine-missing" for w in warnings)

    def test_engine_error_is_warning(self) -> None:
        class Boom:
            name = "boom"

            def extract(self, image, *, media_type=None):
                raise RuntimeError("engine exploded")

        processor = OcrProcessor(engines={"boom": Boom()})
        result = processor.process(make_doc(), options={"engine": "boom"})
        warnings = result.metadata.get("warnings", [])
        assert any(w["code"] == "ocr-engine-error" for w in warnings)

    def test_min_confidence_filters(self) -> None:
        engine = FakeEngine(
            [OcrLine("good", 0.9), OcrLine("bad", 0.3), OcrLine("unknown", None)]
        )
        processor = OcrProcessor(engines={"fake": engine})
        result = processor.process(
            make_doc(), options={"engine": "fake", "min_confidence": 0.5}
        )
        texts = [i for i in result.items if isinstance(i, TextItem)]
        assert texts[0].text == "good\nunknown"

    def test_empty_ocr_result_skips(self) -> None:
        engine = FakeEngine([OcrLine("   ", 0.9)])
        processor = OcrProcessor(engines={"fake": engine})
        result = processor.process(make_doc(), options={"engine": "fake"})
        assert not any(isinstance(i, TextItem) for i in result.items)
        warnings = result.metadata.get("warnings", [])
        assert any(w["code"] == "ocr-skipped" for w in warnings)

    def test_ocr_inside_section_children(self) -> None:
        """Text item lands inside the section that owns the picture."""
        asset = Asset(
            id="a1",
            uri=f"data:image/png;base64,{PNG_B64}",
            media_type="image/png",
        )
        picture = PictureItem(asset_id="a1")
        section = SectionItem(title="Ch", level=1, children=[picture.id])
        doc = Document(
            sources=[Source(id="s")],
            assets=[asset],
            items=[picture, section],
            body=[section.id],
        )
        processor = OcrProcessor(engines={"fake": FakeEngine([OcrLine("x")])})
        result = processor.process(doc, options={"engine": "fake"})
        section_out = next(i for i in result.items if isinstance(i, SectionItem))
        kinds = [
            next(i for i in result.items if i.id == cid).kind
            for cid in section_out.children
        ]
        assert kinds == ["picture", "text"]


class TestProcessorRegistry:
    def test_builtin_has_ocr(self) -> None:
        registry = ProcessorRegistry.builtin()
        assert registry.processors() == ("ocr",)

    def test_process_default_single_processor(self) -> None:
        registry = ProcessorRegistry.builtin()
        result = registry.process(make_doc())
        # No engine installed -> warning, but still a Document.
        assert isinstance(result, Document)

    def test_unknown_processor(self) -> None:
        registry = ProcessorRegistry.builtin()
        with pytest.raises(ProcessorError) as excinfo:
            registry.process(make_doc(), processor_name="nope")
        assert excinfo.value.code == "unknown-processor"

    def test_ambiguous_without_name(self) -> None:
        class Dummy:
            name = "dummy"

            def process(self, document, *, options=None):
                return document

        registry = ProcessorRegistry((OcrProcessor(engines={}), Dummy()))
        with pytest.raises(ProcessorError) as excinfo:
            registry.process(make_doc())
        assert excinfo.value.code == "processor-required"
