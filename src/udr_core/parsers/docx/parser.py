# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""DOCX parser: OOXML package -> structured UDR ``Document``.

Uses ``python-docx`` for package access plus direct XML traversal for
fidelity (tracked changes, fields, drawings, numbering). Security:
the ZIP container is pre-scanned for bombs and required parts before
python-docx touches it; external relationships are never fetched;
embedded objects (OLE) are reported as unsupported, not expanded.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from typing import TYPE_CHECKING, Any, BinaryIO, ClassVar

from docx import Document as DocxDocument
from pydantic import BaseModel

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import DocumentItem, TextItem
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.docx.blocks import (
    _ListContext,
    convert_body,
    convert_comments,
)
from udr_core.parsers.docx.headers import (
    convert_headers_footers,
    convert_notes,
)
from udr_core.parsers.docx.numbering import Numbering
from udr_core.parsers.docx.options import DocxOptions
from udr_core.parsers.docx.sections import (
    iter_section_props,
    section_metadata,
)
from udr_core.parsers.docx.styles import StyleMap

if TYPE_CHECKING:
    pass

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_COMPRESSION_RATIO = 100


@dataclass
class _State:
    options: DocxOptions
    context: ParserContext
    source_id: str
    extractor: str
    extractor_version: str
    items: list[DocumentItem] = field(default_factory=list)
    assets: dict[str, Asset] = field(default_factory=dict)
    assets_by_part: dict[str, Asset] = field(default_factory=dict)
    body: list[Any] = field(default_factory=list)
    furniture: list[Any] = field(default_factory=list)
    section_stack: list[Any] = field(default_factory=list)
    open_lists: dict[int, _ListContext] = field(default_factory=dict)
    pending_page_break: bool = False
    comment_anchors: dict[str, int] = field(default_factory=dict)
    footnote_labels: dict[str, str] = field(default_factory=dict)
    endnote_labels: dict[str, str] = field(default_factory=dict)
    section_breaks: list[int] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)
    _warned: set[str] = field(default_factory=set)
    style_map: StyleMap = field(default_factory=lambda: StyleMap(None))
    numbering: Numbering = field(default_factory=Numbering)

    def warn(self, code: str, message: str) -> None:
        key = f"{code}:{message}"
        if key in self._warned:
            return
        self._warned.add(key)
        self.warnings.append({"code": code, "message": message})

    def warn_once(self, code: str, message: str) -> None:
        if code in self._warned:
            return
        self._warned.add(code)
        self.warnings.append({"code": code, "message": message})


class DocxParser(BaseParser):
    """Parse ``.docx`` (OOXML WordprocessingML) into a ``Document``.

    Mapping highlights: ``Heading N``/``outlineLvl`` -> ``SectionItem``
    hierarchy, paragraphs -> ``TextItem`` with ``TextRun`` formatting
    (bold/italic/underline/strike/links/inline images), ``w:tbl`` ->
    ``TableItem`` with spans and header rows, ``w:numPr`` -> nested
    ``GroupItem(role=list)``, headers/footers -> furniture, footnotes/
    endnotes -> ``role="footnote"`` items, comments -> ``udr.docx``
    extensions, tracked changes per ``options.revisions``. Section
    geometry is preserved in ``metadata.sections``; no page bounding
    boxes are invented.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="docx",
        version="0.1.0",
        media_types=[
            "application/vnd.openxmlformats-officedocument"
            ".wordprocessingml.document",
        ],
        extensions=[".docx"],
        priority=10,
        description="WordprocessingML (DOCX) ingestion",
    )
    options_model: ClassVar[type[BaseModel]] = DocxOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, DocxOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data, media_type=self.metadata.media_types[0]
        )

        self._check_container(data, context)

        try:
            document = DocxDocument(BytesIO(data))
        except Exception as exc:
            raise self.fail(
                "parse-error",
                f"Could not open DOCX package: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

        state = _State(
            options=options,
            context=context,
            source_id=source_record.id,
            extractor=self.metadata.name,
            extractor_version=self.metadata.version,
        )
        state.style_map = self._load_styles(document)
        state.numbering = self._load_numbering(document)

        if context.registry is not None:
            from udr_core.parsers.docx.extensions import register_docx_extensions

            register_docx_extensions(context.registry)

        convert_body(document, state)
        if options.extract_headers_footers:
            convert_headers_footers(
                document, state,
                style_map=state.style_map, numbering=state.numbering,
            )
        convert_notes(document, state, kind="footnote")
        convert_notes(document, state, kind="endnote")
        convert_comments(document, state)

        sections = [
            section_metadata(sect, index)
            for index, sect in enumerate(
                iter_section_props(document.element)
            )
        ]

        title = self._title(document, state)
        language = self._language(document)

        metadata: dict[str, Any] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
        }
        if sections:
            metadata["sections"] = sections
        if state.section_breaks:
            metadata["section_break_paragraphs"] = state.section_breaks
        if state.warnings:
            metadata["warnings"] = state.warnings

        return Document(
            title=title,
            language=language,
            metadata=metadata,
            sources=[source_record],
            assets=sorted(state.assets.values(), key=lambda a: a.id),
            items=state.items,
            body=state.body,
            furniture=state.furniture,
        )

    # -- package inspection ------------------------------------------------

    def _check_container(self, data: bytes, context: ParserContext) -> None:
        """Reject non-ZIP, encrypted, and bomb-like containers early."""
        if data[:8] == OLE_MAGIC:
            raise self.fail(
                "encrypted",
                "DOCX is encrypted (OLE compound container); "
                "password-protected files are not supported",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        if not zipfile.is_zipfile(BytesIO(data)):
            raise self.fail(
                "parse-error",
                "Not a ZIP-based OOXML package",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                infos = archive.infolist()
                names = {info.filename for info in infos}
                if "word/document.xml" not in names:
                    raise self.fail(
                        "not-docx",
                        "ZIP package has no word/document.xml",
                        context=context,
                        phase="inspect",
                        recoverable=False,
                    )
                total = 0
                for info in infos:
                    total += info.file_size
                    if (
                        info.compress_size > 0
                        and info.file_size > 32 * 1024 * 1024
                        and info.file_size / info.compress_size
                        > MAX_COMPRESSION_RATIO
                    ):
                        raise self.fail(
                            "archive-bomb",
                            f"Suspicious compression ratio in {info.filename!r}",
                            context=context,
                            phase="inspect",
                            recoverable=False,
                        )
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise self.fail(
                        "archive-too-large",
                        f"Uncompressed content exceeds "
                        f"{MAX_UNCOMPRESSED_BYTES} bytes",
                        context=context,
                        phase="inspect",
                        recoverable=False,
                    )
        except zipfile.BadZipFile as exc:
            raise self.fail(
                "parse-error",
                f"Corrupt ZIP container: {exc}",
                context=context,
                phase="inspect",
                recoverable=False,
            ) from exc

    def _load_styles(self, document: Any) -> StyleMap:
        part = _find_part(document, "/word/styles.xml")
        element = getattr(part, "element", None) if part is not None else None
        return StyleMap(element)

    def _load_numbering(self, document: Any) -> Numbering:
        part = _find_part(document, "/word/numbering.xml")
        return Numbering.from_part(part)

    @staticmethod
    def _title(document: Any, state: _State) -> str | None:
        try:
            props = document.core_properties
            title = getattr(props, "title", None)
            if isinstance(title, str) and title.strip():
                return title.strip()
        except Exception:
            pass
        # Section titles (Heading 1 etc.) are the strongest candidates.
        for item in state.items:
            from udr_core.models.elements import SectionItem

            if isinstance(item, SectionItem) and item.title:
                if item.title.strip():
                    return item.title.strip()
        for item in state.items:
            if isinstance(item, TextItem) and item.layer == "body":
                if item.role in ("heading", "title") and item.text.strip():
                    return item.text.strip()
        for item in state.items:
            if isinstance(item, TextItem) and item.layer == "body":
                if item.text.strip():
                    return item.text.strip()
        return None

    @staticmethod
    def _language(document: Any) -> str | None:
        try:
            value = document.core_properties.language
        except Exception:
            return None
        return value if isinstance(value, str) and value.strip() else None


def _find_part(document: Any, partname: str) -> Any | None:
    package = getattr(getattr(document, "part", None), "package", None)
    if package is None:
        return None
    for part in getattr(package, "parts", []):
        if str(getattr(part, "partname", "")) == partname:
            return part
    return None
