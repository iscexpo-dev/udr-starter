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

## Parser contract

```python
from typing import Any, BinaryIO, Mapping
from udr_core import Document

class MyParser:
    name = "my-format"

    def parse(
        self,
        source: BinaryIO,
        *,
        options: Mapping[str, Any] | None = None,
    ) -> Document:
        ...
```

Parser requirements:

- Return a `Document` that passes core validation.
- Declare a `Source` and attach `ProvenanceRecord` values to extracted items where possible.
- Never invent page geometry; omit it when unavailable.
- Preserve body/furniture distinctions when the source makes them available.
- Put source-specific residual information in namespaced metadata.
- Apply resource limits to untrusted input.

## Exporter contract

```python
class MyExporter:
    name = "my-format"

    def export(self, document, destination, *, options=None) -> None:
        ...
```

Exporters should document fidelity limits and unsupported item kinds. They must not mutate the input document.

## Processor contract

Processors return a document and append a `TransformationRecord`. They should preserve original source provenance and distinguish inferred/generated values from extracted values.

## Compatibility and trust

- `manifest.api_version` must match a supported UDR plugin API version.
- Plugin name and `(plugin, extension_name)` identifiers must be unique.
- Discovery must not import or execute plugins.
- Loading executes third-party Python code in-process and must be explicit.
- M0–M1 does not provide sandboxing, package signatures, or a marketplace.
