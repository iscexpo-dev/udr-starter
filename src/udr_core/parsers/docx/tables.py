# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Table conversion: ``w:tbl`` -> ``TableItem``.

Preserves grid structure: ``w:gridSpan`` -> ``column_span``,
``w:vMerge`` -> ``row_span`` (continuation cells are folded into the
originating cell, never duplicated), ``w:tblHeader`` rows ->
``header_row_count``, and table alignment -> metadata. Nested tables
become sibling ``TableItem``s flagged with ``nested_table`` metadata
because ``TableCell`` cannot hold block children.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from docx.oxml.ns import qn

from udr_core.models.elements import (
    DocumentItem,
    TableCell,
    TableItem,
    TableRow,
)
from udr_core.models.inline import TextRun
from udr_core.parsers.docx.inline import paragraph_inline
from udr_core.parsers.docx.ooxml import (
    SDT,
    SDT_CONTENT,
    TBL,
    TC,
    TR,
    P,
)

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State


def convert_table(
    tbl_element: Any,
    *,
    part: Any,
    state: _State,
    style_map: Any,
    numbering: Any,
    part_name: str,
    table_index: int | None,
    layer: str = "body",
) -> tuple[DocumentItem | None, list[DocumentItem]]:
    """Convert one ``w:tbl``; returns ``(table_item, nested_items)``."""
    rows_out: list[TableRow] = []
    nested: list[DocumentItem] = []
    header_rows = 0
    seen_non_header = False
    open_merges: dict[int, TableCell] = {}

    for tr in _iter_rows(tbl_element):
        is_header_row = _is_header_row(tr)
        if is_header_row and not seen_non_header:
            header_rows += 1
        elif not is_header_row:
            seen_non_header = True

        cells: list[TableCell] = []
        col = 0
        cell_pos = 0
        for tc in _iter_cells(tr):
            tc_pr = tc.find(qn("w:tcPr"))
            col_span = _grid_span(tc_pr)
            vmerge = _vmerge(tc_pr)

            if vmerge == "continue":
                origin = open_merges.get(col)
                if origin is not None:
                    origin.row_span += 1
                # Continuation cells are not re-emitted; the merge is
                # represented once on the originating cell.
            else:
                # A fresh cell ends any merge previously open here.
                for span_col in range(col, col + col_span):
                    open_merges.pop(span_col, None)
                cell_text, cell_runs, nested_here = _convert_cell(
                    tc,
                    part=part,
                    state=state,
                    style_map=style_map,
                    numbering=numbering,
                    part_name=part_name,
                    row=len(rows_out),
                    cell_index=cell_pos,
                )
                nested.extend(nested_here)
                cell = TableCell(
                    text=cell_text,
                    is_header=is_header_row,
                    row_span=1,
                    column_span=col_span,
                    runs=cell_runs,
                )
                cells.append(cell)
                if vmerge == "restart":
                    for span_col in range(col, col + col_span):
                        open_merges[span_col] = cell
            col += col_span
            cell_pos += 1
        if not cells:
            # Row fully covered by vertical merges: keep the row with a
            # single empty placeholder so row counts stay honest.
            cells = [TableCell(text="", is_header=is_header_row)]
        rows_out.append(TableRow(cells=cells))

    if not rows_out:
        rows_out = [TableRow(cells=[TableCell(text="")])]

    metadata: dict[str, Any] = {}
    align = _table_align(tbl_element)
    if align:
        metadata["table_align"] = align

    item = TableItem(
        rows=rows_out,
        header_row_count=header_rows,
        layer=layer,
        metadata=metadata,
    )
    _finish(item, tbl_element, part_name, table_index, state)
    return item, nested


def _finish(
    item: DocumentItem,
    element: Any,
    part_name: str,
    index: int | None,
    state: _State,
) -> None:
    from udr_core.parsers.docx import provenance

    item.provenance.append(
        provenance.record(state.source_id, state.extractor, state.extractor_version)
    )
    item.metadata = {
        **item.metadata,
        **provenance.location_metadata(part_name, table_index=index),
    }
    state.items.append(item)


def _iter_rows(tbl_element: Any) -> Iterator[Any]:
    """Yield ``w:tr`` descendants that are direct table rows."""
    for child in tbl_element:
        if child.tag == TR:
            yield child
        elif child.tag == SDT:
            content = child.find(SDT_CONTENT)
            if content is not None:
                for sub in content:
                    if sub.tag == TR:
                        yield sub


def _iter_cells(tr_element: Any) -> Iterator[Any]:
    for child in tr_element:
        if child.tag == TC:
            yield child
        elif child.tag in (P,):
            continue
        elif child.tag == SDT:
            content = child.find(SDT_CONTENT)
            if content is not None:
                for sub in content:
                    if sub.tag == TC:
                        yield sub


def _is_header_row(tr_element: Any) -> bool:
    tr_pr = tr_element.find(qn("w:trPr"))
    return tr_pr is not None and tr_pr.find(qn("w:tblHeader")) is not None


def _grid_span(tc_pr: Any) -> int:
    if tc_pr is None:
        return 1
    node = tc_pr.find(qn("w:gridSpan"))
    if node is None:
        return 1
    try:
        return max(1, int(node.get(qn("w:val"), "1")))
    except ValueError:
        return 1


def _vmerge(tc_pr: Any) -> str | None:
    if tc_pr is None:
        return None
    node = tc_pr.find(qn("w:vMerge"))
    if node is None:
        return None
    value = node.get(qn("w:val"))
    return "restart" if value == "restart" else "continue"


def _table_align(tbl_element: Any) -> str | None:
    tbl_pr = tbl_element.find(qn("w:tblPr"))
    if tbl_pr is None:
        return None
    jc = tbl_pr.find(qn("w:jc"))
    if jc is None:
        return None
    value = jc.get(qn("w:val"))
    return value if value in ("left", "center", "right") else None


def _cell_blocks(tc: Any) -> Iterator[tuple[str, Any]]:
    """Yield ``(kind, element)`` block children of a cell."""
    for child in tc:
        if child.tag in (P, TBL):
            yield ("p" if child.tag == P else "tbl", child)
        elif child.tag == SDT:
            content = child.find(SDT_CONTENT)
            if content is not None:
                for sub in content:
                    if sub.tag == P:
                        yield ("p", sub)
                    elif sub.tag == TBL:
                        yield ("tbl", sub)


def _convert_cell(
    tc: Any,
    *,
    part: Any,
    state: _State,
    style_map: Any,
    numbering: Any,
    part_name: str,
    row: int,
    cell_index: int,
) -> tuple[str, list[TextRun] | None, list[DocumentItem]]:
    """Extract ``(text, runs, nested_items)`` from a table cell.

    ``runs`` is only populated when at least one paragraph carries
    formatting; when present it always reconstructs ``text`` exactly
    (the theme renderer uses runs instead of the plain text).
    """
    paragraphs: list[Any] = []
    nested: list[DocumentItem] = []
    for kind, element in _cell_blocks(tc):
        if kind == "p":
            paragraphs.append(element)
        else:
            _item, nested_items = convert_table(
                element,
                part=part,
                state=state,
                style_map=style_map,
                numbering=numbering,
                part_name=part_name,
                table_index=None,
                layer="body",
            )
            if _item is not None:
                _item.metadata = {
                    **_item.metadata,
                    "nested_table": True,
                    "parent_row": row,
                    "parent_cell": cell_index,
                }
                nested.append(_item)
            nested.extend(nested_items)

    results = [
        paragraph_inline(p, part=part, state=state) for p in paragraphs
    ]
    text = "\n".join(r.text for r in results).strip("\n")

    if not any(r.runs for r in results):
        return text, None, nested

    runs: list[TextRun] = []
    for index, result in enumerate(results):
        if index:
            if runs:
                runs[-1].text += "\n"
            else:
                runs.append(TextRun(text="\n"))
        if result.runs:
            runs.extend(result.runs)
        elif result.text:
            runs.append(TextRun(text=result.text))
    # Reconcile with the stripped plain text: the separator join above
    # may leave edge newlines that ``text`` stripped.
    joined = "".join(r.text for r in runs)
    if joined != text:
        runs = _rebalance_runs(runs, text)
    return text, (runs or None), nested


def _rebalance_runs(
    runs: list[TextRun], text: str
) -> list[TextRun]:
    """Adjust run texts so they concatenate to ``text`` exactly."""
    if "".join(r.text for r in runs) == text:
        return runs
    # Fall back to a single plain run carrying the exact text; inline
    # formatting inside the cell is degraded but never lossy.
    return [TextRun(text=text)]
