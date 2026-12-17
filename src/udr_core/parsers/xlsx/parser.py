# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""XLSX ingestion: OOXML spreadsheet -> UDR ``Document``.

Reads ``xl/workbook.xml`` + relationships for sheet order, resolves
shared strings and styles, and converts each visible worksheet into a
``TableItem`` (merged cells -> ``row_span``/``column_span``, styled
numbers/dates formatted). Each sheet is wrapped in a ``SectionItem``
named after the sheet. Stdlib ``zipfile`` + ``ElementTree`` only; the
same archive-bomb/encryption guards as the EPUB parser apply.
"""

from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, BinaryIO, ClassVar

from pydantic import BaseModel

from udr_core.models.document import Document
from udr_core.models.elements import (
    DocumentItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
)
from udr_core.models.provenance import ProvenanceRecord
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.epub.assets import ZIP_MEMBER_ERRORS
from udr_core.parsers.epub.xml import (
    attr,
    child_named,
    children_named,
    local_name,
    parse_xml,
)
from udr_core.parsers.xlsx.options import XlsxOptions

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_COMPRESSION_RATIO = 100
EXCEL_EPOCH = datetime(1899, 12, 30)

WORKBOOK_MEMBER = "xl/workbook.xml"
WORKBOOK_RELS = "xl/_rels/workbook.xml.rels"
SHARED_STRINGS = "xl/sharedStrings.xml"
STYLES = "xl/styles.xml"
CORE_PROPS = "docProps/core.xml"

# Builtin Excel number formats that render as dates/times.
_DATE_NUMFMTS = {
    14, 15, 16, 17, 22,
    *range(27, 37), *range(45, 48), *range(50, 59),
}
_DATE_TOKEN_RE = re.compile(r"[ymdhHsS]")
_COL_LETTERS_RE = re.compile(r"^([A-Z]+)(\d+)$")
_MERGE_RE = re.compile(r"^([A-Z]+)(\d+):([A-Z]+)(\d+)$")
_MAX_EMPTY_ROW_GAP = 1000


@dataclass
class _Warnings:
    items: list[dict[str, str]] = field(default_factory=list)

    def add(self, code: str, message: str) -> None:
        self.items.append({"code": code, "message": message})


@dataclass(frozen=True)
class _SheetRef:
    name: str
    r_id: str
    state: str  # "visible" | "hidden" | "veryHidden"


@dataclass(frozen=True)
class _StyleInfo:
    """Resolved cell format: whether the xf renders as date/time."""

    is_date: bool = False


def _col_index(letters: str) -> int:
    """``A`` -> 0, ``Z`` -> 25, ``AA`` -> 26."""
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _split_ref(ref: str) -> tuple[int, int] | None:
    """``BC12`` -> ``(row 11, col 54)``; ``None`` when malformed."""
    match = _COL_LETTERS_RE.match(ref.strip().upper())
    if match is None:
        return None
    return int(match.group(2)) - 1, _col_index(match.group(1))


def _t_text(element: ET.Element) -> str:
    """All ``<t>`` text under ``element`` (rich runs concatenated)."""
    parts: list[str] = []

    def walk(node: ET.Element, in_rph: bool) -> None:
        name = local_name(node.tag)
        if name == "rPh":
            in_rph = True
        if name == "t" and not in_rph and node.text:
            parts.append(node.text)
        for child in node:
            walk(child, in_rph)

    walk(element, False)
    return "".join(parts)


def _first_v_text(element: ET.Element) -> str | None:
    for child in element.iter():
        if local_name(child.tag) == "v" and child.text:
            return child.text
    return None


def _is_date_numfmt(num_fmt_id: int, format_code: str | None) -> bool:
    if num_fmt_id in _DATE_NUMFMTS:
        return True
    if format_code is None:
        return False
    code = re.sub(r'"[^"]*"', "", format_code)
    code = re.sub(r"\\.", "", code)
    return bool(_DATE_TOKEN_RE.search(code))


def _excel_serial_to_text(value: float, is_date: bool) -> str:
    """Format a numeric cell; dates become ISO-ish strings."""
    if is_date:
        try:
            moment = EXCEL_EPOCH + timedelta(days=value)
        except OverflowError:
            return ""
        if value == int(value):
            return moment.date().isoformat()
        text = moment.isoformat(sep=" ", timespec="minutes")
        return text
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.10g}"


class XlsxParser(BaseParser):
    """Parse XLSX workbooks into a structured ``Document``.

    Each visible worksheet becomes a ``TableItem`` wrapped in a
    ``SectionItem`` named after the sheet. Merged cells map to
    ``row_span``/``column_span``; shared strings, inline strings,
    booleans, errors, and styled dates are resolved to text. Formulas
    contribute their cached ``<v>`` value. Nothing is fetched
    externally; encrypted (OLE) files raise ``ParseError``.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="xlsx",
        version="0.1.0",
        media_types=[
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet",
            "application/vnd.ms-excel.sheet.macroenabled.12",
        ],
        extensions=[".xlsx", ".xlsm"],
        priority=10,
        description="XLSX worksheet ingestion as tables",
    )
    options_model: ClassVar[type[BaseModel]] = XlsxOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, XlsxOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data,
            media_type="application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet",
        )
        warnings = _Warnings()

        if data[:8] == OLE_MAGIC:
            raise self.fail(
                "encrypted",
                "XLSX container is an OLE compound file (encrypted "
                "or legacy .xls); only OOXML .xlsx is supported",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        infos = self._check_container(data, context)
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
            return self._build_document(
                archive,
                infos=infos,
                options=options,
                context=context,
                source_record=source_record,
                warnings=warnings,
            )
        finally:
            archive.close()

    # -- container ---------------------------------------------------------

    def _check_container(
        self, data: bytes, context: ParserContext
    ) -> list[zipfile.ZipInfo]:
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise self.fail(
                "parse-error",
                "Not a ZIP-based OOXML container",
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
        if WORKBOOK_MEMBER not in names:
            raise self.fail(
                "not-xlsx",
                "Package lacks xl/workbook.xml",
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
                f"Uncompressed content exceeds {MAX_UNCOMPRESSED_BYTES} bytes",
                context=context,
                phase="inspect",
                recoverable=False,
            )
        return infos

    def _load_member(
        self,
        archive: zipfile.ZipFile,
        member: str,
        *,
        max_bytes: int,
        warnings: _Warnings,
        what: str,
        warn_missing: bool = True,
    ) -> bytes | None:
        try:
            info = archive.getinfo(member)
        except KeyError:
            if warn_missing:
                warnings.add(
                    "missing-member", f"{what} {member!r} not found"
                )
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

    # -- workbook -----------------------------------------------------------

    def _sheet_refs(
        self, workbook_root: ET.Element
    ) -> list[_SheetRef]:
        sheets_el = None
        for child in workbook_root.iter():
            if local_name(child.tag) == "sheets":
                sheets_el = child
                break
        if sheets_el is None:
            return []
        refs: list[_SheetRef] = []
        for sheet in children_named(sheets_el, "sheet"):
            name = attr(sheet, "name") or "Sheet"
            r_id = None
            for key, value in sheet.attrib.items():
                if key.endswith("}id") or key == "id":
                    r_id = value
                    break
            if r_id is None:
                continue
            refs.append(
                _SheetRef(
                    name=name,
                    r_id=r_id,
                    state=attr(sheet, "state") or "visible",
                )
            )
        return refs

    def _workbook_rels(
        self, root: ET.Element
    ) -> dict[str, str]:
        """Map relationship Id -> normalized package member path."""
        rels: dict[str, str] = {}
        for rel in root.iter():
            if local_name(rel.tag) != "Relationship":
                continue
            rid = attr(rel, "Id")
            target = attr(rel, "Target")
            if rid is None or target is None:
                continue
            if attr(rel, "TargetMode") == "External":
                continue
            rels[rid] = posixpath.normpath(
                posixpath.join("xl", target)
            )
        return rels

    def _shared_strings(
        self, archive: zipfile.ZipFile, options: XlsxOptions,
        warnings: _Warnings,
    ) -> list[str]:
        blob = self._load_member(
            archive, SHARED_STRINGS,
            max_bytes=options.max_member_bytes,
            warnings=warnings, what="shared strings",
            warn_missing=False,
        )
        if blob is None:
            return []
        try:
            root = parse_xml(blob, what="sharedStrings.xml")
        except ValueError as exc:
            warnings.add("parse-error", str(exc))
            return []
        strings: list[str] = []
        for si in root.iter():
            if local_name(si.tag) == "si":
                strings.append(_t_text(si))
        return strings

    def _cell_styles(
        self, archive: zipfile.ZipFile, options: XlsxOptions,
        warnings: _Warnings,
    ) -> list[_StyleInfo]:
        """Resolve ``cellXfs`` entries to date-ness flags."""
        blob = self._load_member(
            archive, STYLES,
            max_bytes=options.max_member_bytes,
            warnings=warnings, what="styles",
            warn_missing=False,
        )
        if blob is None:
            return []
        try:
            root = parse_xml(blob, what="styles.xml")
        except ValueError as exc:
            warnings.add("parse-error", str(exc))
            return []

        custom: dict[int, str] = {}
        numfmts_el = None
        cellxfs_el = None
        for el in root.iter():
            name = local_name(el.tag)
            if name == "numFmts":
                numfmts_el = el
            elif name == "cellXfs":
                cellxfs_el = el
        if numfmts_el is not None:
            for nf in children_named(numfmts_el, "numFmt"):
                try:
                    fmt_id = int(attr(nf, "numFmtId") or "0")
                except ValueError:
                    continue
                code = attr(nf, "formatCode")
                if code:
                    custom[fmt_id] = code

        styles: list[_StyleInfo] = []
        if cellxfs_el is not None:
            for xf in children_named(cellxfs_el, "xf"):
                try:
                    num_fmt_id = int(attr(xf, "numFmtId") or "0")
                except ValueError:
                    num_fmt_id = 0
                code = custom.get(num_fmt_id)
                styles.append(
                    _StyleInfo(
                        is_date=_is_date_numfmt(num_fmt_id, code)
                    )
                )
        return styles

    # -- sheets ---------------------------------------------------------------

    def _parse_sheet(
        self,
        archive: zipfile.ZipFile,
        member: str,
        *,
        shared: list[str],
        styles: list[_StyleInfo],
        options: XlsxOptions,
        warnings: _Warnings,
    ) -> list[TableRow] | None:
        """Parse one worksheet into positioned ``TableRow``s."""
        blob = self._load_member(
            archive, member,
            max_bytes=options.max_member_bytes,
            warnings=warnings, what="worksheet",
        )
        if blob is None:
            return None
        try:
            root = parse_xml(blob, what="worksheet")
        except ValueError as exc:
            warnings.add("parse-error", f"{member}: {exc}")
            return None

        # cells[(row0, col0)] = TableCell ; merges recorded separately
        cells: dict[tuple[int, int], TableCell] = {}
        merges: list[tuple[int, int, int, int]] = []  # r0,c0,r1,c1
        sheet_data = None
        merge_cells_el = None
        for el in root.iter():
            name = local_name(el.tag)
            if name == "sheetData":
                sheet_data = el
            elif name == "mergeCells":
                merge_cells_el = el
        if sheet_data is None:
            return []

        def cell_text(c: ET.Element) -> str:
            ctype = attr(c, "t") or "n"
            if ctype == "inlineStr":
                is_el = child_named(c, "is")
                return _t_text(is_el) if is_el is not None else ""
            v_text = _first_v_text(c)
            if v_text is None:
                return ""
            if ctype == "s":
                try:
                    return shared[int(v_text)]
                except (ValueError, IndexError):
                    return ""
            if ctype == "b":
                return "TRUE" if v_text == "1" else "FALSE"
            if ctype == "str":
                return v_text
            if ctype == "e":
                return f"#{v_text}"
            if ctype == "d":
                return v_text
            # numeric (default)
            try:
                style_idx = int(attr(c, "s") or "0")
            except ValueError:
                style_idx = 0
            is_date = (
                0 <= style_idx < len(styles) and styles[style_idx].is_date
            )
            try:
                number = float(v_text)
            except ValueError:
                return v_text
            return _excel_serial_to_text(number, is_date)

        cell_count = 0
        for row_el in children_named(sheet_data, "row"):
            for c_el in children_named(row_el, "c"):
                ref = attr(c_el, "r")
                pos = _split_ref(ref) if ref else None
                if pos is None:
                    continue
                r0, c0 = pos
                text = cell_text(c_el)
                cells[(r0, c0)] = TableCell(text=text)
                cell_count += 1
                if cell_count > options.max_cells:
                    warnings.add(
                        "cell-limit",
                        f"Worksheet {member!r} exceeded "
                        f"{options.max_cells} cells; truncated",
                    )
                    break
            if cell_count > options.max_cells:
                break

        if merge_cells_el is not None:
            for mc in children_named(merge_cells_el, "mergeCell"):
                ref = attr(mc, "ref") or ""
                match = _MERGE_RE.match(ref.strip().upper())
                if match is None:
                    continue
                r1, c1 = int(match.group(2)) - 1, _col_index(match.group(1))
                r2, c2 = int(match.group(4)) - 1, _col_index(match.group(3))
                if r1 > r2 or c1 > c2:
                    continue
                origin = cells.get((r1, c1))
                if origin is None:
                    # Merge over empty cells still emits a spanned cell.
                    origin = TableCell(text="")
                    cells[(r1, c1)] = origin
                origin.row_span = max(r2 - r1 + 1, 1)
                origin.column_span = max(c2 - c1 + 1, 1)
                merges.append((r1, c1, r2, c2))

        if not cells:
            return []

        # Covered positions from merges are omitted from their rows so
        # downstream grid placement (which honors spans) lines up.
        covered: set[tuple[int, int]] = set()
        for r1, c1, r2, c2 in merges:
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    if (rr, cc) != (r1, c1):
                        covered.add((rr, cc))

        max_row = max(r for r, _c in cells)
        max_col = max(c for _r, c in cells)
        for _r1, _c1, r2, c2 in merges:
            max_row = max(max_row, r2)
            max_col = max(max_col, c2)

        rows: list[TableRow] = []
        last_row = -1
        gap_warned = False
        for r in range(max_row + 1):
            gap = r - last_row - 1
            if gap > _MAX_EMPTY_ROW_GAP:
                if not gap_warned:
                    warnings.add(
                        "empty-row-gap",
                        f"Worksheet {member!r} has a large empty row gap; "
                        "intermediate rows omitted",
                    )
                    gap_warned = True
                last_row = r - 1  # collapse the gap, keep later rows
            row_cells: list[TableCell] = []
            for c in range(max_col + 1):
                if (r, c) in covered:
                    continue
                cell = cells.get((r, c))
                row_cells.append(cell if cell is not None
                                 else TableCell(text=""))
            if not row_cells:
                row_cells = [TableCell(text="")]
            rows.append(TableRow(cells=row_cells))
            last_row = r
        return rows

    # -- document -------------------------------------------------------------

    def _build_document(
        self,
        archive: zipfile.ZipFile,
        *,
        infos: list[zipfile.ZipInfo],
        options: XlsxOptions,
        context: ParserContext,
        source_record: Any,
        warnings: _Warnings,
    ) -> Document:
        del infos

        try:
            workbook_blob = archive.read(WORKBOOK_MEMBER)
        except ZIP_MEMBER_ERRORS as exc:
            raise self.fail(
                "parse-error",
                f"Could not read {WORKBOOK_MEMBER}: {exc}",
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc
        try:
            workbook_root = parse_xml(workbook_blob, what="workbook.xml")
        except ValueError as exc:
            raise self.fail(
                "parse-error",
                str(exc),
                context=context,
                phase="parse",
                recoverable=False,
            ) from exc

        sheet_refs = self._sheet_refs(workbook_root)
        rels_blob = self._load_member(
            archive, WORKBOOK_RELS,
            max_bytes=options.max_member_bytes,
            warnings=warnings, what="workbook relationships",
        )
        rels: dict[str, str] = {}
        if rels_blob is not None:
            try:
                rels_root = parse_xml(rels_blob, what="workbook rels")
                rels = self._workbook_rels(rels_root)
            except ValueError as exc:
                warnings.add("parse-error", str(exc))

        shared = self._shared_strings(archive, options, warnings)
        styles = self._cell_styles(archive, options, warnings)

        items: list[DocumentItem] = []
        body_ids: list[Any] = []
        sheets_used = 0
        cells_used = 0
        truncated = False
        for index, ref in enumerate(sheet_refs):
            if sheets_used >= options.max_sheets:
                truncated = True
                break
            if ref.state != "visible" and not options.include_hidden:
                warnings.add(
                    "hidden-sheet",
                    f"Sheet {ref.name!r} is {ref.state}; skipped",
                )
                continue
            member = rels.get(ref.r_id)
            if member is None:
                warnings.add(
                    "missing-sheet",
                    f"Sheet {ref.name!r} has no resolvable target",
                )
                continue
            rows = self._parse_sheet(
                archive, member,
                shared=shared, styles=styles,
                options=options, warnings=warnings,
            )
            if rows is None:
                continue
            sheets_used += 1
            cells_used += sum(len(r.cells) for r in rows)
            table = TableItem(
                rows=rows,
                metadata={"sheet": ref.name, "sheet_index": index},
            )
            table.provenance.append(
                ProvenanceRecord(
                    source_id=source_record.id,
                    extraction_method="xlsx",
                    extractor=self.metadata.name,
                    extractor_version=self.metadata.version,
                )
            )
            section = SectionItem(
                level=1,
                title=ref.name,
                children=[table.id],
                metadata={"sheet": ref.name, "sheet_index": index},
            )
            section.provenance.append(
                ProvenanceRecord(
                    source_id=source_record.id,
                    extraction_method="xlsx",
                    extractor=self.metadata.name,
                    extractor_version=self.metadata.version,
                )
            )
            items.extend([section, table])
            body_ids.append(section.id)
        if truncated:
            warnings.add(
                "sheet-limit",
                f"Workbook has more than {options.max_sheets} sheets; "
                "remaining sheets skipped",
            )

        title = self._core_title(archive, options, warnings)
        metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
            "sheet_count": sheets_used,
        }
        if cells_used:
            metadata["cell_count"] = cells_used
        if warnings.items:
            metadata["warnings"] = warnings.items

        return Document(
            title=title,
            metadata=metadata,
            sources=[source_record],
            items=items,
            body=body_ids,
        )

    def _core_title(
        self,
        archive: zipfile.ZipFile,
        options: XlsxOptions,
        warnings: _Warnings,
    ) -> str | None:
        blob = self._load_member(
            archive, CORE_PROPS,
            max_bytes=options.max_member_bytes,
            warnings=warnings, what="core properties",
            warn_missing=False,
        )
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
