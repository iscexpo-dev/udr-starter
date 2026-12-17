# M9 — Parser completeness

Status: **complete**. Closes the deferred parser items from M4:
Markdown front matter, EPUB nav/NCX table of contents, and PDF link
annotations.

## Scope

| Item | Implementation | Option |
| --- | --- | --- |
| Markdown front matter | `parsers/markdown/frontmatter.py` + parser wiring | `MarkdownOptions.front_matter` (default `True`) |
| EPUB TOC | `parsers/epub/toc.py` + `_parse_toc` in `parser.py` | `EpubOptions.include_toc` (default `True`) |
| PDF link annotations | `_link_annotations`/`_apply_link_annotations` in `parsers/pdf/parser.py` | `PdfOptions.extract_links` (default `True`) |

## Markdown front matter

`extract_front_matter` recognizes a document opening with a `---`
fence (optional BOM tolerated) closed by `---` or `...`, capped at
200 lines / 64 KiB. The supported subset is deliberately YAML-ish and
flat:

- `key: value` pairs; keys `[A-Za-z0-9_.-]+`
- blank lines and `#` comments skipped; indented (nested) lines ignored
- inline `[a, b]` lists; scalar coercion to bool/int/float/null;
  single/double-quoted strings unquoted

The fenced region is **masked to whitespace with newlines preserved**
before the Markdown engine sees it, so `token.map` line numbers and
`source_lines`/`source_span` provenance still point at the original
source. Results:

- `Document.metadata["front_matter"]` — the parsed dict (omitted when
  empty)
- `lang`/`language` → `Document.language`
- non-empty string `title` → `Document.title` (overrides heading
  fallback)

Unterminated fences and oversized blocks are treated as ordinary
Markdown — never fatal.

## EPUB table of contents

`parsers/epub/toc.py` extracts TOC entries in two flavors:

- **EPUB3 nav documents**: `<nav epub:type="toc">` inside the XHTML
  member found via a manifest item whose `properties` contains `nav`.
  Parsed with `html.parser` (two passes: strict `epub:type="toc"` first,
  then any `<nav>` fallback). List nesting (`ol`/`ul`) maps to `depth`.
- **EPUB2 NCX**: `<navMap>/<navPoint>` tree from the member referenced
  by the spine's `toc` idref (`OpfDocument.toc_idref`, captured from
  `<spine toc="...">`).

Hrefs are resolved against the TOC document's package path via
`resolve_member` (handles `../`, absolute `/` paths, and `#fragment`
splits). Output lands in `Document.metadata["toc"]`:

```json
[{"title": "Chapter Two", "href": "OEBPS/Text/ch2.xhtml",
  "depth": 0, "fragment": "details"}]
```

Precedence: nav document → NCX. If the nav member is missing or
unparseable, the NCX is still attempted (structured `missing-member` /
`toc-parse-error` warnings are emitted, never fatal). `include_toc=False`
skips extraction entirely.

## PDF link annotations

`PdfParser` now reads each page's `/Annots` after item construction
(`PdfOptions.extract_links`, default on):

- Only `/Subtype /Link` annotations with an `/A << /S /URI >>` action
  are collected; `/Dest`/`/GoTo` internal links and malformed entries
  are skipped.
- Annotation `/Rect` (PDF bottom-left user space) is normalized and
  flipped to the extractor's top-left page space using the page height.
- An item is linked when its bounding-box **center** falls inside the
  annotation rect — link annotations that span multiple text items link
  each covered item.
- The URI is written to `TextRun.link` on every run of the item (or a
  synthesized single run when the item was plain), preserving the
  `"".join(runs.text) == text` invariant. Existing run links are never
  overwritten.

## Verification

- 20 new tests: 8 Markdown front matter (extraction, masking, line
  preservation, language alias, disabled/unterminated/empty blocks,
  comment/ignored lines), 6 EPUB TOC (nav doc, NCX, disabled, absent,
  missing-member warning, nav→NCX fallback), 6 PDF links (attach,
  join invariant, no-annotation, out-of-rect, disabled, internal-dest
  ignored).
- Golden EPUB fixture regenerated with an EPUB3 nav document; corpus
  tests still pass.
- **542 tests pass**; `ruff check .` clean; `mypy src/udr_core` clean
  (100 files).

## Known limitations

- Front matter supports only the flat subset above; nested YAML is
  ignored rather than parsed.
- EPUB TOC is metadata only — it does not yet generate `SectionItem`
  navigation or affect reading order.
- PDF links attach at item granularity (bbox center), not per-run;
  rotated pages and link rects spanning partial lines may over- or
  under-approximate.
