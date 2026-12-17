# M6 — PDF Renderer

Status: **implemented** (flow + geometry layout, base-14 fonts,
image embedding, `pdf` exporter, `udr-export -o out.pdf`).

## Scope

Render a schema-valid `Document` to PDF 1.4 bytes. Two consumers:

- `udr_core.renderers.pdf.render_pdf(document, *, options)` /
  `PdfRenderer` — the renderer API.
- `udr_core.exporters.pdf.PdfExporter` — the `pdf` exporter in
  `ExporterRegistry`, so `udr-export doc.udr.json -o out.pdf` works
  with suffix inference and `--exporter-options`.

## Architecture

```
src/udr_core/renderers/pdf/
├── __init__.py      # PdfRenderOptions, PdfRenderer, render_pdf
├── options.py       # PdfRenderOptions (extra="forbid")
├── fonts.py         # base-14 font metrics + per-render FontTable
├── images.py        # PNG decode (zlib + unfilter), JPEG passthrough
├── writer.py        # low-level PDF object/xref/trailer builder
├── layout.py        # flow layout: wrap, headings, lists, tables, pics
└── renderer.py      # render_pdf entry; geometry mode selection
```

### Writer (`writer.py`)

Hand-rolled PDF 1.4 serializer — no new dependencies (pypdf is
parse-only). Deterministic object numbering: catalog, pages tree,
fonts, images (+SMasks), per-page content streams and page objects,
info dict; proper xref table and trailer. `_Page` helpers
(`text`/`line`/`fill_rect`/`image`) all take top-left layout
coordinates and convert to PDF bottom-left space internally.

### Fonts (`fonts.py`)

Base-14 fonts only (Helvetica, Helvetica-Bold/-Oblique/-BoldOblique,
Courier), WinAnsi encoding, no embedding. `PdfFont` carries AFM
advance widths for ASCII so wrapping/pagination are metric-accurate;
`FontTable` is per-render so output is deterministic.

### Flow layout (`layout.py`)

`_Flow` cursor with `ensure(height)` pagination. Handles: section
headings (level-scaled sizes), paragraphs by role (quote → bar,
footnote/caption → smaller indented/gray), nested lists honoring
`list_style`/`start`/`task_state`, grid tables (span-aware column
widths, header fill, wrapped cell text), pictures (scaled to content
width, height-capped), `ExtensionItem`s skipped, optional furniture.

### Geometry mode (`renderer.py`)

`use_source_layout=True` (default): when every leaf item
(TextItem/PictureItem) has a page-space `pt` `LayoutReference` and the
document declares `Page` records, `_Geometry` places items at their
recorded positions — PDF→PDF reproduction. Font size comes from
`metadata.font_size` (recorded by the PDF parser) or bbox height.
Runs split on `\n` via `_styled_lines` so multi-line blocks keep
per-line styling. Any ineligible item kind → flow fallback.

### Images (`images.py`)

JPEG embeds verbatim as `/DCTDecode`; PNG decodes in pure Python
(zlib inflate + all five scanline filters) to `/FlateDecode` RGB with
`/SMask` for alpha (gray+alpha and RGBA). Palette/interlaced PNGs and
other formats return `None` → italic alt-text placeholder. Remote
asset URIs are never fetched (`resolve_asset_bytes`).

## Bugs caught during verification

- `_Page.text` wrote baselines in PDF bottom-left space while every
  other helper took top-left coordinates — text rendered off-page.
- Geometry mode passed whole-item `runs` to each `\n`-split line,
  triplicating styled text — fixed with `_styled_lines`.
- Truncated PNG chunks leaked `struct.error` — chunk bounds now
  validated (returns `None` → placeholder).
- Words emitted as separate `Tj` ops lost spaces in text extraction —
  trailing space glyphs are now included in drawn strings.

## Limitations (documented, not bugs)

- Base-14 fonts only; no font embedding, no ligatures/kerned pairs.
- Non-ASCII text outside WinAnsi maps to `?`.
- ~~Links render as plain text~~ — resolved in M10 (`/Link` `/URI`
  annotations emitted for `TextRun.link`).
- ~~Table `row_span` is approximated~~ — resolved in M10 for
  single-page tables; oversized tables still clip spanning-cell text
  to the anchor row (flow fallback).
- JPEG color space assumed `/DeviceRGB`.
- Geometry mode requires uniform pt page geometry; mixed units fall
  back to flow.

## Verification

- 36 new tests in `tests/test_renderers_pdf.py`: pypdf round-trip
  (parse → extract_text), pagination, fonts/resources, table grid,
  underline/strike rules, PNG/JPEG embedding + SMask, placeholder
  fallback, PNG decoder edge cases, geometry mode + fallback,
  options validation, exporter registration, all 7 golden fixtures.
- Suite: **477 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (93 files).
- CLI: `udr-export tests/golden/sample.udr.json -o out.pdf` verified
  end-to-end.
