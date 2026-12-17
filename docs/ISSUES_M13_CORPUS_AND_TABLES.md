# M13 — Golden corpus expansion & PDF table detection

Two roadmap items: the cross-format golden corpus now covers every
supported ingestion format (P0), and the PDF parser detects
tabular text geometrically on ingest (P1).

## Golden corpus expansion

`tests/golden/generate.py` gained `make_xlsx()`, `make_pptx()`, and
`make_odt()` — deterministic hand-built zip fixtures carrying the same
semantic content as the existing corpus members where the format
allows: the "Golden Sample" title, a heading, a paragraph, a
Name/Value table, an image, and a list.

`tests/test_golden.py` maps each fixture to its parser and asserts:

- shared invariants for all eleven fixtures (document validity,
  provenance, non-empty body) — unchanged code paths;
- `TestPackageFixtures` — format-specific structure:
  - **XLSX**: one `TableItem` per sheet section with the expected
    cell grid (`Name`/`Value` header row, `Alpha`/`1`, `Beta`/`2`).
  - **PPTX**: two slides -> two `Page`s + `SectionItem`s; every leaf
    item carries page-space `LayoutReference` geometry; the picture
    shape materializes an `Asset`.
  - **ODT**: heading hierarchy -> nested `SectionItem`s; the
    `table:table` -> `TableItem`; the `text:list` -> `GroupItem`;
    `draw:image` -> `Asset`.

The fuzz/cross-format equivalence tests pick the new fixtures up
automatically through the shared `FIXTURES` parametrization.
`generate.py` carries a file-level `# ruff: noqa: E501` for the
embedded XML, matching the convention used by the parser test files.

## PDF table detection

`src/udr_core/parsers/pdf/extract.py` — `detect_tables()` runs per
page on visual `Line`s **before** paragraph blocking, so tabular rows
that would otherwise be glued into one block are intercepted first.

Pipeline per page:

1. `group_lines(fragments)` — unchanged baseline clustering.
2. `detect_tables(lines)` — returns `(TableSpec list, consumed line
   indices)`.
3. `blocks_for_lines(lines, skip=consumed)` — paragraph grouping with
   consumed lines removed; a skipped line forces a block boundary so
   prose before/after a table never merges across it.

Detection heuristic (deliberately conservative — ambiguity stays text
flow):

- A candidate row is a line with >= 2 text fragments (>= 2 cells).
- A run needs >= 3 consecutive row-like lines (vertical gap <=
  1.6 x line height).
- Fragment x-starts cluster into column anchors (tolerance
  `max(2.5pt, 0.3 x font)`). Every fragment must land within tolerance
  of an anchor — a stray fragment rejects the whole run.
- Every column must be populated by >= half the rows (sparse
  "columns" are noise, not structure).
- Every line must use >= 2 columns, and on every row the gap between
  fragments in adjacent columns must exceed
  `max(3pt, 0.6 x font)` — a gutter, not a word space. This is what
  keeps justified prose with mid-line text-op splits out.
- An all-bold first row sets `header_row_count = 1`.

`TableSpec` -> `TableItem` via `PdfParser._table_to_item`: grid cells
from per-column fragment joins, page-space `LayoutReference` bbox,
`source_page` provenance, `metadata["detected"] = "pdf-geometry"`.
Detected items interleave with text items in y-order per page, so
`Document.body` reading order is preserved.

### Limitations (documented, intentional)

- **Single-fragment rows are invisible**: a row emitted as one text
  op (e.g. `Name    Value` with literal spacing) has no column signal
  and remains text flow. Detecting those would require whitespace-gap
  analysis inside fragment text — a possible future refinement.
- **Bordered/ruled tables** are detected by text alignment only; ruling
  lines are ignored (pypdf doesn't expose them anyway).
- **Merged cells / row spans** are not reconstructed — each row emits
  its populated columns; empty cells stay empty strings.
- The heuristic can false-positive on artificially regular two-column
  prose; the gutter and column-usage checks bound this, and
  `detect_tables=False` disables the feature entirely.

## Verification

- **645 tests pass** (+25: 7 PDF table-detection tests covering
  detection, header rows, reading order, 2-row/single-fragment/
  misaligned rejection, the disable option, and the table-only
  `no-text-layer` edge case; plus the new golden fixture assertions).
- `ruff check .` clean; `mypy src/udr_core` clean (110 files).
- Golden corpus regenerated deterministically; all eleven fixtures
  parse and satisfy their semantic assertions.
