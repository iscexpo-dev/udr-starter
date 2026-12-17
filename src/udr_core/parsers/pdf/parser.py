"""PDF parser: tolerant PDF -> structured UDR ``Document``.

Uses ``pypdf`` for text extraction with positions. Geometry is
reconstructed into paragraph blocks; font-size outliers become heading
``TextItem``s. Repeated text in page margin bands becomes furniture
(``header``/``footer`` layers). Scanned/image-only PDFs produce a
document with ``Page`` records, provenance, and a structured
``no-text-layer`` warning instead of fabricated content.
"""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from typing import BinaryIO, ClassVar, Literal
from uuid import uuid4

from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from udr_core.models.document import Document
from udr_core.models.elements import TextItem
from udr_core.models.inline import TextRun
from udr_core.models.layout import BoundingBox, LayoutReference, Page
from udr_core.models.provenance import ProvenanceRecord
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.pdf.extract import (
    Block,
    blocks_for_page,
    document_median_size,
    extract_fragments,
    heading_level,
    margin_band,
    normalize_margin_text,
)
from udr_core.parsers.pdf.options import PdfOptions


class PdfParser(BaseParser):
    """Parse PDF into a structured ``Document``.

    Text fragments become ``TextItem``s with ``LayoutReference``
    bounding boxes (points, top-left origin) and ``source_page``
    provenance. Tables are not detected by the extractor; tabular
    content degrades to text-flow paragraphs (documented fallback).
    Nothing is fetched or rendered; encrypted PDFs that cannot be
    opened with an empty password raise ``ParseError``.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="pdf",
        version="0.1.0",
        media_types=["application/pdf"],
        extensions=[".pdf"],
        priority=10,
        description="PDF text extraction with geometric layout",
    )
    options_model: ClassVar[type[BaseModel]] = PdfOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, PdfOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data, media_type="application/pdf"
        )

        try:
            reader = PdfReader(BytesIO(data), strict=False)
        except PdfReadError as exc:
            raise self.fail(
                "parse-error",
                f"Could not read PDF: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc
        except Exception as exc:
            raise self.fail(
                "parse-error",
                f"PDF parser failed: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

        if reader.is_encrypted:
            try:
                unlocked = bool(reader.decrypt(""))
            except Exception:
                unlocked = False
            if not unlocked:
                raise self.fail(
                    "encrypted",
                    "PDF is encrypted and the empty password did not unlock it",
                    context=context,
                    phase="parse",
                    recoverable=False,
                )

        try:
            page_count = len(reader.pages)
        except Exception as exc:
            raise self.fail(
                "parse-error",
                f"Could not read page tree: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

        warnings: list[dict[str, str]] = []
        truncated = page_count > options.max_pages
        if truncated:
            warnings.append(
                {
                    "code": "page-limit",
                    "message": (
                        f"Document has {page_count} pages; only the first "
                        f"{options.max_pages} were parsed"
                    ),
                }
            )

        pages: list[Page] = []
        all_blocks: list[Block] = []
        for index in range(min(page_count, options.max_pages)):
            page = reader.pages[index]
            rotation = int(getattr(page, "rotation", 0) or 0)
            if rotation not in (0, 90, 180, 270):
                rotation = 0
            fragments, width, height = extract_fragments(page)
            if rotation in (90, 270):
                width, height = height, width
            page_record = Page(
                id=uuid4(),
                page_number=index + 1,
                width=width,
                height=height,
                unit="pt",
                coordinate_origin="top-left",
                rotation=rotation,
            )
            pages.append(page_record)
            all_blocks.extend(
                blocks_for_page(
                    fragments,
                    page_index=index,
                    page_number=index + 1,
                    page_width=width,
                    page_height=height,
                )
            )

        median_size = document_median_size(all_blocks)
        repeated = self._repeated_margin_texts(all_blocks, options)

        items: list[TextItem] = []
        body_ids = []
        furniture_ids = []
        title: str | None = self._metadata_title(reader)

        for block in all_blocks:
            item = self._block_to_item(
                block,
                pages=pages,
                source_id=source_record.id,
                median_size=median_size,
                repeated=repeated,
                options=options,
            )
            if item is None:
                continue
            items.append(item)
            if item.layer == "body":
                body_ids.append(item.id)
                if (
                    title is None
                    and item.role == "heading"
                    and item.text.strip()
                ):
                    title = item.text.strip()
            else:
                furniture_ids.append(item.id)
            if title is None and item.layer == "body" and item.text.strip():
                title = item.text.strip()

        if not any(block.text.strip() for block in all_blocks):
            warnings.append(
                {
                    "code": "no-text-layer",
                    "message": (
                        "No extractable text found; the document may be "
                        "scanned or image-only (OCR is a processor, not "
                        "the parser)"
                    ),
                }
            )

        metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
        }
        if warnings:
            metadata["warnings"] = warnings

        return Document(
            title=title,
            metadata=metadata,
            sources=[source_record],
            pages=pages,
            items=items,
            body=body_ids,
            furniture=furniture_ids,
        )

    # -- margin furniture -------------------------------------------------

    def _repeated_margin_texts(
        self, blocks: list[Block], options: PdfOptions
    ) -> dict[str, set[str]]:
        """Find margin-band texts repeated on enough pages."""
        if not options.repeated_margins:
            return {}
        sightings: dict[str, dict[str, set[int]]] = {
            "header": defaultdict(set),
            "footer": defaultdict(set),
        }
        for block in blocks:
            band = margin_band(
                block, block.page_height, options.margin_fraction
            )
            if band is None:
                continue
            signature = normalize_margin_text(block.text)
            if signature:
                sightings[band][signature].add(block.page_number)
        repeated: dict[str, set[str]] = {}
        for band, texts in sightings.items():
            repeated[band] = {
                signature
                for signature, pages_seen in texts.items()
                if len(pages_seen) >= options.min_repeat_pages
            }
        return repeated

    # -- item construction -------------------------------------------------

    def _block_to_item(
        self,
        block: Block,
        *,
        pages: list[Page],
        source_id: str,
        median_size: float,
        repeated: dict[str, set[str]],
        options: PdfOptions,
    ) -> TextItem | None:
        text = block.text.strip("\n")
        if not text.strip():
            return None

        page = pages[block.page_index]
        layer = "body"
        band = margin_band(block, block.page_height, options.margin_fraction)
        if band is not None:
            signature = normalize_margin_text(block.text)
            if signature in repeated.get(band, set()):
                layer = band

        level = heading_level(block.font_size, median_size)
        role: Literal["heading", "paragraph", "other"]
        if layer != "body":
            role = "other"
        else:
            role = "heading" if level is not None else "paragraph"

        runs = self._block_runs(block) if block.styled else None
        item = TextItem(
            text=text,
            role=role,
            heading_level=level if layer == "body" else None,
            runs=runs,
            layer=layer,
            layout=[
                LayoutReference(
                    page_id=page.id,
                    bbox=BoundingBox(
                        x=block.x,
                        y=block.y,
                        width=block.width,
                        height=block.height,
                    ),
                    coordinate_space="page",
                    unit="pt",
                    reading_order=block.page_index,
                )
            ],
            provenance=[
                ProvenanceRecord(
                    source_id=source_id,
                    source_page=block.page_number,
                    extraction_method="pdf",
                    extractor=self.metadata.name,
                    extractor_version=self.metadata.version,
                )
            ],
            metadata={
                "source_rect": {
                    "x": block.x,
                    "y": block.y,
                    "width": block.width,
                    "height": block.height,
                }
            },
        )
        return item

    @staticmethod
    def _block_runs(block: Block) -> list[TextRun] | None:
        """Merge styled segments into ``TextRun``s (plain otherwise)."""
        runs: list[TextRun] = []
        for seg_text, bold, italic in block.segments:
            if not seg_text:
                continue
            if (
                runs
                and runs[-1].bold == bold
                and runs[-1].italic == italic
                and runs[-1].text
            ):
                runs[-1].text += seg_text
            else:
                runs.append(TextRun(text=seg_text, bold=bold, italic=italic))
        if not runs:
            return None
        if all(
            not run.bold and not run.italic and not run.code
            and run.link is None and run.image is None
            and run.footnote is None and run.strike is False
            for run in runs
        ):
            return None
        return runs

    @staticmethod
    def _metadata_title(reader: PdfReader) -> str | None:
        try:
            metadata = reader.metadata
        except Exception:
            return None
        if metadata is None:
            return None
        title = getattr(metadata, "title", None)
        if isinstance(title, str) and title.strip():
            return title.strip()
        return None
