# M5 — Round-trip export

Status: **complete** (exporters for Markdown, HTML, plain text; `udr-export` CLI).

## Scope

UDR is not only an ingestion target: a `Document` can be serialized back
to a source-like format. M5 adds the exporter plugin layer and the first
exporters, closing the ingest -> UDR -> render/export loop.

## What was built

- `src/udr_core/exporters/` — exporter plugin package:
  - `base.py` — `ExporterOptions` (`include_furniture`), generic
    `BaseExporter[OptionsT]` with typed `options_model`, and document
    walking helpers (`item_map`, `iter_children`).
  - `registry.py` — `ExporterRegistry` mirroring `ProcessorRegistry`:
    named registration, `exporter-required`/`unknown-exporter`/
    `invalid-options`/`exporter-error` structured `ExporterError`s,
    options validated against each exporter's Pydantic model
    (`extra="forbid"`), and `guess_exporter_for_path` suffix inference
    (`.md`, `.html`, `.txt`).
  - `markdown.py` — GitHub-flavored Markdown: ATX headings at
    `SectionItem.level`/`heading_level`, `-`/`N.` lists honoring
    `list_style`/`start`/`task_state` with indentation nesting,
    GFM pipe tables (alignment via `column_align`) with an HTML
    `<table>` fallback for header-less tables or cell spans, pictures as
    `![alt](uri)` + caption, quotes as `> `, footnotes as `[^id]:`,
    blockquotes, runs as `**`/`*`/`~~`/`` ` ``/`<u>`/links, extension
    items as HTML comments, furniture opt-in via `include_furniture`.
  - `html.py` — semantic HTML5: `<h1>`–`<h6>`, `<div>`-scoped section
    nesting, `<ul>`/`<ol start>`, `<table>` with `thead`/`tbody`/
    `colspan`/`rowspan`/`align`, `<figure>` only when a caption exists
    (bare `<img>` otherwise), inline run tags, `<aside class="footnote">`,
    furniture as `<header>`/`<footer>`/`<div class="udr-furniture">`,
    `fragment` and `lang` options, full document shell by default.
  - `plaintext.py` — visible-text extraction (lossy by design).
  - `cli.py` — `udr-export INPUT.udr.json [-o out.ext] [--exporter NAME]
    [--exporter-options JSON|@file]`; exporter inferred from the output
    suffix when `-o` is given; `-` reads UDR JSON from stdin.
- `pyproject.toml` — `udr-export` script entry.
- `tests/test_exporters.py` — 40 tests: registry behavior, per-format
  content assertions, non-mutation, CLI exit codes, and signature
  round-trips through the M4.9 golden corpus.

## Key design decisions

- **`<div>` section wrappers, not `<section>`.** The HTML parser maps
  `section`/`article`/`main`/`aside` to `GroupItem`s, which would add
  wrapper noise on re-import. `<div>` is transparent to the parser yet
  still scopes heading stacks, so `SectionItem` nesting — including
  content that follows a nested subsection — survives a round-trip
  exactly. Verified empirically.
- **Bare `<img>` without captions.** `<figure>` reparses as
  `GroupItem(role="figure")`; a captionless picture exports as a bare
  `<img>` to preserve the `PictureItem` shape.
- **GFM tables only when they fit.** `header_row_count == 0` or any
  `row_span`/`column_span > 1` falls back to an HTML `<table>` block,
  which the Markdown parser reads back losslessly.
- **Signature round-trip tests** reuse the M4.9 `signature()` helper:
  Markdown and HTML exports of the golden Markdown/HTML/EPUB fixtures
  re-parse to identical semantic signatures; export is byte-stable
  across a double round-trip.

## Fidelity limits (documented, not silent)

- Markdown cannot express underline (exported as `<u>` inline HTML,
  which the Markdown parser currently keeps literal), title-role text
  items (exported as `#` headings), footnote *definitions* keep `[^id]`
  labels but inline reference runs rely on the flattened text, and
  `ExtensionItem` payloads degrade to HTML comments (HTML exporter keeps
  the JSON in `<pre class="udr-extension">`).
- Provenance, layout geometry, page records, and asset checksums are
  not represented in text exports; they remain in the UDR JSON.
- HTML export of `role="title"`/`"caption"`/`"footnote"` text items uses
  `<h1>`/`<p class="caption">`/`<aside class="footnote">` — roles are
  hints, not guaranteed to re-parse identically.
- Exporters never fetch remote asset URIs; `data:` URIs and local paths
  are emitted verbatim.

## Deferred

- DOCX/EPUB/RTF export (same plugin pattern; heavier lifecycles).
- Markdown renderer options (wrapping, TOC generation, heading offsets).
- Lossless round-trip for every UDR feature (provenance-preserving
  export would need a UDR-native format, e.g. the JSON itself).
- `udr-convert --format html|md` convenience alias (currently
  `udr-export` is the dedicated path).
