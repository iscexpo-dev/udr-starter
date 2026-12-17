# M4 — Document Format Integration Engine

**Goal:** Convert real-world documents (PDF, DOCX, HTML, Markdown, EPUB, images) into validated UDR documents via the plugin ecosystem, with faithful provenance — then render them through any M3 theme without re-parsing the source.

Critical acceptance criterion: **the same UDR document must render through different themes without re-parsing the original source.**

## Issue 1 — Parser plugin API and lifecycle (M4.1)

- [x] Formalize `ParserPlugin` contract: `metadata` (name, version, MIME types, extensions, priority), typed Pydantic `options_model`, `can_parse()`, `parse(source, options, context) -> Document`.
- [x] Add a `udr-convert` CLI: `udr-convert input.<ext> -o document.json --parser <name>`.
- [x] Parser registry: resolve parser by file extension/media type/explicit name; deterministic ordering (priority desc, name asc); structured `ParseError` with format diagnostics.
- [x] Parser options schema: each parser declares an options model; unknown options rejected (`invalid-options`, recoverable).
- [x] Provenance contract: parsers must emit `Source` + `ProvenanceRecord` entries; missing evidence stays absent (never fabricated). `BaseParser` helpers: `read_source` (size cap), `make_source` (sha256), `provenance`, `fail`.
- [x] Plugin loader: `ParserRegistry.load_entry_points()` is the explicit opt-in; `discover_plugin_entry_points` still never imports code.
- [x] Contract tests: `PlainTextParser` (built-in reference parser) plus fixture parsers in `tests/test_parsers.py` round-trip end-to-end, including a no-core-changes custom parser.

## Issue 2 — Markdown ingestion (M4.2, first real parser)

- [x] Block mapping: headings -> `SectionItem` hierarchy (level + `title_runs`), paragraphs -> `TextItem`, lists -> `GroupItem(role=list)` + `TextItem(role=list_item)` (nested lists wrapped in `list_item` groups), fenced/indented code -> `udr.markdown:code_block` extension, quotes -> `role="quote"`/blockquote groups, GFM tables -> `TableItem` (header rows, column align in metadata), `---` -> `udr.markdown:thematic_break`, task lists -> `task_state` metadata.
- [x] Inline structure: additive `TextRun` model (`models/inline.py`) on `TextItem.runs`, `TableCell.runs`, `SectionItem.title_runs` — bold/italic/code/strike/links/footnotes/inline images preserved; plain `text`/`title` remain flattened fallbacks. Raw inline HTML stays literal text.
- [x] Images -> `PictureItem` + `Asset` records with `uri` references (no binary embedding, no fetching); inline images -> `TextRun.image` + `Asset`.
- [ ] Front matter -> `Document.metadata`; title inference rules documented. (Deferred: no front-matter plugin enabled in M4.2; title = first heading text.)
- [x] Provenance: `extraction_method="markdown"`, char-offset `source_span` + `metadata.source_lines` per block; `Source.sha256` recorded.
- [x] Security: `allow_html="disabled"` default (HTML rules off), `max_nesting` bound, `read_source` size cap, no remote fetching.
- [x] Options: `MarkdownOptions` — `gfm` master switch + per-feature overrides (tables/strikethrough/tasklists/autolink/linkify/footnotes), `allow_html`, `max_nesting`, encoding.
- [x] Engine: `markdown-it-py` (CommonMark) + `mdit-py-plugins` (footnote, tasklists, gfm_autolink); GFM rules enabled individually.

## Issue 3 — HTML ingestion (M4.3)

- [x] Dependency choice: stdlib `html.parser` — zero new deps, exact line/col via `getpos()`, never fails on malformed input. Tradeoff: not full HTML5 tree construction (no foster parenting/adoption agency); scoped implied-end-tag rules (`_LIST_SCOPE`/`_TABLE_SCOPE`/`_BUTTON_SCOPE`) cover the common recovery cases.
- [x] Map semantic HTML (`h1`-`h6` -> `SectionItem` hierarchy incl. inside `main`/`section`/`article` wrappers via container-local stacks, `p` -> `TextItem`, `ul`/`ol` -> `GroupItem(role=list)` with `list_item` wrappers + `start` metadata, nested lists preserved, task checkboxes -> `task_state`, `dl` -> definition-list group, `blockquote` -> `role="quote"`, `pre` -> `udr.html:code_block`, `hr` -> `udr.html:thematic_break`, `table` -> `TableItem` with `rowspan`/`colspan`/`align`/`caption`/header rows, `figure`+`figcaption` -> `PictureItem` merge or `role="figure"` group, `img` -> `PictureItem`/asset or inline image run).
- [x] Inline: `TextRun` conversion for `strong`/`b`, `em`/`i`, `code`, `del`/`s`/`strike`, `a` (href+title, `base_url` resolution), `img`, `br`, `sub`/`sup`-adjacent text; whitespace collapsed browser-style.
- [x] Page furniture: top-level `header`/`footer`/`nav` outside article-like ancestors -> `furniture` with matching `layer`; configurable via `furniture_tags`.
- [x] Asset handling: relative `src`/`href` resolved against `base_url`; remote URLs kept as `uri` — never fetched.
- [x] Security: `script`/`style`/`iframe`/`object`/`embed`/`svg`/`math`/`template` etc. dropped; event-handler attributes ignored; `javascript:`/`vbscript:`/`data:` link schemes stripped (incl. embedded-control-char bypass); alt text preserved when `src` missing.
- [x] Resource limits: `max_source_bytes` read cap plus `HtmlOptions.max_nesting` (default 100, max 128) — over-depth elements are dropped during tree building so pathological markup cannot exhaust recursion; content is preserved in the parent flow.
- [x] Provenance: `Source.sha256`, `extraction_method="html"`, `metadata.source_lines` {start,end} + `source_column` per item from tag positions.
- [x] Malformed-input robustness: unclosed/mismatched/truncated markup recovers via scoped auto-close rules; 61 acceptance tests cover recovery, security, Unicode/Bangla, determinism, provenance, theme rendering.

## Issue 4 — PDF ingestion (M4.4)

- [x] Dependency evaluation: **`pypdf`** chosen — pure Python, permissive license, active maintenance, `visitor_text` callback exposes per-fragment position/font/size. Rejected `pdfminer.six` (heavier dependency tree, slower) and `PyMuPDF` (AGPL/commercial dual license, binary wheels).
- [x] Page geometry -> `Page` records (mediabox dimensions, `pt`, top-left origin, rotation normalized) + `LayoutReference` bounding boxes per item.
- [x] Text runs -> `TextItem` with `source_page` provenance and `metadata.source_rect`; font-size outliers (char-weighted median baseline) become `role="heading"` items; bold/italic font names produce `TextRun`s.
- [x] Tables: **text-flow fallback** — `pypdf` provides no table detection, so tabular content degrades to positioned paragraphs. Documented limitation; real table detection is deferred (see Deferred).
- [x] Headers/footers -> furniture via repeated-region heuristic: margin-band text (`margin_fraction`, default 12%) normalized (digits -> `#`) and repeated on `min_repeat_pages` (default 2) pages becomes `header`/`footer` layer items in `Document.furniture`; `repeated_margins=False` disables.
- [x] Scanned PDFs: pages + `Source` provenance emitted with empty body and structured `metadata.warnings` entry (`no-text-layer`); `page-limit` warning when `max_pages` truncates.

## Issue 5 — DOCX ingestion (M4.5)

- [x] `python-docx` adopted for package/relationship access; all content traversal is targeted OOXML (`w:*` elements) so python-docx's high-level API gaps (numbering, tracked changes, comments, headers/footers variants) are covered without forking.
- [x] Styles -> heading levels/roles (`w:outlineLvl` -> style name -> `Heading N` fallback); `w:numPr` lists -> nested `GroupItem(role=list)` with computed markers; tables -> `TableItem` with header-row detection, `gridSpan`/`vMerge` spans (continuation cells folded into the origin, never duplicated), nested tables, and cell run reconciliation.
- [x] Images -> `Asset` records (sha256/byte_size/media type); written to `ParserContext.assets_dir` when provided, otherwise embedded as `data:` URIs; external image relationships warned, never fetched.
- [x] Headers/footers parts -> furniture items, emitted once per distinct `(part, variant)` so inherited section headers are not duplicated; `extract_headers_footers=False` disables.
- [x] Track-changes/comments: `DocxOptions.revisions` (`accept`/`reject`/`preserve`, default `accept`) governs `w:ins`/`w:del`/`w:moveFrom`/`w:moveTo`; comments -> `udr.docx:comment` extension items (author/date/anchor paragraph), `include_comments=False` disables.
- [x] Document order preserved: body `w:p`/`w:tbl` consumed interleaved (SDT unwrapped one level); no paragraph-first/table-first split.
- [x] Pagination discipline: section geometry (page size, margins, orientation) -> `metadata.sections`; explicit page breaks -> `page_break_before`; no invented page bounding boxes.
- [x] Provenance: every item carries `part` + structural indices (`paragraph_index`/`table_index`/`run_index`); `Source.extraction_method="docx"`.
- [x] Security/edge cases: OLE container -> `encrypted`; corrupt ZIP -> `parse-error`; missing `word/document.xml` -> `not-docx`; per-entry compression ratio >100 and >32 MiB entries -> `archive-bomb`; >512 MiB total -> `archive-too-large`; `w:altChunk`, drawings without relationships, and unknown features -> structured warnings, never fetched.

## Issue 6 — EPUB ingestion (M4.6)

- [x] EPUB = ZIP of XHTML + OPF manifest; each spine item is parsed by the **HTML parser** (`HtmlOptions` forwarded via `EpubOptions.html`, `base_url` pinned to the member path) — full HTML semantics carry over per chapter.
- [x] OPF metadata -> `Document` fields: `dc:title`/`dc:language`/`dc:creator`/`dc:publisher`/`dc:identifier`/`dc:date` -> title/language/`metadata.opf`; OPF3 `meta refines` item titles -> chapter titles; cover image (`properties="cover-image"`, `meta name="cover"`, `property="cover"`) -> `Asset` + `metadata.cover`.
- [x] Spine order defines reading order: each spine item becomes a `SectionItem` chapter (disable via `chapter_sections=False`); `metadata.chapters` records idref/href/member/title per chapter.
- [x] Assets: relative image references resolve inside the archive and are materialized to `assets_dir` or `data:` URIs (sha256/byte_size/media type populated); missing members -> `missing-asset` warning, never fetched.
- [x] Robustness: missing `META-INF/container.xml` or OPF -> `not-epub`; corrupt ZIP -> `parse-error`; compression-ratio/size bombs -> `archive-bomb`/`archive-too-large`; encrypted entries flagged and skipped; non-XHTML spine items, missing members/idrefs, duplicate members, oversized members -> structured warnings; `max_spine_items`/`max_member_bytes` bounds.

## Issue 7 — Image/OCR ingestion (M4.7)

- [ ] Image parser: dimensions/media type -> `Asset` + `PictureItem`; EXIF orientation noted in metadata.
- [ ] OCR as a **ProcessorPlugin**, not a parser: `ocr` processor wraps an image-only document, emits text items + provenance (`extraction_method="ocr"`, confidence where available).
- [ ] Optional `pytesseract`/`easyocr` integration behind explicit plugin install; never a hard dependency.

## Issue 8 — Asset management and provenance mapping (M4.8)

- [ ] `AssetStore` contract: resolve `asset_id`/`uri` to bytes or paths; local-dir and `file://` implementations.
- [ ] `--assets-dir` convention for parsers that extract binaries.
- [ ] Provenance completeness report: `udr-report` CLI listing items lacking provenance (info-level, not errors).
- [ ] Checksums: populate `Asset.sha256` when bytes are available.

## Issue 9 — Interoperability benchmarks (M4.9)

- [ ] Golden corpus: small fixtures per format (PDF, DOCX, HTML, MD, EPUB, image) with expected UDR invariants.
- [ ] Cross-format render test: same semantic document parsed from Markdown and HTML renders equivalent theme output (structural diff, not byte equality).
- [ ] Performance smoke: parse+render a representative document under a time budget; record baseline.
- [ ] Fuzz smoke: mutated/truncated inputs produce `ParseError`, never tracebacks.

## Deferred

- Markdown front matter -> `Document.metadata` (deferred from M4.2; see Issue 2 — title currently = first heading text).
- PDF table detection (pypdf exposes no table structure; would need a layout-analysis processor or a heavier extractor).
- PDF link annotations -> `TextRun.link`, embedded font subset decoding edge cases, rotated-text geometry.
- EPUB navigation documents (EPUB3 `nav.xhtml` landmarks / EPUB2 NCX TOC) — spine order is used as-is; a table-of-contents `GroupItem` is deferred.
- EPUB font obfuscation (IDPF FONT obfuscation) and DRM (Adobe/Adept) — encrypted entries are skipped with warnings, never decrypted.
- EPUB `linear="no"` spine items are included in reading order rather than segregated.
- XLSX/PPTX/RTF/ODT parsers (same plugin pattern applies later).
- OCR engine bundling, handwriting recognition, layout-ML table detection.
- Parser sandboxing beyond resource limits (parsers are trusted plugin code for now).
- Round-trip export back to source formats (M5 territory).
- Streaming/incremental parsing for very large documents.

## Acceptance criteria

- [ ] `udr-convert` parses at least Markdown, HTML, and PDF fixtures into schema-valid `Document`s.
- [ ] Every parsed item carries resolvable provenance to a declared `Source`.
- [ ] Parsed documents render through `udr-default` light and dark variants with zero source re-reads.
- [ ] Parser plugins are discovered but never auto-imported; loading is explicit.
- [ ] Malformed inputs raise structured `ParseError`s; fuzz smoke passes.
- [ ] `pytest`, `ruff check .`, `mypy src/udr_core` clean.
