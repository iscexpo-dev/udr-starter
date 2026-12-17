# M14 — Embedded TrueType fonts for PDF output

Closes the "font embedding" P1 roadmap item. The PDF renderer gained
opt-in TTF embedding so non-WinAnsi text (accents, Greek, CJK with an
appropriate font, symbols) renders correctly instead of degrading to
`?`.

## What was built

**`src/udr_core/renderers/pdf/ttf.py`** — a minimal sfnt parser
(stdlib `struct` only):

- `EmbeddedFontData.from_file()/from_bytes()` reads `head`
  (units-per-em, bbox), `hhea` (ascent/descent, metric count),
  `maxp` (glyph count), `hmtx` (advance widths incl. the repeated
  long-metric tail), `cmap` (best Unicode subtable — format 12
  preferred, format 4 fallback, both fully parsed), and `name`
  (family name, Windows records preferred).
- Guards: 64 MiB file cap, table-directory bounds checks, glyph/metric
  count sanity, cmap output caps — malformed fonts raise `TtfError`,
  never crash the render.
- Only `glyf` TrueType programs (`\x00\x01\x00\x00`/`true`/`typ1`
  sfnt versions) are accepted; CFF/`OTTO` raises `TtfError`.

**`fonts.py`** — `PdfFont` now wraps either a base-14 name or an
`EmbeddedFontData`:

- `char_width`/`text_width` use real `hmtx` advances normalized to
  1000 em, so wrapping metrics match the embedded font.
- `pdf_token(text)` emits `(literal)` for base-14 or `<hex>` glyph-id
  strings for composite fonts, recording `used_glyphs` for resource
  generation. Characters absent from the font's `cmap` are skipped.
- `widths_entry()`/`tounicode_cmap()` generate the `/W` array and
  `/ToUnicode` CMap covering only drawn glyphs.
- `FontTable(embedded={style: data})`: styles resolve
  bold+italic -> bold -> italic -> regular with fallback to
  `regular`; identical font data is shared so a style fallback never
  duplicates the embedded program. `code` always stays base-14
  Courier.

**`writer.py`** — `_write_embedded_font` emits five objects per
embedded font: `/Type0` (Identity-H, ToUnicode), `/CIDFontType2`
(`CIDToGIDMap /Identity` — CIDs *are* glyph ids — plus `/W` and
`/DW 1000`), `/FontDescriptor` (Flags 4, normalized bbox/ascent/
descent, `/FontFile2`), the raw TTF stream (`/Length1`), and the
`/ToUnicode` stream. `_Page.text` now goes through
`font.pdf_token`, so flow, geometry, table-cell, and marker text all
share the path.

**`options.py`/`renderer.py`** — `PdfRenderOptions.font_regular`,
`font_bold`, `font_italic`, `font_bold_italic` (``.ttf`` paths,
`extra="forbid"` preserved). `_load_embedded_fonts` parses each
unique path once (dedup by resolved path) per render.

## Verification

- **656 tests pass** (+11: TTF parser metrics/errors, Type0/CIDFont/
  FontFile2/ToUnicode object structure, Unicode extraction through
  pypdf, unmapped-char skipping, bold->regular fallback, Courier for
  code, single-embed dedup, geometry-mode embedding, missing-file
  error). Font-dependent tests skip cleanly when DejaVu is absent.
- `ruff check .` clean; `mypy src/udr_core` clean (111 files).
- Manual check: `Café α→€ — naïve` extracts intact from the rendered
  PDF via pypdf (ToUnicode path exercised).

## Limitations (documented)

- **No subsetting** — the entire TTF program embeds (~700 KB for
  DejaVu). Correctness first; subsetting is a possible optimization.
- **No synthetic bold/italic** — styles without a matching file render
  in the regular face (honest, not fake emboldening).
- **`.notdef` never drawn** — unmapped characters are omitted from the
  string rather than boxed; layout width may slightly overestimate.
- Only single-code-unit `cmap` subtables are parsed; format 14
  (Unicode variation sequences) is ignored.
