# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""EPUB parser: OCF container -> OPF spine -> per-chapter HTML -> UDR.

Reading order comes from the OPF spine. Each spine item is parsed by
``HtmlParser`` with ``base_url`` set to its package path so relative
asset references resolve inside the archive; the resulting items are
nested under a per-chapter ``SectionItem``. OPF metadata maps to
``Document`` fields and embedded members become ``Asset`` records.
Nothing is ever fetched from the network.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, BinaryIO, ClassVar

from pydantic import BaseModel

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import DocumentItem, SectionItem
from udr_core.models.provenance import ProvenanceRecord, Source
from udr_core.parsers.base import (
    BaseParser,
    ParseError,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.epub.assets import (
    ZIP_MEMBER_ERRORS,
    materialize,
    media_type_for,
    member_for_uri,
)
from udr_core.parsers.epub.ocf import (
    CONTAINER_MEMBER,
    XHTML_MEDIA_TYPES,
    ManifestItem,
    OpfDocument,
    container_opf_path,
    member_path,
    parse_opf,
)
from udr_core.parsers.epub.options import EpubOptions
from udr_core.parsers.epub.toc import (
    parse_nav_document,
    parse_ncx,
    resolve_member,
)
from udr_core.parsers.epub.xml import parse_xml
from udr_core.parsers.html import HtmlParser
from udr_core.parsers.html.options import HtmlOptions

MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_COMPRESSION_RATIO = 100


@dataclass
class _Warnings:
    items: list[dict[str, str]] = field(default_factory=list)

    def add(self, code: str, message: str) -> None:
        self.items.append({"code": code, "message": message})


class EpubParser(BaseParser):
    """Parse EPUB (OCF) packages into a structured ``Document``.

    The OPF spine defines reading order; each spine item is converted by
    the HTML parser and wrapped in a ``SectionItem`` (chapter) unless
    ``options.chapter_sections`` is disabled. OPF metadata (title,
    language, creators, publisher, identifier, date) maps to the
    document envelope; the cover image becomes an ``Asset``. Package
    members are never fetched externally.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="epub",
        version="0.1.0",
        media_types=["application/epub+zip"],
        extensions=[".epub"],
        priority=10,
        description="EPUB (OCF) ingestion via per-chapter HTML parsing",
    )
    options_model: ClassVar[type[BaseModel]] = EpubOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, EpubOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data, media_type=self.metadata.media_types[0]
        )
        warnings = _Warnings()

        infos = self._check_container(data, context, warnings)
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise self.fail(
                "parse-error",
                f"Corrupt ZIP container: {exc}",
                context=context,
                phase="inspect",
                recoverable=False,
            ) from exc

        try:
            loaded = self._load_opf(archive, context, warnings)
            if loaded is None:
                raise self.fail(
                    "not-epub",
                    "Package has no readable OPF document",
                    context=context,
                    phase="inspect",
                    recoverable=False,
                )
            opf_path, opf = loaded
            return self._build_document(
                archive,
                opf_path=opf_path,
                opf=opf,
                member_count=len(infos),
                options=options,
                context=context,
                source_record=source_record,
                warnings=warnings,
            )
        finally:
            archive.close()

    # -- container inspection ----------------------------------------------

    def _check_container(
        self,
        data: bytes,
        context: ParserContext,
        warnings: _Warnings,
    ) -> list[zipfile.ZipInfo]:
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise self.fail(
                "parse-error",
                "Not a ZIP-based OCF container",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as probe:
                infos = probe.infolist()
        except zipfile.BadZipFile as exc:
            raise self.fail(
                "parse-error",
                f"Corrupt ZIP container: {exc}",
                context=context,
                phase="inspect",
                recoverable=False,
            ) from exc

        names = {info.filename for info in infos}
        if CONTAINER_MEMBER not in names:
            raise self.fail(
                "not-epub",
                f"OCF container lacks {CONTAINER_MEMBER}",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        encrypted = False
        total = 0
        for info in infos:
            total += info.file_size
            if info.flag_bits & 0x1:
                encrypted = True
            if (
                info.compress_size > 0
                and info.file_size > 32 * 1024 * 1024
                and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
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
                f"Uncompressed content exceeds {MAX_UNCOMPRESSED_BYTES} bytes",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        if encrypted:
            warnings.add(
                "encrypted-entry",
                "Package contains encrypted entries; they are skipped",
            )
        return infos

    def _load_member(
        self,
        archive: zipfile.ZipFile,
        member: str,
        *,
        max_bytes: int,
        context: ParserContext,
        warnings: _Warnings,
        what: str,
    ) -> bytes | None:
        try:
            info = archive.getinfo(member)
        except KeyError:
            warnings.add("missing-member", f"{what} {member!r} not found")
            return None
        if info.file_size > max_bytes:
            warnings.add(
                "member-too-large",
                f"{what} {member!r} exceeds {max_bytes} bytes; skipped",
            )
            return None
        if info.flag_bits & 0x1:
            warnings.add("encrypted-entry", f"{what} {member!r} is encrypted")
            return None
        try:
            blob = archive.read(member)
        except ZIP_MEMBER_ERRORS as exc:
            warnings.add("member-unreadable", f"{what} {member!r}: {exc}")
            return None
        if len(blob) > max_bytes:
            warnings.add(
                "member-too-large",
                f"{what} {member!r} exceeds {max_bytes} bytes; skipped",
            )
            return None
        return blob

    def _load_opf(
        self,
        archive: zipfile.ZipFile,
        context: ParserContext,
        warnings: _Warnings,
    ) -> tuple[str, OpfDocument] | None:
        container_blob = self._load_member(
            archive,
            CONTAINER_MEMBER,
            max_bytes=1024 * 1024,
            context=context,
            warnings=warnings,
            what="container",
        )
        if container_blob is None:
            return None
        try:
            container_root = parse_xml(container_blob, what="container.xml")
        except ValueError as exc:
            raise self.fail(
                "parse-error",
                str(exc),
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc
        opf_path = container_opf_path(container_root)
        if not opf_path:
            return None
        opf_blob = self._load_member(
            archive,
            opf_path,
            max_bytes=16 * 1024 * 1024,
            context=context,
            warnings=warnings,
            what="OPF document",
        )
        if opf_blob is None:
            return None
        try:
            return opf_path, parse_opf(parse_xml(opf_blob, what="OPF document"))
        except ValueError as exc:
            raise self.fail(
                "parse-error",
                str(exc),
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

    # -- document assembly ---------------------------------------------------

    def _build_document(
        self,
        archive: zipfile.ZipFile,
        *,
        opf_path: str,
        opf: OpfDocument,
        member_count: int,
        options: EpubOptions,
        context: ParserContext,
        source_record: Source,
        warnings: _Warnings,
    ) -> Document:
        html_parser = HtmlParser()
        base_html = options.html or HtmlOptions()
        stored: dict[str, str] = {}

        items: list[DocumentItem] = []
        body: list[Any] = []
        furniture: list[Any] = []
        sources: list[Source] = [source_record]
        assets: list[Asset] = []
        seen_members: set[str] = set()
        chapter_records: list[dict[str, Any]] = []
        chapter_language: str | None = None

        spine = opf.spine[: options.max_spine_items]
        if len(opf.spine) > len(spine):
            warnings.add(
                "spine-limit",
                f"Spine truncated to {options.max_spine_items} items",
            )

        epub_provenance = ProvenanceRecord(
            source_id=source_record.id,
            extraction_method="epub",
            extractor=self.metadata.name,
            extractor_version=self.metadata.version,
        )

        for index, idref in enumerate(spine):
            manifest_item = opf.manifest.get(idref)
            if manifest_item is None:
                warnings.add(
                    "missing-manifest-item",
                    f"Spine idref {idref!r} has no manifest item",
                )
                continue
            member = member_path(opf_path, manifest_item.href)
            if member in seen_members:
                warnings.add(
                    "duplicate-spine-member",
                    f"Spine member {member!r} referenced more than once",
                )
                continue
            seen_members.add(member)
            if manifest_item.media_type not in XHTML_MEDIA_TYPES:
                warnings.add(
                    "skipped-spine-item",
                    f"Spine item {member!r} has non-XHTML media type "
                    f"{manifest_item.media_type!r}",
                )
                continue
            payload = self._load_member(
                archive,
                member,
                max_bytes=options.max_member_bytes,
                context=context,
                warnings=warnings,
                what="spine item",
            )
            if payload is None:
                continue
            chapter = self._parse_chapter(
                html_parser,
                payload,
                member=member,
                media_type=manifest_item.media_type,
                html_options=base_html,
                context=context,
                archive=archive,
                options=options,
                stored=stored,
                warnings=warnings,
            )
            if chapter is None:
                continue
            chapter_doc, chapter_assets = chapter
            if chapter_language is None and chapter_doc.language:
                chapter_language = chapter_doc.language
            chapter_title = self._chapter_title(
                opf, manifest_item, chapter_doc, index
            )
            items.extend(chapter_doc.items)
            if options.chapter_sections:
                section = SectionItem(
                    title=chapter_title,
                    level=1,
                    children=list(chapter_doc.body),
                )
                section.provenance.append(epub_provenance)
                items.append(section)
                body.append(section.id)
            else:
                body.extend(chapter_doc.body)
            furniture.extend(chapter_doc.furniture)
            sources.extend(chapter_doc.sources)
            assets.extend(chapter_assets)
            chapter_records.append(
                {
                    "index": index,
                    "idref": idref,
                    "href": manifest_item.href,
                    "member": member,
                    "title": chapter_title,
                    "media_type": manifest_item.media_type,
                }
            )

        if not opf.spine:
            warnings.add("empty-spine", "OPF spine contains no itemrefs")

        cover_asset, cover_info = self._cover_asset(
            archive,
            opf=opf,
            opf_path=opf_path,
            options=options,
            context=context,
            assets_dir=context.assets_dir,
            stored=stored,
            warnings=warnings,
        )
        if cover_asset is not None:
            assets.append(cover_asset)

        title = opf.title or next(
            (r["title"] for r in chapter_records if r["title"]), None
        )
        language = opf.language or chapter_language

        metadata: dict[str, Any] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
            "spine_count": len(chapter_records),
            "chapters": chapter_records,
            "member_count": member_count,
        }
        opf_meta: dict[str, Any] = {}
        if opf.identifier:
            opf_meta["identifier"] = opf.identifier
        if opf.publisher:
            opf_meta["publisher"] = opf.publisher
        if opf.date:
            opf_meta["date"] = opf.date
        if opf.creators:
            opf_meta["creators"] = list(opf.creators)
        if opf_meta:
            metadata["opf"] = opf_meta
        if cover_info is not None:
            metadata["cover"] = cover_info
        if options.include_toc:
            toc = self._parse_toc(
                archive,
                opf=opf,
                opf_path=opf_path,
                options=options,
                context=context,
                warnings=warnings,
            )
            if toc:
                metadata["toc"] = toc
        if warnings.items:
            metadata["warnings"] = warnings.items

        # De-duplicate asset records by id (same image referenced from two
        # chapters keeps distinct ids; identical ids collapse safely).
        unique_assets = {a.id: a for a in assets}

        return Document(
            title=title,
            language=language,
            metadata=metadata,
            sources=sources,
            assets=sorted(unique_assets.values(), key=lambda a: a.id),
            items=items,
            body=body,
            furniture=furniture,
        )

    def _parse_toc(
        self,
        archive: zipfile.ZipFile,
        *,
        opf: OpfDocument,
        opf_path: str,
        options: EpubOptions,
        context: ParserContext,
        warnings: _Warnings,
    ) -> list[dict[str, Any]]:
        """Extract TOC entries from the EPUB3 nav doc or EPUB2 NCX."""
        nav_item = next(
            (m for m in opf.manifest.values() if "nav" in m.properties),
            None,
        )
        if nav_item is not None:
            member = member_path(opf_path, nav_item.href)
            payload = self._load_member(
                archive, member,
                max_bytes=options.max_member_bytes,
                context=context, warnings=warnings, what="nav document",
            )
            if payload is not None:
                try:
                    entries = parse_nav_document(payload)
                except Exception as exc:
                    warnings.add(
                        "toc-parse-error",
                        f"Nav document {member!r} failed: {exc}",
                    )
                    entries = []
                return self._resolve_toc(entries, member)
        if opf.toc_idref:
            ncx_item = opf.manifest.get(opf.toc_idref)
            if ncx_item is None:
                warnings.add(
                    "missing-toc",
                    f"Spine toc idref {opf.toc_idref!r} has no manifest item",
                )
                return []
            member = member_path(opf_path, ncx_item.href)
            payload = self._load_member(
                archive, member,
                max_bytes=options.max_member_bytes,
                context=context, warnings=warnings, what="NCX document",
            )
            if payload is not None:
                try:
                    entries = parse_ncx(payload)
                except Exception as exc:
                    warnings.add(
                        "toc-parse-error",
                        f"NCX document {member!r} failed: {exc}",
                    )
                    return []
                return self._resolve_toc(entries, member)
        return []

    @staticmethod
    def _resolve_toc(entries: list[Any], toc_member: str) -> list[dict[str, Any]]:
        resolved: list[dict[str, Any]] = []
        for entry in entries:
            member, fragment = resolve_member(toc_member, entry.href)
            record: dict[str, Any] = {
                "title": entry.title,
                "href": member,
                "depth": entry.depth,
            }
            if fragment:
                record["fragment"] = fragment
            resolved.append(record)
        return resolved

    def _parse_chapter(
        self,
        html_parser: HtmlParser,
        payload: bytes,
        *,
        member: str,
        media_type: str,
        html_options: HtmlOptions,
        context: ParserContext,
        archive: zipfile.ZipFile,
        options: EpubOptions,
        stored: dict[str, str],
        warnings: _Warnings,
    ) -> tuple[Document, list[Asset]] | None:
        chapter_options = html_options.model_copy(update={"base_url": member})
        chapter_context = replace(
            context, source_name=member, media_type=media_type
        )
        try:
            chapter_doc = html_parser.parse(
                io.BytesIO(payload),
                options=chapter_options,
                context=chapter_context,
            )
        except ParseError as exc:
            warnings.add(
                "chapter-parse-error",
                f"Chapter {member!r} failed to parse: {exc.message}",
            )
            return None

        for asset in chapter_doc.assets:
            member_name = member_for_uri(asset.uri or "")
            if member_name is None:
                continue
            materialize(
                archive,
                member_name,
                asset,
                assets_dir=context.assets_dir,
                max_member_bytes=options.max_member_bytes,
                warn=warnings.add,
                stored=stored,
            )
        return chapter_doc, list(chapter_doc.assets)

    @staticmethod
    def _chapter_title(
        opf: OpfDocument,
        manifest_item: ManifestItem,
        chapter_doc: Document,
        index: int,
    ) -> str | None:
        refined = opf.item_titles.get(manifest_item.id)
        if refined:
            return refined
        if chapter_doc.title:
            return chapter_doc.title
        stem = posixpath.splitext(posixpath.basename(manifest_item.href))[0]
        return stem or f"Chapter {index + 1}"

    def _cover_asset(
        self,
        archive: zipfile.ZipFile,
        *,
        opf: OpfDocument,
        opf_path: str,
        options: EpubOptions,
        context: ParserContext,
        assets_dir: Path | None,
        stored: dict[str, str],
        warnings: _Warnings,
    ) -> tuple[Asset | None, dict[str, Any] | None]:
        if opf.cover_id is None:
            return None, None
        manifest_item = opf.manifest.get(opf.cover_id)
        if manifest_item is None:
            warnings.add(
                "missing-cover",
                f"Cover idref {opf.cover_id!r} has no manifest item",
            )
            return None, None
        member = member_path(opf_path, manifest_item.href)
        payload = self._load_member(
            archive,
            member,
            max_bytes=options.max_member_bytes,
            context=context,
            warnings=warnings,
            what="cover image",
        )
        if payload is None:
            return None, None
        digest = hashlib.sha256(payload).hexdigest()
        asset = Asset(
            id=f"epub-cover-{digest[:16]}",
            uri=member,
            media_type=manifest_item.media_type or media_type_for(member, payload),
            filename=posixpath.basename(member) or None,
            sha256=digest,
            byte_size=len(payload),
        )
        materialize(
            archive,
            member,
            asset,
            assets_dir=assets_dir,
            max_member_bytes=options.max_member_bytes,
            warn=warnings.add,
            stored=stored,
        )
        info = {
            "asset_id": asset.id,
            "uri": asset.uri,
            "media_type": asset.media_type,
            "filename": asset.filename,
            "member": member,
        }
        return asset, info
