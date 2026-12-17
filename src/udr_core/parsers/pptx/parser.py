# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""PPTX ingestion: OOXML presentation -> spatial UDR ``Document``.

Each slide becomes a ``SectionItem`` (title from the title placeholder
or slide layout) containing shape-derived items in z-order. Shape
geometry (EMU -> pt) becomes ``LayoutReference``s on a per-slide
``Page`` record, so geometry-mode PDF rendering reproduces slide
layout. Text boxes yield ``TextItem``s with styled ``TextRun``s
(bold/italic/underline/strike, hyperlinks -> ``link``); ``a:tbl``
graphic frames yield ``TableItem``s; ``p:pic`` images materialize
into ``Asset`` records; speaker notes land in section metadata.
Charts and other unsupported graphic frames warn and skip.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, BinaryIO, ClassVar
from uuid import UUID, uuid4

from pydantic import BaseModel

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.inline import TextRun
from udr_core.models.layout import BoundingBox, LayoutReference, Page
from udr_core.models.provenance import ProvenanceRecord
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.epub.assets import materialize, media_type_for
from udr_core.parsers.epub.xml import (
    attr,
    child_named,
    children_named,
    local_name,
    parse_xml,
)
from udr_core.parsers.package import (
    PackageError,
    PackageReader,
    PackageWarnings,
    check_zip_container,
    is_ole_container,
    open_archive,
    parse_rels,
    part_dir,
    rels_member_for,
    resolve_part,
)
from udr_core.parsers.pptx.options import PptxOptions

EMU_PER_PT = 12700.0
PRESENTATION_MEMBER = "ppt/presentation.xml"
CORE_PROPS = "docProps/core.xml"

# Placeholder types that mark slide/shape titles.
_TITLE_PH_TYPES = {"title", "ctrTitle"}


@dataclass
class _ShapeBox:
    """Resolved geometry for one shape, in pt (top-left origin)."""

    x: float
    y: float
    width: float
    height: float

    def layout_ref(self, page_id: UUID, order: int) -> LayoutReference:
        return LayoutReference(
            page_id=page_id,
            bbox=BoundingBox(
                x=self.x, y=self.y, width=self.width, height=self.height
            ),
            coordinate_space="page",
            unit="pt",
            reading_order=order,
        )


@dataclass
class _SlideBuild:
    section: SectionItem
    items: list[DocumentItem]
    page: Page
    title_text: str | None = None
    notes: str | None = None
    layout_name: str | None = None


class PptxParser(BaseParser):
    """Parse PPTX into a structured, geometry-preserving ``Document``.

    Slides map to ``SectionItem``s in presentation order; shapes keep
    z-order and slide-space bounding boxes. Unsupported content
    (charts, SmartArt, OLE objects) degrades to structured warnings.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="pptx",
        version="0.1.0",
        media_types=[
            "application/vnd.openxmlformats-officedocument."
            "presentationml.presentation",
            "application/vnd.ms-powerpoint.presentation.macroenabled.12",
        ],
        extensions=[".pptx", ".pptm"],
        priority=10,
        description="PPTX slide ingestion with shape geometry",
    )
    options_model: ClassVar[type[BaseModel]] = PptxOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, PptxOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data,
            media_type="application/vnd.openxmlformats-officedocument."
            "presentationml.presentation",
        )
        warnings = PackageWarnings()

        if is_ole_container(data):
            raise self.fail(
                "encrypted",
                "PPTX container is an OLE compound file (encrypted or "
                "legacy .ppt); only OOXML .pptx is supported",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        try:
            self._check_container(data, context)
        except PackageError as exc:
            code = "not-pptx" if exc.code == "not-package" else exc.code
            raise self.fail(
                code, exc.message, context=context,
                phase="inspect", recoverable=False,
            ) from exc

        try:
            archive = open_archive(data)
        except PackageError as exc:
            raise self.fail(
                exc.code, exc.message, context=context,
                phase="inspect", recoverable=False,
            ) from exc
        try:
            reader = PackageReader(
                archive,
                max_member_bytes=options.max_member_bytes,
                warnings=warnings,
            )
            return self._build_document(
                reader,
                options=options,
                context=context,
                source_record=source_record,
                warnings=warnings,
            )
        finally:
            archive.close()

    # -- container ---------------------------------------------------------

    def _check_container(self, data: bytes, context: ParserContext) -> None:
        try:
            infos = check_zip_container(data)
        except PackageError as exc:
            raise exc
        names = {info.filename for info in infos}
        if PRESENTATION_MEMBER not in names:
            raise PackageError(
                "not-package", "Package lacks ppt/presentation.xml"
            )

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _emu(value: Any) -> float:
        try:
            return float(value) / EMU_PER_PT
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _truthy(value: Any) -> bool:
        return value in ("1", "true", "on")

    @staticmethod
    def _find_all(root: ET.Element, name: str) -> list[ET.Element]:
        return [el for el in root.iter() if local_name(el.tag) == name]

    @staticmethod
    def _find_first(root: ET.Element, name: str) -> ET.Element | None:
        for el in root.iter():
            if local_name(el.tag) == name:
                return el
        return None

    @staticmethod
    def _rid(element: ET.Element | None) -> str | None:
        """Relationship id attribute (``r:id``, ``r:embed``)."""
        if element is None:
            return None
        for key, value in element.attrib.items():
            local = key.rsplit("}", 1)[-1]
            if local in ("id", "embed") and ("}" in key or local == "embed"):
                return value
        return None

    @staticmethod
    def _shape_box(
        element: ET.Element, off_x: float = 0.0, off_y: float = 0.0
    ) -> _ShapeBox | None:
        """Extract ``a:off``/``a:ext`` (child of ``p:xfrm``) in pt."""
        xfrm = PptxParser._find_first(element, "xfrm")
        if xfrm is None:
            return None
        off = child_named(xfrm, "off")
        ext = child_named(xfrm, "ext")
        if off is None or ext is None:
            return None
        width = PptxParser._emu(attr(ext, "cx"))
        height = PptxParser._emu(attr(ext, "cy"))
        if width <= 0 or height <= 0:
            return None
        return _ShapeBox(
            x=PptxParser._emu(attr(off, "x")) + off_x,
            y=PptxParser._emu(attr(off, "y")) + off_y,
            width=width,
            height=height,
        )

    # -- text -----------------------------------------------------------------

    def _run_style(
        self, r_pr: ET.Element | None
    ) -> tuple[bool, bool, bool, bool, bool]:
        if r_pr is None:
            return (False, False, False, False, False)
        bold = self._truthy(attr(r_pr, "b"))
        italic = self._truthy(attr(r_pr, "i"))
        underline = attr(r_pr, "u") not in (None, "none")
        strike_attr = attr(r_pr, "strike")
        strike = strike_attr not in (None, "noStrike")
        code = self._truthy(attr(r_pr, "kumimoji"))  # rare; keep False
        del code
        return (bold, italic, False, underline, strike)

    def _paragraph_item(
        self,
        para: ET.Element,
        *,
        ph_type: str | None,
        slide_rels: dict[str, Any],
        source_id: str,
        extractor: str,
        version: str,
        layout: list[LayoutReference],
        order: int,
    ) -> TextItem | None:
        """Convert one ``a:p`` into a ``TextItem`` (or ``None``)."""
        p_pr = child_named(para, "pPr")
        lvl = 0
        align = None
        bullet_char = None
        auto_num = None
        if p_pr is not None:
            try:
                lvl = int(attr(p_pr, "lvl") or "0")
            except ValueError:
                lvl = 0
            align = attr(p_pr, "algn")
            bu_char = child_named(p_pr, "buChar")
            bu_num = child_named(p_pr, "buAutoNum")
            bu_none = child_named(p_pr, "buNone")
            if bu_char is not None and bu_none is None:
                bullet_char = attr(bu_char, "char") or "•"
            elif bu_num is not None and bu_none is None:
                auto_num = attr(bu_num, "type") or "arabicPeriod"

        runs: list[TextRun] = []
        parts: list[str] = []

        for child in para:
            name = local_name(child.tag)
            if name == "r":
                r_pr = child_named(child, "rPr")
                style = self._run_style(r_pr)
                link = None
                if r_pr is not None:
                    hlink = child_named(r_pr, "hlinkClick")
                    rid = self._rid(hlink)
                    if rid is not None:
                        rel = slide_rels.get(rid)
                        if rel is not None and rel.is_external:
                            link = rel.target
                text = "".join(
                    t.text or ""
                    for t in child.iter()
                    if local_name(t.tag) == "t"
                )
                if text:
                    runs.append(
                        TextRun(
                            text=text,
                            bold=style[0],
                            italic=style[1],
                            code=style[2],
                            underline=style[3],
                            strike=style[4],
                            link=link,
                        )
                    )
                    parts.append(text)
            elif name == "br":
                # Line break: keep it inside run text so geometry-mode
                # line splitting reproduces the break.
                if runs:
                    runs[-1].text += "\n"
                else:
                    runs.append(TextRun(text="\n"))
                parts.append("\n")
            elif name == "fld":
                text = "".join(
                    t.text or ""
                    for t in child.iter()
                    if local_name(t.tag) == "t"
                )
                if text:
                    runs.append(TextRun(text=text))
                    parts.append(text)

        text = "".join(parts)
        if not text.strip():
            return None

        is_title = ph_type in _TITLE_PH_TYPES

        metadata: dict[str, Any] = {"shape_order": order}
        if lvl:
            metadata["indent_level"] = lvl
        if align:
            metadata["align"] = align
        if bullet_char:
            metadata["bullet_char"] = bullet_char
        if auto_num:
            metadata["auto_number"] = auto_num
        if ph_type:
            metadata["placeholder"] = ph_type

        role: Any = "paragraph"
        if is_title:
            role = "title"
        elif ph_type in ("sldNum", "dt", "ftr", "hdr"):
            role = "other"

        # Uniform run size -> font_size hint for geometry rendering.
        sizes: set[int] = set()
        for r in para.iter():
            if local_name(r.tag) == "rPr":
                raw = attr(r, "sz")
                if raw is not None and raw.isdigit():
                    sizes.add(int(raw) // 100)
        if len(sizes) == 1:
            metadata["font_size"] = sizes.pop()

        item = TextItem(
            text=text,
            role=role,
            runs=runs or None,
            layout=layout,
            provenance=[
                ProvenanceRecord(
                    source_id=source_id,
                    extraction_method="pptx",
                    extractor=extractor,
                    extractor_version=version,
                )
            ],
            metadata=metadata,
        )
        return item

    # -- shapes ---------------------------------------------------------------

    def _shape_placeholder(
        self, element: ET.Element
    ) -> str | None:
        for el in element.iter():
            if local_name(el.tag) == "ph":
                return attr(el, "type") or "body"
        return None

    def _shape_hidden(self, element: ET.Element) -> bool:
        for el in element.iter():
            if local_name(el.tag) == "cNvPr":
                return self._truthy(attr(el, "hidden"))
        return False

    def _shape_name(self, element: ET.Element) -> str | None:
        for el in element.iter():
            if local_name(el.tag) == "cNvPr":
                descr = attr(el, "descr")
                name = attr(el, "name")
                return descr or name
        return None

    def _txbody_paragraphs(self, element: ET.Element) -> list[ET.Element]:
        tx_body = self._find_first(element, "txBody")
        if tx_body is None:
            return []
        return [
            child for child in tx_body
            if local_name(child.tag) == "p"
        ]

    # -- tables ----------------------------------------------------------------

    def _graphic_table(
        self,
        frame: ET.Element,
        *,
        source_id: str,
        extractor: str,
        version: str,
        layout: list[LayoutReference],
    ) -> TableItem | None:
        tbl = self._find_first(frame, "tbl")
        if tbl is None:
            return None
        rows: list[TableRow] = []
        # col -> remaining row_span for cells spanning downward.
        vspan: dict[int, int] = {}
        for tr in children_named(tbl, "tr"):
            # Age vertical spans at the start of each row.
            for key in list(vspan):
                vspan[key] -= 1
                if vspan[key] <= 0:
                    del vspan[key]
            cells: list[TableCell] = []
            col = 0
            # gridSpan counts its hMerge continuation cells, so each
            # hMerge tc is a placeholder inside the span and must not
            # advance col (unless it exceeds the expected continuations).
            hmerge_room = 0
            for tc in children_named(tr, "tc"):
                covered = vspan.get(col, 0) > 0 or self._truthy(
                    attr(tc, "vMerge")
                )
                if covered:
                    col += 1
                    hmerge_room = 0
                    continue
                if self._truthy(attr(tc, "hMerge")):
                    if hmerge_room > 0:
                        hmerge_room -= 1
                    else:
                        col += 1
                    continue
                grid_span = max(int(attr(tc, "gridSpan") or "1"), 1)
                row_span = max(int(attr(tc, "rowSpan") or "1"), 1)
                paras = [p for p in tc.iter() if local_name(p.tag) == "p"]
                texts = []
                for p in paras:
                    t = "".join(
                        node.text or ""
                        for node in p.iter()
                        if local_name(node.tag) == "t"
                    ).strip()
                    if t:
                        texts.append(t)
                cells.append(
                    TableCell(
                        text=" ".join(texts),
                        row_span=row_span,
                        column_span=grid_span,
                    )
                )
                if row_span > 1:
                    for dc in range(grid_span):
                        vspan[col + dc] = row_span
                hmerge_room = max(grid_span - 1, 0)
                col += grid_span
            if cells:
                rows.append(TableRow(cells=cells))
        if not rows:
            return None
        return TableItem(
            rows=rows,
            layout=layout,
            provenance=[
                ProvenanceRecord(
                    source_id=source_id,
                    extraction_method="pptx",
                    extractor=extractor,
                    extractor_version=version,
                )
            ],
        )

    # -- pictures ---------------------------------------------------------------

    def _picture_item(
        self,
        pic: ET.Element,
        *,
        slide_part: str,
        slide_rels: dict[str, Any],
        reader: PackageReader,
        stored: dict[str, str],
        assets_dir: Any,
        source_id: str,
        extractor: str,
        version: str,
        layout: list[LayoutReference],
        order: int,
    ) -> PictureItem | None:
        blip = self._find_first(pic, "blip")
        rid = self._rid(blip)
        if rid is None:
            return None
        rel = slide_rels.get(rid)
        if rel is None:
            reader.warnings.add(
                "missing-relationship",
                f"Picture relationship {rid!r} not found",
            )
            return None
        if rel.is_external:
            reader.warnings.add(
                "external-relationship",
                f"External image {rel.target!r} was not fetched",
            )
            return None
        member = resolve_part(part_dir(slide_part), rel.target)
        asset = Asset(
            id=f"pptx-{hashlib.sha256(member.encode()).hexdigest()[:16]}",
            uri=member,
            media_type=media_type_for(member, b""),
        )
        materialize(
            reader.archive,
            member,
            asset,
            assets_dir=assets_dir,
            max_member_bytes=reader.max_member_bytes,
            warn=reader.warnings.add,
            stored=stored,
        )
        self._assets.append(asset)
        return PictureItem(
            asset_id=asset.id,
            alt_text=self._shape_name(pic),
            layout=layout,
            provenance=[
                ProvenanceRecord(
                    source_id=source_id,
                    extraction_method="pptx",
                    extractor=extractor,
                    extractor_version=version,
                )
            ],
            metadata={"shape_order": order, "member": member},
        )

    # -- slide -------------------------------------------------------------------

    def _notes_text(self, notes_part: str, reader: PackageReader) -> str | None:
        blob = reader.member(notes_part, what="notes slide",
                             warn_missing=False)
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="notes slide")
        except ValueError:
            return None
        texts: list[str] = []
        for el in root.iter():
            if local_name(el.tag) == "t" and el.text:
                texts.append(el.text)
        joined = " ".join(texts).strip()
        return joined or None

    def _layout_name(self, layout_part: str, reader: PackageReader) -> str | None:
        blob = reader.member(layout_part, what="slide layout",
                             warn_missing=False)
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="slide layout")
        except ValueError:
            return None
        c_sld = self._find_first(root, "cSld")
        if c_sld is not None:
            name = attr(c_sld, "name")
            if name:
                return name
        return None

    def _parse_slide(
        self,
        slide_part: str,
        *,
        slide_index: int,
        reader: PackageReader,
        options: PptxOptions,
        source_id: str,
        stored: dict[str, str],
        assets_dir: Any,
        warnings: PackageWarnings,
    ) -> _SlideBuild | None:
        blob = reader.member(slide_part, what="slide", required=True)
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="slide")
        except ValueError as exc:
            warnings.add("parse-error", f"{slide_part}: {exc}")
            return None

        # Slide relationships (layout, notes, media).
        slide_rels: dict[str, Any] = {}
        rels_blob = reader.member(
            rels_member_for(slide_part), what="slide relationships",
            warn_missing=False,
        )
        if rels_blob is not None:
            slide_rels = parse_rels(rels_blob)

        notes_part = None
        layout_part = None
        for rel in slide_rels.values():
            if "notesSlide" in rel.rel_type and not rel.is_external:
                notes_part = resolve_part(part_dir(slide_part), rel.target)
            elif "slideLayout" in rel.rel_type and not rel.is_external:
                layout_part = resolve_part(part_dir(slide_part), rel.target)

        # Page geometry from presentation sldSz (passed via closure attr).
        page_w = float(getattr(self, "_slide_w_pt", 720.0))
        page_h = float(getattr(self, "_slide_h_pt", 540.0))
        page = Page(
            id=uuid4(),
            page_number=slide_index + 1,
            width=page_w,
            height=page_h,
            unit="pt",
            coordinate_origin="top-left",
        )

        build = _SlideBuild(
            section=SectionItem(level=1),
            items=[],
            page=page,
        )
        if options.include_notes and notes_part:
            build.notes = self._notes_text(notes_part, reader)
        if options.include_masters and layout_part:
            build.layout_name = self._layout_name(layout_part, reader)

        sp_tree = self._find_first(root, "spTree")
        if sp_tree is None:
            return build

        order = 0
        shape_count = 0
        title_texts: list[str] = []

        def emit_item(item: DocumentItem, box: _ShapeBox | None) -> None:
            nonlocal order
            if box is not None:
                item.layout = [box.layout_ref(page.id, order)]
            order += 1
            build.items.append(item)
            build.section.children.append(item.id)

        def walk(element: ET.Element, off_x: float, off_y: float) -> None:
            nonlocal shape_count
            if shape_count >= options.max_shapes:
                return
            for child in element:
                name = local_name(child.tag)
                if name in ("nvGrpSpPr", "grpSpPr"):
                    continue
                shape_count += 1
                if name == "grpSp":
                    # Recurse; group xfrm offsets accumulate.
                    box = self._shape_box(child, off_x, off_y)
                    base_x = box.x if box else off_x
                    base_y = box.y if box else off_y
                    walk(child, base_x, base_y)
                    continue
                if self._shape_hidden(child):
                    continue
                box = self._shape_box(child, off_x, off_y)
                ph_type = self._shape_placeholder(child)
                layout_refs = (
                    [box.layout_ref(page.id, order)] if box else []
                )

                if name in ("sp", "cxnSp"):
                    paras = self._txbody_paragraphs(child)
                    # Title-placeholder text also feeds section.title.
                    if ph_type in _TITLE_PH_TYPES:
                        for para in paras:
                            t = "".join(
                                node.text or ""
                                for node in para.iter()
                                if local_name(node.tag) == "t"
                            ).strip()
                            if t:
                                title_texts.append(t)
                    for para in paras:
                        text_item = self._paragraph_item(
                            para,
                            ph_type=ph_type,
                            slide_rels=slide_rels,
                            source_id=source_id,
                            extractor=self.metadata.name,
                            version=self.metadata.version,
                            layout=layout_refs,
                            order=order,
                        )
                        if text_item is None:
                            continue
                        emit_item(text_item, box)
                elif name == "pic":
                    pic_item = self._picture_item(
                        child,
                        slide_part=slide_part,
                        slide_rels=slide_rels,
                        reader=reader,
                        stored=stored,
                        assets_dir=assets_dir,
                        source_id=source_id,
                        extractor=self.metadata.name,
                        version=self.metadata.version,
                        layout=layout_refs,
                        order=order,
                    )
                    if pic_item is not None:
                        emit_item(pic_item, box)
                elif name == "graphicFrame":
                    graphic = self._find_first(child, "graphicData")
                    uri = attr(graphic, "uri") if graphic is not None else None
                    if uri and "table" in uri:
                        table_item = self._graphic_table(
                            child,
                            source_id=source_id,
                            extractor=self.metadata.name,
                            version=self.metadata.version,
                            layout=layout_refs,
                        )
                        if table_item is not None:
                            emit_item(table_item, box)
                    else:
                        warnings.add(
                            "unsupported-graphic",
                            f"Slide {slide_index + 1} graphic frame "
                            f"({uri or 'unknown'}) was skipped",
                        )
                # p:cxnSp handled with sp above? cxnSp has no txBody
                # typically; connection shapes without text emit nothing.

        walk(sp_tree, 0.0, 0.0)

        if title_texts:
            build.section.title = " ".join(title_texts)
            build.title_text = build.section.title
        elif build.layout_name:
            build.section.title = build.layout_name
        else:
            build.section.title = f"Slide {slide_index + 1}"
        if build.notes:
            build.section.metadata["speaker_notes"] = build.notes
        if build.layout_name:
            build.section.metadata["layout"] = build.layout_name
        build.section.provenance.append(
            ProvenanceRecord(
                source_id=source_id,
                extraction_method="pptx",
                extractor=self.metadata.name,
                extractor_version=self.metadata.version,
            )
        )
        return build

    # -- document ---------------------------------------------------------------

    def _build_document(
        self,
        reader: PackageReader,
        *,
        options: PptxOptions,
        context: ParserContext,
        source_record: Any,
        warnings: PackageWarnings,
    ) -> Document:
        pres_blob = reader.member(
            PRESENTATION_MEMBER, what="presentation", required=True
        )
        if pres_blob is None:
            raise self.fail(
                "parse-error",
                "Could not read ppt/presentation.xml",
                context=context, phase="parse", recoverable=False,
            )
        try:
            pres_root = parse_xml(pres_blob, what="presentation.xml")
        except ValueError as exc:
            raise self.fail(
                "parse-error", str(exc), context=context,
                phase="parse", recoverable=False,
            ) from exc

        # Slide size.
        sld_sz = self._find_first(pres_root, "sldSz")
        self._slide_w_pt = (
            self._emu(attr(sld_sz, "cx")) if sld_sz is not None else 720.0
        )
        self._slide_h_pt = (
            self._emu(attr(sld_sz, "cy")) if sld_sz is not None else 540.0
        )
        if self._slide_w_pt <= 0:
            self._slide_w_pt = 720.0
        if self._slide_h_pt <= 0:
            self._slide_h_pt = 540.0

        # Ordered slide ids.
        sld_id_lst = self._find_first(pres_root, "sldIdLst")
        slide_rids: list[str] = []
        if sld_id_lst is not None:
            for sld_id in children_named(sld_id_lst, "sldId"):
                rid = self._rid(sld_id)
                if rid:
                    slide_rids.append(rid)

        pres_rels_blob = reader.member(
            rels_member_for(PRESENTATION_MEMBER),
            what="presentation relationships", warn_missing=False,
        )
        pres_rels = (
            parse_rels(pres_rels_blob) if pres_rels_blob else {}
        )
        slide_parts: list[str] = []
        for rid in slide_rids:
            rel = pres_rels.get(rid)
            if rel is None or rel.is_external:
                warnings.add(
                    "missing-relationship",
                    f"Slide relationship {rid!r} not resolved",
                )
                continue
            slide_parts.append(
                resolve_part("ppt", rel.target)
            )

        truncated = len(slide_parts) > options.max_slides
        if truncated:
            warnings.add(
                "slide-limit",
                f"Presentation has {len(slide_parts)} slides; only the "
                f"first {options.max_slides} were parsed",
            )
            slide_parts = slide_parts[: options.max_slides]

        title = self._core_title(reader)
        self._assets = []
        stored: dict[str, str] = {}
        assets_dir = context.assets_dir

        items: list[DocumentItem] = []
        pages: list[Page] = []
        body_ids: list[UUID] = []
        slide_meta: list[dict[str, Any]] = []
        first_title: str | None = None

        for index, slide_part in enumerate(slide_parts):
            build = self._parse_slide(
                slide_part,
                slide_index=index,
                reader=reader,
                options=options,
                source_id=source_record.id,
                stored=stored,
                assets_dir=assets_dir,
                warnings=warnings,
            )
            if build is None:
                continue
            pages.append(build.page)
            items.append(build.section)
            items.extend(build.items)
            body_ids.append(build.section.id)
            if first_title is None and build.section.title:
                first_title = build.section.title
            entry: dict[str, Any] = {
                "index": index,
                "part": slide_part,
                "title": build.section.title,
            }
            if build.layout_name:
                entry["layout"] = build.layout_name
            slide_meta.append(entry)

        if title is None:
            title = first_title

        assets = list(self._assets)

        metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
            "slide_count": len(slide_meta),
            "slide_size": {
                "width": self._slide_w_pt,
                "height": self._slide_h_pt,
                "unit": "pt",
            },
            "slides": slide_meta,
        }
        if warnings.has_items:
            metadata["warnings"] = warnings.items

        return Document(
            title=title,
            metadata=metadata,
            sources=[source_record],
            pages=pages,
            assets=assets,
            items=items,
            body=body_ids,
        )

    _assets: list[Asset] = []
    _slide_w_pt: float = 720.0
    _slide_h_pt: float = 540.0

    def _core_title(self, reader: PackageReader) -> str | None:
        blob = reader.member(CORE_PROPS, what="core properties",
                             warn_missing=False)
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="core.xml")
        except ValueError:
            return None
        for el in root.iter():
            if local_name(el.tag) == "title" and el.text and el.text.strip():
                return el.text.strip()
        return None
