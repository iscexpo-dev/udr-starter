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

Built-ins: `markdown` (GFM), `html` (semantic HTML5), `plaintext`.
CLI: `udr-export INPUT.udr.json [-o out.ext] [--exporter NAME]
[--exporter-options JSON|@file]`; the exporter is inferred from the
output suffix when `-o` is given.

Exporters should document fidelity limits and unsupported item kinds.
They must not mutate the input document and must never fetch remote
asset URIs.

## Processor contract

Processors return a document and append a `TransformationRecord`. They should preserve original source provenance and distinguish inferred/generated values from extracted values.

## Compatibility and trust

- `manifest.api_version` must match a supported UDR plugin API version.
- Plugin name and `(plugin, extension_name)` identifiers must be unique.
- Discovery must not import or execute plugins.
- Loading executes third-party Python code in-process and must be explicit.
- M0–M1 does not provide sandboxing, package signatures, or a marketplace.
