# M12 — Presentation & OpenDocument ingestion

PPTX (M12.1), ODT (M12.2), and shared OOX/ODF package infrastructure
(M12.3). Both parsers are dependency-free (`zipfile` +
`xml.etree.ElementTree`) and follow the XLSX container-safety
conventions established in M11.

## M12.3 — Shared package infrastructure

`src/udr_core/parsers/package.py` centralizes what PPTX/ODT/XLSX all
need:

- `OLE_MAGIC` / `is_ole_container` — OLE compound files (encrypted or
  legacy binary) -> `encrypted` ParseError.
- `check_zip_container` — ZIP sanity, `not-package` / `archive-bomb` /
  `archive-too-large` / `parse-error` codes, compression-ratio guard.
- `open_archive` — guarded `ZipFile` open.
- `PackageReader` — member lookup by package path with
  `max_member_bytes` caps, missing-member warnings, encrypted-entry
  detection, and corrupt-member tolerance (warn + `None`).
- `parse_rels` / `rels_member_for` / `part_dir` / `resolve_part` —
  OPC `_rels/*.rels` relationship resolution (PPTX/DOCX-style parts).
- `PackageWarnings` — structured `{code, message}` warning list that
  lands in `Document.metadata["warnings"]`.

ODT uses `META-INF/manifest.xml` + root-relative `xlink:href`s rather
than `.rels`, so it consumes the reader/warnings/safety half only.

## M12.1 — PPTX parser

`src/udr_core/parsers/pptx/` — `PptxParser` + `PptxOptions`.

A presentation is a **spatial** document: every slide becomes a
`Page` record (dimensions from `p:sldSz` EMU -> pt, default 720x540)
and a `SectionItem` (title from the title placeholder, else the slide
layout name, else `Slide N`). Shapes become items **in z-order** with
`LayoutReference`s in page space — geometry-mode PDF rendering
reproduces slide layout.

- **Shapes**: `p:sp`/`p:cxnSp` `p:txBody` paragraphs -> `TextItem`s.
  Title/body/datetime/footer placeholders set `role`; `pPr lvl` ->
  `metadata["indent_level"]`, `algn` -> alignment metadata. Group
  transforms (`p:grpSp` chOff/chExt) accumulate offsets.
- **Runs**: `a:rPr` bold/italic/underline/strike, `sz` -> uniform
  `metadata["font_size"]` hint; `a:br` -> `\n`; `a:fld` -> plain runs;
  `a:hlinkClick r:id` -> external rel -> `TextRun.link`.
- **Tables**: `a:tbl` graphic frames -> `TableItem`. `gridSpan` ->
  `column_span` (it already counts `hMerge` continuation cells),
  `rowSpan` -> `row_span` with `vMerge`/`vspan` continuation tracking.
- **Pictures**: `p:pic` `a:blip r:embed` -> slide rels -> media part ->
  `materialize()` -> `Asset` + `PictureItem` (alt from shape name).
- **Notes**: `notesSlide` rel -> `p:notes` text ->
  `section.metadata["speaker_notes"]`.
- **Masters/layouts**: slide `slideLayout` rel -> `p:cSld@name` ->
  `section.metadata["layout"]` / title fallback.
- Charts/SmartArt/OLE graphic frames warn `unsupported-graphic` and
  skip; hidden shapes (`hidden="1"`) skip; corrupt slides warn
  `parse-error` and are skipped without failing siblings.

`PptxOptions`: `max_slides` (500), `max_shapes` (10 000),
`max_member_bytes` (64 MiB), `include_notes`, `include_masters`.

## M12.2 — ODT parser

`src/udr_core/parsers/odt/` — `OdtParser` + `OdtOptions`.

ODT keeps its own style/layout semantics rather than imitating DOCX:

- **Structure**: `text:h` -> `SectionItem` hierarchy via
  `text:outline-level` stack (paragraphs/lists/tables after a heading
  nest inside it until a same-or-higher heading closes it);
  `text:section` -> named `SectionItem` container that headings nest
  beneath.
- **Inline**: mixed content walk preserves `el.text`/`tail`; `text:span`
  and `text:a` resolve `text:style-name` through `style:parent-style-name`
  chains into `TextRun` bold/italic/underline/strike/code (Courier-ish
  font names) and `link`; `text:s`/`text:tab`/`text:line-break` ->
  space/tab/newline.
- **Styles**: character properties indexed from both `styles.xml`
  (`office:styles`/`automatic-styles`/`master-styles`) and
  `content.xml` `office:automatic-styles`; `fo:font-size` parsed
  (pt/pc/in/cm/mm) -> uniform `metadata["font_size"]`.
- **Lists**: `text:list` -> `GroupItem(role=list)`;
  `text:list-style` with `list-level-style-number` -> `ordered`,
  bullet -> `bullet`; nested `text:list` -> nested groups;
  `text:list-item` paragraphs -> `role="list_item"`.
- **Tables**: `table:table` -> `TableItem`;
  `number-columns-spanned`/`number-rows-spanned` -> spans,
  `covered-table-cell` folded into origin, `number-columns-repeated`
  expanded (cap 100 + `cell-repeat-truncated` warning),
  `table-header-rows` -> `header_row_count`/`is_header`.
- **Media**: `draw:frame/draw:image @xlink:href` -> package member ->
  `Asset` + `PictureItem`; text boxes recurse transparently.
- **Notes**: `office:footnote`/`office:endnote` citation ->
  `TextRun.footnote` label + note-body paragraphs ->
  `role="footnote"` items; `office:annotation` -> `annotation` items
  (`OdtOptions.include_notes`).
- **Furniture**: used `style:master-page` `style:header`/`style:footer`
  -> `layer="header"/"footer"` furniture items
  (`include_headers_footers`); master-page/page-layout names ->
  `metadata["page_layouts"]`.
- **Title**: `meta.xml` `dc:title`, else first heading.
- Hidden content (`text:display="none"`) skipped unless
  `include_hidden`.

`OdtOptions`: `max_member_bytes` (64 MiB), `include_notes`,
`include_headers_footers`, `include_hidden`.

## Verification

- 43 new tests: `tests/test_pptx.py` (21), `tests/test_odt.py` (22) —
  hand-built OOXML/ODF zip fixtures covering structure, geometry,
  styles/runs/links, lists, tables/spans/repeats, media, notes,
  furniture, and all robustness paths (OLE->encrypted, non-ZIP,
  missing parts, corrupt members, option gates, determinism,
  document-graph validation).
- Suite: **620 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (110 files).
- CLI verified: `udr-convert deck.pptx` and `udr-convert doc.odt` ->
  valid UDR JSON.

## Known limitations

- **PPTX**: shape-internal text truncation at `max_shapes`; tables
  spanning pages are not split (slide = one page); chart data,
  SmartArt, OLE objects skipped with warnings; master/placeholders
  beyond title/layout-name are not merged into slide content.
- **ODT**: page geometry is not fabricated — ODF paginates at render
  time, so `Page` records and `LayoutReference`s are absent;
  page-layout names are metadata only. Nested tables inside cells
  contribute text but not structure; `section-source` (linked)
  headers/footers unsupported; tracked deletions are dropped,
  insertions preserved.
- Both: `number-columns-repeated`/large grids bounded by
  `max_member_bytes` + repeat cap, not a dedicated cell limit.
