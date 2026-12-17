# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""OCR processor: extract text from picture items via pluggable engines.

Implements the ``ProcessorPlugin`` contract: ``process`` returns a new
``Document`` (the input is deep-copied, never mutated) with ``TextItem``
outputs carrying ``extraction_method="ocr"`` provenance and a
``TransformationRecord`` appended. OCR engines are injected or resolved
by name; ``pytesseract`` is used only when explicitly installed — it is
never a hard dependency.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from udr_core.assets import resolve_asset_bytes
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem, TextItem
from udr_core.models.provenance import ProvenanceRecord, TransformationRecord


@dataclass(frozen=True)
class OcrLine:
    """One recognized line of text."""

    text: str
    confidence: float | None = None


@runtime_checkable
class OcrEngine(Protocol):
    """OCR engine contract: image bytes -> recognized lines."""

    name: str

    def extract(
        self, image: bytes, *, media_type: str | None = None
    ) -> Sequence[OcrLine]: ...


class TesseractEngine:
    """``pytesseract``-backed engine; imports lazily, never required."""

    name = "tesseract"

    def extract(
        self, image: bytes, *, media_type: str | None = None
    ) -> Sequence[OcrLine]:
        try:
            import pytesseract  # type: ignore[import-not-found]
            from PIL import Image  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "pytesseract/Pillow not installed; install them to enable "
                "the tesseract OCR engine"
            ) from exc
        import io

        pil_image = Image.open(io.BytesIO(image))
        data = pytesseract.image_to_data(
            pil_image, output_type=pytesseract.Output.DICT
        )
        lines: list[OcrLine] = []
        n = len(data.get("text", []))
        confidences: list[float] = []
        current: list[str] = []
        for i in range(n):
            word = (data["text"][i] or "").strip()
            conf = data.get("conf", [])[i] if i < len(data.get("conf", [])) else -1
            try:
                confidence = float(conf) / 100.0 if conf >= 0 else None
            except (TypeError, ValueError):
                confidence = None
            if word:
                current.append(word)
                if confidence is not None:
                    confidences.append(confidence)
            else:
                if current:
                    lines.append(
                        OcrLine(
                            " ".join(current),
                            sum(confidences) / len(confidences)
                            if confidences
                            else None,
                        )
                    )
                    current, confidences = [], []
        if current:
            lines.append(
                OcrLine(
                    " ".join(current),
                    sum(confidences) / len(confidences) if confidences else None,
                )
            )
        return lines


class OcrProcessor:
    """``ProcessorPlugin`` that OCRs ``PictureItem`` assets.

    Options (``Mapping``):

    - ``engine``: engine name to use (default: first registered or
      ``"tesseract"`` when importable).
    - ``min_confidence``: drop lines below this confidence (0..1).
    - ``include_furniture``: also OCR pictures in header/footer layers.
    """

    name = "ocr"

    def __init__(
        self,
        engines: Mapping[str, OcrEngine] | None = None,
        *,
        default_engine: str | None = None,
    ) -> None:
        self._engines: dict[str, OcrEngine] = dict(engines or {})
        self._default_engine = default_engine
        self._tesseract: OcrEngine | None = None
        self._tesseract_checked = False

    # -- engine resolution ---------------------------------------------------

    def _engine(self, name: str | None) -> OcrEngine | None:
        if name is None:
            name = self._default_engine or next(iter(self._engines), "tesseract")
        if name in self._engines:
            return self._engines[name]
        if name == "tesseract":
            if not self._tesseract_checked:
                self._tesseract_checked = True
                try:
                    import PIL  # noqa: F401
                    import pytesseract  # noqa: F401

                    self._tesseract = TesseractEngine()
                except ImportError:
                    self._tesseract = None
            return self._tesseract
        return None

    # -- processing ------------------------------------------------------------

    def process(
        self,
        document: Document,
        *,
        options: Mapping[str, Any] | None = None,
    ) -> Document:
        opts = dict(options or {})
        engine_name = opts.get("engine")
        min_confidence = opts.get("min_confidence")
        include_furniture = bool(opts.get("include_furniture", False))

        result = document.model_copy(deep=True)
        engine = self._engine(engine_name if isinstance(engine_name, str) else None)

        if engine is None:
            result.metadata = {
                **result.metadata,
                "warnings": [
                    *(result.metadata.get("warnings") or []),
                    {
                        "code": "ocr-engine-missing",
                        "message": (
                            "No OCR engine available; install pytesseract "
                            "or register an engine to enable OCR"
                        ),
                    },
                ],
            }
            return result

        assets_by_id = {a.id: a for a in result.assets}
        pictures = [
            item
            for item in result.items
            if isinstance(item, PictureItem)
            and (include_furniture or item.layer == "body")
        ]

        produced: list[UUID] = []
        consumed: list[UUID] = []
        skipped = 0
        for picture in pictures:
            asset = assets_by_id.get(picture.asset_id)
            blob = resolve_asset_bytes(asset) if asset is not None else None
            if blob is None:
                skipped += 1
                continue
            try:
                lines = list(
                    engine.extract(
                        blob,
                        media_type=asset.media_type if asset else None,
                    )
                )
            except Exception as exc:
                result.metadata = {
                    **result.metadata,
                    "warnings": [
                        *(result.metadata.get("warnings") or []),
                        {
                            "code": "ocr-engine-error",
                            "message": f"OCR failed for asset "
                            f"{picture.asset_id!r}: {exc}",
                        },
                    ],
                }
                skipped += 1
                continue
            texts = [
                line.text.strip()
                for line in lines
                if line.text.strip()
                and (
                    min_confidence is None
                    or line.confidence is None
                    or line.confidence >= float(min_confidence)
                )
            ]
            if not texts:
                skipped += 1
                continue
            text_item = self._text_item(
                result, "\n".join(texts), picture, engine.name, lines
            )
            result.items.append(text_item)
            self._insert_after(result, picture.id, text_item.id)
            produced.append(text_item.id)
            consumed.append(picture.id)

        result.transformations.append(
            TransformationRecord(
                plugin_id=f"udr.{self.name}",
                operation="ocr",
                input_item_ids=consumed,
                output_item_ids=produced,
                config_digest=None,
            )
        )
        if skipped:
            result.metadata = {
                **result.metadata,
                "warnings": [
                    *(result.metadata.get("warnings") or []),
                    {
                        "code": "ocr-skipped",
                        "message": f"{skipped} picture(s) produced no text "
                        "or could not be read",
                    },
                ],
            }
        return result

    # -- helpers ----------------------------------------------------------------

    @staticmethod
    def _text_item(
        document: Document,
        text: str,
        picture: PictureItem,
        engine_name: str,
        lines: Sequence[OcrLine],
    ) -> TextItem:
        confidences = [line.confidence for line in lines if line.confidence is not None]
        mean_confidence = (
            sum(confidences) / len(confidences) if confidences else None
        )
        item = TextItem(
            text=text,
            role="other",
            layer=picture.layer,
            metadata={
                "extraction": "ocr",
                "ocr_engine": engine_name,
                "source_picture": str(picture.id),
            },
        )
        source_id = (
            picture.provenance[0].source_id
            if picture.provenance
            else (document.sources[0].id if document.sources else "unknown")
        )
        item.provenance.append(
            ProvenanceRecord(
                source_id=source_id,
                extraction_method="ocr",
                extractor=f"udr.{OcrProcessor.name}",
                extractor_version="0.1.0",
            )
        )
        if mean_confidence is not None:
            item.metadata["mean_confidence"] = round(mean_confidence, 4)
        return item

    @staticmethod
    def _insert_after(
        document: Document, anchor_id: Any, new_id: Any
    ) -> None:
        """Insert ``new_id`` right after ``anchor_id`` in its container."""
        for root_list_name in ("body", "furniture", "unplaced"):
            root_list = getattr(document, root_list_name)
            if anchor_id in root_list:
                root_list.insert(root_list.index(anchor_id) + 1, new_id)
                return
        for item in document.items:
            children = getattr(item, "children", None)
            if children and anchor_id in children:
                children.insert(children.index(anchor_id) + 1, new_id)
                return


__all__ = [
    "OcrEngine",
    "OcrLine",
    "OcrProcessor",
    "TesseractEngine",
]
