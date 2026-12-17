# M10 — PDF renderer polish

Status: **complete**. Two deferred M6 limitations resolved:
clickable link annotations and accurate table spans.

## Link annotations

`TextRun.link` now produces real PDF link annotations in both layout
modes:

- `_Word` carries `link` through `_styled_words`/`_styled_lines`
  (including the `_wrap` hard-split path, which previously would have
  dropped it).
- `_emit_words` (shared by `_draw_line` and table cells) groups
  contiguous words by URI and registers one annotation rect per group
  via `_Page.link`; rect height is `size * 1.2` over the line's top
  edge. Different URIs and unlinked runs flush correctly.
- Geometry mode (`use_source_layout`) tracks link extents inline in
  `_text` with the same merge semantics.
- `PDFWriter.build` emits `/Annots` on each page: one indirect object
  per annotation —
  `<< /Type /Annot /Subtype /Link /Rect [...] /Border [0 0 0]
  /A << /S /URI /URI (...) >> >>` — with rects flipped from top-left
  layout space to PDF bottom-left. URIs are escaped through the same
  literal-string encoder as page text.

Verified with pypdf: subtype, `/A /S /URI`, `/URI` value, and sane
rect coordinates.

## Table spans

`table()` now splits into two paths after grid/width/height
computation:

- **`_table_fit`** — when `sum(row_heights)` fits within one page
  height, the table is drawn atomically: each originating cell is
  rendered once over the union rect of its `row_span`/`column_span`,
  text wraps to the combined cell width and clips to the combined
  height, header fill covers the full span, and grid lines are drawn
  per-segment skipping interiors covered by spanning cells (both
  horizontal and vertical boundaries).
- **`_table_flow`** — oversized tables keep the previous row-by-row
  paginated path; spans still govern placement but spanning-cell text
  is clipped to its anchor row (documented degradation, unchanged
  behavior).

Cell text drawing was unified through `_emit_words`, so table cells
now also honor underline/strike rules and link annotations.

## Verification

- 10 new tests in `tests/test_renderers_pdf.py`: URI annotation
  emission, same-link merging, distinct links, no-link absence,
  wrapped-link annotations across lines, table-cell links, rowspan
  text placement, colspan+rowspan grid rendering, tall-table
  pagination, spanned-table text extraction.
- Suite: **552 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (100 files).

## Remaining limitations

- Base-14 fonts only; no font embedding (unchanged).
- Link annotations cover the drawn extent of each contiguous run —
  justified text or mid-word wraps may produce slightly loose rects.
- Internal (non-URI) links are not emitted; only `TextRun.link`
  strings that look like URIs are written verbatim.
- Tables taller than a page still degrade span text clipping.
