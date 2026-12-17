# M11 — XLSX ingestion

Status: **complete**. First spreadsheet parser; establishes the
workbook → `TableItem` mapping that PPTX/ODT will follow.

## Scope

`src/udr_core/parsers/xlsx/` — `XlsxParser` + `XlsxOptions`, stdlib
`zipfile` + `ElementTree` only (no `openpyxl` dependency).

### Package reading

- `xl/workbook.xml` `<sheets>` → ordered sheet refs (`name`, `r:id`,
  `state`); `xl/_rels/workbook.xml.rels` resolves `r:id` → member path
  (external targets skipped).
- `xl/sharedStrings.xml` `<si>` → plain + rich-text runs (`<r><t>`),
  phonetic `<rPh>` excluded.
- `xl/styles.xml` `numFmts`/`cellXfs` → per-xf date detection:
  builtin date numFmtIds (14–17, 22, 27–36, 45–47, 50–58) or custom
  format codes containing date/time tokens.
- `docProps/core.xml` `dc:title` → `Document.title`.

### Cell mapping

Each cell `<c>` resolves by `t` attribute: `s` (shared string index),
`inlineStr` (`<is>` rich text concatenated), `str` (formula string
result), `b` (TRUE/FALSE), `e` (`#ERR`), `d` (ISO date verbatim),
default numeric → int when integral else `%.10g`; styled date xfs
convert the Excel serial (epoch 1899-12-30) to `YYYY-MM-DD` or
`YYYY-MM-DD HH:MM`. Formulas contribute the cached `<v>`, never the
`<f>` text.

### Structure

- Each visible worksheet → `TableItem` wrapped in a
  `SectionItem(level=1)` titled with the sheet name; `metadata.sheet`/
  `sheet_index` on both.
- Sparse sheets: empty interior rows/columns emit empty `TableCell`s
  so grid positions survive; gaps > 1000 rows collapse with an
  `empty-row-gap` warning.
- `<mergeCell>` ranges → `row_span`/`column_span` on the origin cell
  (created even over empty cells); covered positions are omitted so
  downstream span-aware grid placement lines up. Merges also extend
  the table's row/column bounds.
- Hidden/`veryHidden` sheets skipped with `hidden-sheet` warnings;
  `XlsxOptions.include_hidden` includes them.

### Safety

Same guards as EPUB/DOCX: OLE magic → `encrypted` ParseError (legacy
`.xls`/encrypted files), non-ZIP → `parse-error`, missing
`xl/workbook.xml` → `not-xlsx`, per-member >32 MiB with ratio >100 →
`archive-bomb`, >512 MiB total → `archive-too-large`, encrypted
entries skipped with warnings, corrupt members → `parse-error`
warning (other sheets still parse).

### Options

`XlsxOptions`: `include_hidden` (False), `max_sheets` (100),
`max_cells` (200 000 — truncation warns `cell-limit`),
`max_member_bytes` (64 MiB).

## Verification

- 25 tests in `tests/test_xlsx.py` with a hand-built OOXML fixture:
  sheet sections/tables, hidden-sheet skip + `include_hidden`,
  shared/inline/rich strings, numbers/bools/formula cache, sparse
  rows, merge spans, provenance, cell edge cases (errors, booleans,
  ISO dates, styled serials, builtin numFmts, out-of-range shared
  index), robustness (non-ZIP, OLE→encrypted, missing workbook,
  corrupt member, sheet/cell limits, determinism).
- Suite: **577 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (103 files).

## Known limitations

- No cell styling beyond date detection (fonts/colors/fills dropped).
- No charts, images, comments, defined names, or data validation.
- Date formatting is ISO-ish, not locale/format-code faithful;
  times render to minute precision.
- `t="str"`/shared-formula edge cases degrade to cached values or
  empty text.
- Worksheets become flat `TableItem`s — no intra-sheet section
  structure (sheets are the sections).
