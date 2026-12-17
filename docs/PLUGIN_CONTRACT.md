# UDR Plugin Contract (v0.1 draft)

## Package registration

Third-party Python distributions advertise a plugin factory or class using the entry-point group `udr.plugins`:

```toml
[project.entry-points."udr.plugins"]
my_plugin = "my_plugin:MyPlugin"
```

A plugin object implements `UDRPlugin`:

```python
from udr_core import PluginManifest, UDRRegistry

class MyPlugin:
    manifest = PluginManifest(
        name="org.example.my-plugin",
        version="1.0.0",
        api_version="0.1",
        capabilities=["element_schema"],
    )

    def register(self, registry: UDRRegistry) -> None:
        registry.register_extension_model(
            plugin="org.example.my-plugin",
            name="custom_block",
            model=MyPayload,
        )
```

## Extension element schema

```python
from pydantic import BaseModel, ConfigDict

class MyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: str
    display_mode: str = "block"
```

Serialized extension item:

```json
{
  "kind": "extension",
  "id": "4f2e9a6d-6a3a-4a35-82a6-171a7a5e8e6c",
  "layer": "body",
  "plugin": "org.example.my-plugin",
  "name": "custom_block",
  "version": "1.0.0",
  "data": {
    "expression": "a + b",
    "display_mode": "block"
  }
}
```

## Parser contract (M4.1)

Implemented in `udr_core.parsers` (`src/udr_core/parsers/`). Parsers subclass
`BaseParser` (or implement `ParserPlugin`) and are registered by name:

```python
from typing import BinaryIO, ClassVar
from pydantic import BaseModel
from udr_core.models.document import Document
from udr_core.parsers.base import BaseParser, ParserContext, ParserMetadata

class ReversedOptions(BaseModel):
    model_config = {"extra": "forbid"}

class MyParser(BaseParser):
    metadata = ParserMetadata(
        name="my-format",
        version="0.1.0",
        media_types=["application/x-mine"],
        extensions=[".mine"],
        priority=100,
    )
    options_model: ClassVar[type[BaseModel]] = ReversedOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: ReversedOptions,
        context: ParserContext,
    ) -> Document:
        data = self.read_source(source, context)  # size-capped, no guesswork
        ...
        # build Document; attach Source via self.make_source() and
        # provenance via self.provenance(...). Fail via self.fail(...).
```

`ParserRegistry` selects deterministically (priority desc, name asc) by
media type, extension, or explicit `--parser`. Options dicts are validated
against the parser's `options_model` (`extra="forbid"` recommended); unknown
keys are a recoverable `invalid-options` `ParseError`.

`ParserPlugin` protocol (in `udr_core.plugins`) matches this contract for
discovery; `ParserRegistry.load_entry_points()` is the explicit opt-in that
imports plugin code. Discover never imports.

Parser requirements:

- Return a `Document` that passes core validation.
- Declare a `Source` and attach `ProvenanceRecord` values to extracted items where possible.
- Never invent page geometry; omit it when unavailable.
- Preserve body/furniture distinctions when the source makes them available.
- Put source-specific residual information in namespaced metadata.
- Apply resource limits to untrusted input.
- Raise `ParseError` (code/message/parser/phase/source/page_number/recoverable/details); never leak tracebacks.
- Parsers do not know how themes render the output.

### Asset storage convention (M4.8)

Parsers that extract binary payloads (DOCX, EPUB, image, …) must never
embed bytes in the `Document`. When `ParserContext.assets_dir` is set
(`udr-convert --assets-dir DIR`), write files there and set `Asset.uri`
to the written path; otherwise embed a `data:` URI so the document stays
self-contained. Always populate `Asset.sha256`/`byte_size`/`media_type`
when bytes are available. `udr_core.assets` provides the
`AssetStore` contract (`read`/`path`) with `FileUriAssetStore`
(paths, `file://`, `data:`) and `DirectoryAssetStore` (filename lookup
in a directory) implementations, plus `resolve_asset_bytes` and
`populate_checksums` helpers. Remote URLs are never fetched.

`udr-report FILE.udr.json` (or `-` for stdin) emits a JSON
provenance-completeness report: items lacking `ProvenanceRecord`s,
assets lacking `sha256`, and document statistics. It is informational —
exit code is 0 for any schema-valid document.

### Parser completeness conventions (M9)

- **Markdown front matter** (`MarkdownOptions.front_matter`, default
  on): a leading `---` fenced `key: value` block is extracted into
  `Document.metadata["front_matter"]` (flat scalars, `#` comments,
  inline `[a, b]` lists, bool/int/float/null coercion) and masked from
  the body so token line numbers and provenance offsets are unchanged.
  `lang`/`language` maps to `Document.language`; a non-empty string
  `title` overrides the heading-derived title. Unterminated or empty
  blocks are ignored.
- **EPUB table of contents** (`EpubOptions.include_toc`, default on):
  the EPUB3 `<nav epub:type="toc">` document (manifest `properties`
  containing `nav`) is preferred; EPUB2 NCX via the spine `toc`
  idref is the fallback (also used when the nav member is missing).
  Entries land in `Document.metadata["toc"]` as
  `[{"title", "href", "depth", "fragment"?}]` with `href` resolved to
  a package member path relative to the archive root.
- **PDF link annotations** (`PdfOptions.extract_links`, default on):
  `/Link` annotations with a `/URI` action are matched to `TextItem`s
  by bounding-box center and recorded as `TextRun.link`. Internal
  `/Dest`/`/GoTo` links and non-URI actions are skipped; rects are
  converted from PDF bottom-left to the extractor's top-left space.

### Package-format conventions (M12)

OOXML (`pptx`) and ODF (`odt`) packages share
`parsers/package.py`: OLE container -> `encrypted`, ZIP sanity ->
`not-package`/`archive-bomb`, per-member size caps, missing members
warn rather than fail, and corrupt members degrade to warnings while
siblings still parse.

- **PPTX** (`PptxOptions`): each slide -> `Page` (EMU->pt from
  `p:sldSz`) + `SectionItem`; shapes -> items in z-order with
  page-space `LayoutReference` geometry, so geometry-mode PDF output
  reproduces slide layout. Title placeholders feed
  `SectionItem.title`; speaker notes -> `metadata["speaker_notes"]`;
  slide layout names -> `metadata["layout"]`. Unsupported graphics
  (charts, SmartArt, OLE) warn `unsupported-graphic`.
- **ODT** (`OdtOptions`): `text:h` -> `SectionItem` hierarchy by
  `text:outline-level`; `text:list` -> `GroupItem(role=list)`;
  `table:table` -> `TableItem` with ODF spans/repeats/header rows;
  `draw:image` -> `Asset`; footnotes/endnotes -> `role="footnote"`
  items; master-page headers/footers -> `furniture`. ODF has no fixed
  pages, so no `Page`/`LayoutReference` geometry is fabricated —
  page-layout names land in `metadata["page_layouts"]`.

### Corpus & detection conventions (M13)

- **Golden corpus**: `tests/golden/generate.py` emits deterministic
  fixtures for every supported format — `sample.txt/.md/.html/.pdf/
  .png/.docx/.epub/.xlsx/.pptx/.odt` — sharing semantic content where
  the format allows (title, heading, paragraph, Name/Value table,
  image, list). `tests/test_golden.py` parses each fixture and asserts
  the shared invariants plus format-specific structure; the same
  fixtures feed the fuzz/cross-format equivalence tests.
- **PDF table detection** (`PdfOptions.detect_tables`, default on):
  per page, visual lines carrying >=2 text fragments are clustered
  into runs; a run of >=3 lines whose fragment x-starts form stable
  columns (every fragment within tolerance of a column anchor, every
  column populated by >=half the rows, and every inter-column gap wide
  enough to be a gutter rather than a word space) becomes a
  `TableItem` (`metadata["detected"] = "pdf-geometry"`). An all-bold
  first row sets `header_row_count=1`. Detected lines are consumed —
  they do not also appear as paragraph text — and ambiguous regions
  degrade to ordinary text flow. Single-fragment rows (one text op per
  row) carry no column signal and are never detected.

## Exporter contract (M5)

Implemented in `udr_core.exporters`. Exporters subclass
`BaseExporter[OptionsT]` (or satisfy the `ExporterPlugin` protocol) and
are registered by name in `ExporterRegistry`:

```python
from typing import BinaryIO, ClassVar
from pydantic import BaseModel
from udr_core.exporters.base import BaseExporter, ExporterOptions
from udr_core.models.document import Document

class CsvOptions(ExporterOptions):
    model_config = {"extra": "forbid"}
    delimiter: str = ","

class CsvExporter(BaseExporter[CsvOptions]):
    name: ClassVar[str] = "csv"
    options_model: ClassVar[type[BaseModel]] = CsvOptions

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: CsvOptions,
    ) -> None:
        # write bytes to destination; never mutate ``document``
        ...
```

`ExporterRegistry.export(document, destination, *, exporter_name,
options)` validates options against `options_model` (`extra="forbid"`
recommended) and wraps unexpected exceptions in `ExporterError` with
structured codes (`unknown-exporter`, `exporter-required`,
`invalid-options`, `exporter-error`). `guess_exporter_for_path` maps
output suffixes to built-in exporters.

Built-ins: `markdown` (GFM), `html` (semantic HTML5), `plaintext`,
`pdf` (see the renderer contract below).
CLI: `udr-export INPUT.udr.json [-o out.ext] [--exporter NAME]
[--exporter-options JSON|@file]`; the exporter is inferred from the
output suffix when `-o` is given (`.pdf` maps to the `pdf` exporter).

Exporters should document fidelity limits and unsupported item kinds.
They must not mutate the input document and must never fetch remote
asset URIs.

## Renderer contract (M6)

`udr_core.renderers.pdf` renders a `Document` to PDF 1.4 bytes via
`render_pdf(document, *, options)` / `PdfRenderer().render(...)`.
`PdfRenderOptions` (`extra="forbid"`): `page_size` (`a4`/`letter`),
`margin`, `base_font_size`, `use_source_layout`, `title`,
`include_furniture`, `producer`, and the M14 font options
`font_regular`/`font_bold`/`font_italic`/`font_bold_italic` (paths to
`.ttf` files).

Two layout strategies:

- **Flow** (default): top-to-bottom typesetting with word wrapping,
  heading sizes, nested lists, grid tables, pictures, quotes, and
  captions; paginates automatically.
- **Geometry** (`use_source_layout=True`, the default): when every
  leaf item carries page-space `LayoutReference` geometry in points
  and the document declares `Page` records, items are placed at their
  recorded positions — primarily for PDF→PDF reproduction. Any
  ineligible item kind falls back to flow layout.

Images: JPEG bytes embed verbatim (`/DCTDecode`); PNG is decoded
(stdlib `zlib` + unfiltering) to `/FlateDecode` samples with `/SMask`
for alpha. Palette/interlaced PNGs and other formats degrade to an
italic alt-text placeholder. Remote asset URIs are never fetched.

`ExtensionItem`s and plugin payloads have no generic PDF
representation and are skipped. Underline/strike render as rules.
`TextRun.link` values emit real `/Link` `/URI` annotations (M10):
contiguous words sharing a URI merge into one annotation rect in both
flow and geometry modes. Tables that fit on a single page render with
accurate `row_span`/`column_span` geometry — spanning cells cover the
union of their rows/columns and interior grid lines are omitted;
oversized tables fall back to row-by-row flow where spans are honored
for placement but spanning-cell text is clipped to its anchor row.

Fonts (M14): by default text uses the PDF base-14 fonts
(Helvetica/Courier, WinAnsi — non-Latin characters degrade to `?`).
Setting any `font_*` option embeds a TrueType program unsubsetted as
`/FontFile2` behind a `/Type0` `/Identity-H` composite font: CIDs are
glyph ids, `/W` and `/ToUnicode` cover only the glyphs actually drawn,
and any character the font's `cmap` maps renders correctly. Styles
without a dedicated file fall back to `font_regular`; `code` style
always uses base-14 Courier; characters the font cannot map are
skipped. Only `.ttf` (glyf) programs are supported — CFF/OTF raises
`TtfError`.

## Sandbox contract (M7)

`udr_core.sandbox.run_sandboxed(fn, args, kwargs, *, policy)` runs any
callable in a child process under a `SandboxPolicy`
(`timeout_seconds`, `max_memory_mb`, `max_result_bytes`).

**Security model — read before deploying untrusted plugins.** The
sandbox provides *resource isolation*, not *hostile-code isolation*:

- It is **not a security boundary**. The child process runs with the
  same OS privileges as the parent: it can read/write the filesystem,
  open network connections, and spawn further processes. A malicious
  plugin is not contained.
- `max_memory_mb` is best-effort: it relies on `RLIMIT_AS` (Unix) and
  is skipped silently on platforms without `resource` support. It is
  a guard against runaway allocation, not a hard quota.
- `timeout_seconds` and `max_result_bytes` are enforced by the parent
  and are reliable.

For genuinely untrusted plugins, run UDR inside an OS-level isolation
boundary — container, VM, seccomp/AppArmor profile, or a separate
service — and treat the in-process sandbox as defense-in-depth only.
Do not expose `--sandbox` as a substitute for that boundary.

All three registries accept `sandbox=` (a `SandboxPolicy` or mapping;
`None`/absent = inline execution, strictly opt-in):

- `ParserRegistry.parse(..., sandbox=...)` — buffers the source and
  parses in the child.
- `ProcessorRegistry.process(..., sandbox=...)`.
- `ExporterRegistry.export(..., sandbox=...)` — exports to a buffer
  in the child; the parent writes the destination.

`SandboxError` codes (`sandbox-timeout`, `sandbox-memory`,
`sandbox-crash`, `sandbox-result-too-large`, `sandbox-unavailable`)
map onto each registry's error type preserving the code. Plugin
exceptions propagate unchanged. CLIs: `--sandbox` on `udr-convert`
(parse + `--process`) and `udr-export`.

## URL safety policy

All link targets (`TextRun.link`) and image sources (`TextRun.image`,
`PictureItem`/`Asset` URIs) pass through `udr_core.urls` before becoming
markup or PDF link annotations:

- Allowed link schemes: `http`, `https`, `mailto`, `tel`, `ftp`, plus
  relative URLs, fragments, query strings, and protocol-relative URLs.
- Allowed image sources: the link schemes above plus raster `data:`
  URIs (`data:image/png|jpeg|gif|webp|bmp`). SVG and other active
  `data:` types are rejected.
- Everything else (`javascript:`, `vbscript:`, `data:` non-raster,
  `file:`, unknown schemes) is dropped at emission — the text content
  is preserved, the unsafe target is not.

ASCII whitespace/control characters inside a scheme are ignored during
detection, so obfuscated forms like `java\tscript:` are blocked. This
policy is enforced identically by the HTML exporter, Markdown
exporter, theme HTML renderer, PDF renderer, and the HTML parser on
ingest. Plugins that emit URLs must apply `udr_core.urls.safe_link` /
`safe_image_src` (or `is_safe_link` / `is_safe_image_src`) themselves —
the core cannot police plugin-generated markup.

## Processor contract

Processors return a document and append a `TransformationRecord`. They should preserve original source provenance and distinguish inferred/generated values from extracted values.

## Compatibility and trust

- `manifest.api_version` must match a supported UDR plugin API version.
- Plugin name and `(plugin, extension_name)` identifiers must be unique.
- Discovery must not import or execute plugins.
- Loading executes third-party Python code in-process and must be explicit.
- M0–M1 does not provide sandboxing, package signatures, or a marketplace.
