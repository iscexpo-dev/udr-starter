# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M11 XLSX parser."""

from __future__ import annotations

import io
import zipfile

import pytest

from udr_core.models.document import Document as UDRDocument
from udr_core.models.elements import SectionItem, TableItem
from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.registry import ParserRegistry
from udr_core.parsers.xlsx import XlsxOptions, XlsxParser
from udr_core.theme import render_html

MAIN_NS = (
    'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
)
REL_NS = (
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships"'
)
PKG_REL_NS = (
    'xmlns="http://schemas.openxmlformats.org/package/2006/'
    'relationships"'
)

WORKBOOK_XML = f"""<?xml version="1.0"?>
<workbook {MAIN_NS} {REL_NS}>
  <sheets>
    <sheet name="Data" sheetId="1" r:id="rId1"/>
    <sheet name="Second" sheetId="2" r:id="rId2"/>
    <sheet name="Secret" sheetId="3" state="hidden" r:id="rId3"/>
  </sheets>
</workbook>"""

RELS_XML = f"""<?xml version="1.0"?>
<Relationships {PKG_REL_NS}>
  <Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="worksheet" Target="worksheets/sheet2.xml"/>
  <Relationship Id="rId3" Type="worksheet" Target="worksheets/sheet3.xml"/>
</Relationships>"""

SHEET1_XML = f"""<?xml version="1.0"?>
<worksheet {MAIN_NS}>
  <sheetData>
    <row r="1">
      <c r="A1" t="s"><v>0</v></c>
      <c r="B1" t="s"><v>1</v></c>
    </row>
    <row r="2">
      <c r="A2"><v>42</v></c>
      <c r="B2" t="inlineStr"><is><t>Hello</t><r><t> World</t></r></is></c>
    </row>
    <row r="4">
      <c r="A4" t="b"><v>1</v></c>
      <c r="B4"><v>3.5</v></c>
      <c r="C4"><f>SUM(A2:B2)</f><v>7</v></c>
    </row>
  </sheetData>
  <mergeCells>
    <mergeCell ref="D1:E2"/>
    <mergeCell ref="A5:B5"/>
  </mergeCells>
</worksheet>"""

SHEET2_XML = f"""<?xml version="1.0"?>
<worksheet {MAIN_NS}>
  <sheetData>
    <row r="1"><c r="A1" t="inlineStr"><is><t>second sheet</t></is></c></row>
  </sheetData>
</worksheet>"""

SHEET3_XML = f"""<?xml version="1.0"?>
<worksheet {MAIN_NS}>
  <sheetData>
    <row r="1"><c r="A1" t="inlineStr"><is><t>secret</t></is></c></row>
  </sheetData>
</worksheet>"""

SHARED_XML = f"""<?xml version="1.0"?>
<sst {MAIN_NS} count="2" uniqueCount="2">
  <si><t>Name</t></si>
  <si><r><t>Va</t></r><r><t>lue</t></r></si>
</sst>"""

STYLES_XML = f"""<?xml version="1.0"?>
<styleSheet {MAIN_NS}>
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>
  </numFmts>
  <cellXfs count="2">
    <xf numFmtId="0"/>
    <xf numFmtId="164" applyNumberFormat="1"/>
  </cellXfs>
</styleSheet>"""

CORE_XML = """<?xml version="1.0"?>
<cp:coreProperties
  xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>Budget 2024</dc:title>
</cp:coreProperties>"""


def make_xlsx(members: dict[str, bytes | str] | None = None) -> bytes:
    files: dict[str, bytes | str] = {
        "xl/workbook.xml": WORKBOOK_XML,
        "xl/_rels/workbook.xml.rels": RELS_XML,
        "xl/worksheets/sheet1.xml": SHEET1_XML,
        "xl/worksheets/sheet2.xml": SHEET2_XML,
        "xl/worksheets/sheet3.xml": SHEET3_XML,
        "xl/sharedStrings.xml": SHARED_XML,
        "xl/styles.xml": STYLES_XML,
        "docProps/core.xml": CORE_XML,
    }
    if members:
        files.update(members)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            content = files[name]
            archive.writestr(
                name, content.encode() if isinstance(content, str) else content
            )
    return buffer.getvalue()


def parse_xlsx(
    data: bytes,
    *,
    options: XlsxOptions | None = None,
    name: str = "book.xlsx",
) -> UDRDocument:
    registry = ParserRegistry([XlsxParser()])
    return registry.parse(
        io.BytesIO(data),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def tables(doc: UDRDocument) -> list[TableItem]:
    return [i for i in doc.items if isinstance(i, TableItem)]


def grid_text(table: TableItem) -> list[list[str]]:
    return [[c.text for c in row.cells] for row in table.rows]


class TestWorkbook:
    def test_title_from_core_properties(self) -> None:
        doc = parse_xlsx(make_xlsx())
        assert doc.title == "Budget 2024"

    def test_sheet_sections_and_tables(self) -> None:
        doc = parse_xlsx(make_xlsx())
        sections = [i for i in doc.items if isinstance(i, SectionItem)]
        assert [s.title for s in sections] == ["Data", "Second"]
        assert len(tables(doc)) == 2
        assert doc.metadata["sheet_count"] == 2

    def test_hidden_sheet_skipped_with_warning(self) -> None:
        doc = parse_xlsx(make_xlsx())
        warnings = doc.metadata["warnings"]
        assert any(
            w["code"] == "hidden-sheet" and "Secret" in w["message"]
            for w in warnings
        )
        all_text = " ".join(
            c.text for t in tables(doc) for r in t.rows for c in r.cells
        )
        assert "secret" not in all_text

    def test_include_hidden(self) -> None:
        doc = parse_xlsx(
            make_xlsx(), options=XlsxOptions(include_hidden=True)
        )
        assert doc.metadata["sheet_count"] == 3

    def test_shared_and_inline_strings(self) -> None:
        doc = parse_xlsx(make_xlsx())
        grid = grid_text(tables(doc)[0])
        assert grid[0][:2] == ["Name", "Value"]
        assert grid[1][1] == "Hello World"

    def test_numbers_bools_and_formula_cache(self) -> None:
        doc = parse_xlsx(make_xlsx())
        grid = grid_text(tables(doc)[0])
        assert grid[1][0] == "42"
        assert grid[3][0] == "TRUE"
        assert grid[3][1] == "3.5"
        assert grid[3][2] == "7"  # cached <v>, not the formula text

    def test_sparse_rows_preserved(self) -> None:
        doc = parse_xlsx(make_xlsx())
        table = tables(doc)[0]
        # Sheet rows 1,2,4 plus merge row 5 -> 5 emitted rows; the
        # empty sheet row 3 becomes an empty-cell row.
        assert len(table.rows) == 5
        assert table.rows[2].cells[0].text == ""

    def test_merged_cells_become_spans(self) -> None:
        doc = parse_xlsx(make_xlsx())
        table = tables(doc)[0]
        # D1:E2 merge -> origin cell at row0 with spans; covered cells
        # are omitted from their rows.
        origin = table.rows[0].cells[3]
        assert origin.row_span == 2
        assert origin.column_span == 2
        # A5:B5 merge on the last row: single horizontally-spanned cell.
        last = table.rows[-1]
        assert last.cells[0].row_span == 1
        assert last.cells[0].column_span == 2

    def test_provenance_on_items(self) -> None:
        doc = parse_xlsx(make_xlsx())
        for item in doc.items:
            assert item.provenance
            assert item.provenance[0].extraction_method == "xlsx"
            assert item.provenance[0].source_id == doc.sources[0].id

    def test_metadata_sheet_info(self) -> None:
        doc = parse_xlsx(make_xlsx())
        table = tables(doc)[0]
        assert table.metadata["sheet"] == "Data"
        assert table.metadata["sheet_index"] == 0

    def test_renders_through_theme(self) -> None:
        doc = parse_xlsx(make_xlsx())
        html = render_html(doc, "udr-default")
        assert "Budget 2024" in html or "Data" in html
        assert "Name" in html and "42" in html


class TestCellValues:
    def _sheet_with_cells(self, cells_xml: str) -> UDRDocument:
        sheet = (
            f'<?xml version="1.0"?>\n<worksheet {MAIN_NS}>'
            f"<sheetData><row r=\"1\">{cells_xml}</row></sheetData>"
            "</worksheet>"
        )
        return parse_xlsx(make_xlsx({"xl/worksheets/sheet1.xml": sheet}))

    def test_error_cells(self) -> None:
        doc = self._sheet_with_cells(
            '<c r="A1" t="e"><v>DIV/0!</v></c>'
        )
        assert tables(doc)[0].rows[0].cells[0].text == "#DIV/0!"

    def test_boolean_false(self) -> None:
        doc = self._sheet_with_cells('<c r="A1" t="b"><v>0</v></c>')
        assert tables(doc)[0].rows[0].cells[0].text == "FALSE"

    def test_iso_date_cells(self) -> None:
        doc = self._sheet_with_cells(
            '<c r="A1" t="d"><v>2024-01-15</v></c>'
        )
        assert tables(doc)[0].rows[0].cells[0].text == "2024-01-15"

    def test_styled_date_serial(self) -> None:
        # Serial 45292 = 2024-01-01; style index 1 -> numFmtId 164 date.
        doc = self._sheet_with_cells(
            '<c r="A1" s="1"><v>45292</v></c>'
        )
        assert tables(doc)[0].rows[0].cells[0].text == "2024-01-01"

    def test_builtin_date_numfmt(self) -> None:
        styles = STYLES_XML.replace(
            '<xf numFmtId="164" applyNumberFormat="1"/>',
            '<xf numFmtId="14" applyNumberFormat="1"/>',
        )
        sheet = (
            f'<?xml version="1.0"?>\n<worksheet {MAIN_NS}>'
            '<sheetData><row r="1">'
            '<c r="A1" s="1"><v>45292</v></c>'
            "</row></sheetData></worksheet>"
        )
        doc = parse_xlsx(make_xlsx({
            "xl/styles.xml": styles,
            "xl/worksheets/sheet1.xml": sheet,
        }))
        assert tables(doc)[0].rows[0].cells[0].text == "2024-01-01"

    def test_unstyled_number_not_date(self) -> None:
        doc = self._sheet_with_cells('<c r="A1"><v>45292</v></c>')
        assert tables(doc)[0].rows[0].cells[0].text == "45292"

    def test_empty_cells_and_missing_values(self) -> None:
        doc = self._sheet_with_cells(
            '<c r="A1"/><c r="B1" t="s"><v>99</v></c>'
            '<c r="C1" t="inlineStr"><is></is></c>'
        )
        cells = tables(doc)[0].rows[0].cells
        assert cells[0].text == ""
        assert cells[1].text == ""  # shared-string index out of range
        assert cells[2].text == ""


class TestRobustness:
    def test_not_a_zip(self) -> None:
        with pytest.raises(ParseError):
            parse_xlsx(b"this is not a zip file at all")

    def test_ole_container_is_encrypted(self) -> None:
        ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
        with pytest.raises(ParseError) as excinfo:
            parse_xlsx(ole)
        assert excinfo.value.code == "encrypted"

    def test_missing_workbook(self) -> None:
        data = make_xlsx()
        # Rebuild without xl/workbook.xml.
        src = zipfile.ZipFile(io.BytesIO(data))
        names = [n for n in src.namelist() if n != "xl/workbook.xml"]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as out:
            for name in names:
                out.writestr(name, src.read(name))
        with pytest.raises(ParseError) as excinfo:
            parse_xlsx(buf.getvalue())
        assert excinfo.value.code == "not-xlsx"

    def test_corrupt_member_warns_not_fails(self) -> None:
        data = make_xlsx({"xl/worksheets/sheet2.xml": b"\xff\xfe bad xml"})
        doc = parse_xlsx(data)
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "parse-error" for w in warnings)
        # First sheet still parses.
        assert doc.metadata["sheet_count"] == 1

    def test_max_sheets(self) -> None:
        doc = parse_xlsx(make_xlsx(), options=XlsxOptions(max_sheets=1))
        assert doc.metadata["sheet_count"] == 1
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "sheet-limit" for w in warnings)

    def test_max_cells_truncates(self) -> None:
        doc = parse_xlsx(make_xlsx(), options=XlsxOptions(max_cells=3))
        warnings = doc.metadata.get("warnings", [])
        assert any(w["code"] == "cell-limit" for w in warnings)

    def test_deterministic(self) -> None:
        data = make_xlsx()
        first = parse_xlsx(data)
        second = parse_xlsx(data)
        sig1 = [
            (i.kind, getattr(i, "title", ""),
             [[c.text for c in r.cells] for r in
              getattr(i, "rows", [])])
            for i in first.items
        ]
        sig2 = [
            (i.kind, getattr(i, "title", ""),
             [[c.text for c in r.cells] for r in
              getattr(i, "rows", [])])
            for i in second.items
        ]
        assert sig1 == sig2
