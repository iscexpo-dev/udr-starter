# Unified Document Representation (UDR)

**UDR** is an extensible, Pydantic-based document representation designed to normalize document content, hierarchy, layout, and provenance across formats.

The design borrows the *separation of concerns* behind WordPress: a stable core owns the content contract; plugins add capabilities; themes control presentation. Themes must never mutate document semantics.

> Status: **alpha / v0.1.0 starter**. The core data model and M0–M1 contracts are implemented as a starting point. Parser integrations, renderers, a theme engine, plugin sandboxing, and migration tooling are future milestones.

## Goals

- Represent text, tables, pictures, structural groups/sections, and plugin-defined content.
- Preserve reading order and hierarchy using stable item IDs and references.
- Separate main-body content from page furniture such as headers, footers, margins, and backgrounds.
- Attach zero or more layout regions to any item.
- Preserve source-level provenance and processing history.
- Keep content independent from themes, parsers, and exporters.
- Support separately installed Python plugins through an explicit registry/entry-point contract.

## Non-goals for v0.1

- Binary asset storage inside the JSON document.
- A PDF/DOCX parser or renderer.
- Pixel-perfect round-trip reconstruction of source documents.
- Automatic plugin execution or a security sandbox.
- A stable marketplace or theme package format.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
python scripts/generate_schema.py
```

Load the example:

```python
import json
from pathlib import Path
from udr_core import Document

payload = json.loads(Path("examples/minimal_document.json").read_text())
document = Document.model_validate(payload)
print(document.title)
```

## Core model

A `Document` stores items once in `items`. The `body`, `furniture`, and `unplaced` arrays contain root item IDs. `SectionItem` and `GroupItem` reference child IDs. This avoids duplicating an item when its tree position changes and makes cross-reference validation explicit.

`DocumentItem` is a discriminated union (`kind`): `text`, `table`, `picture`, `section`, `group`, or `extension`. Plugin-specific element payloads use the `extension` envelope and are validated by plugin-provided Pydantic models through `UDRRegistry`.

## WordPress-inspired separation

| WordPress concept | UDR concept | Responsibility |
|---|---|---|
| Core | `udr-core` | Stable schema and validation |
| Blocks | Document items | Content primitives |
| Plugins | Plugin packages | Parsing, enrichment, validation, new payload schemas |
| Themes | Theme packages | Styling and template selection only |
| Hooks | Processor lifecycle | Controlled extension points |
| Media Library | Asset manifest | Media references and metadata |

The theme contract is intentionally deferred until the core schema stabilizes. A theme receives a validated document and produces a rendered representation; it cannot rewrite the source document.

## Repository map

```text
src/udr_core/       Pydantic models, registry, plugin contracts
schemas/            Generated JSON Schema
examples/           Canonical example documents
docs/               Architecture, plugin contract, M0–M1 issues
tests/              Unit and contract tests
scripts/            Schema generation
```

## Versioning policy

- `schema_version` describes the UDR document schema, not the source file or parser version.
- v0.x may evolve with documented breaking changes; v1.0 will define a compatibility policy.
- New optional fields and new extension payloads should be additive where possible.
- Core item `kind` values and reference semantics are schema-level contracts.
- Plugins declare their own semantic version and the UDR plugin API version they target.

## Key decisions

1. **Single item store + references:** content is stored once; hierarchy is expressed with UUID references.
2. **Explicit furniture roots:** body and furniture cannot be conflated; custom layers can be namespaced.
3. **Optional layout:** no parser is required to fabricate bounding boxes.
4. **Typed provenance:** every provenance source reference must resolve to a declared source.
5. **Namespaced extensions:** plugin-specific data does not require changing the core discriminated union.
6. **Explicit plugin trust:** discovering an installed plugin is not the same as trusting and executing it.
7. **Themes are presentation-only:** themes may select templates and styles but must not change content or provenance.

## Development checks

```bash
ruff check .
mypy src/udr_core
pytest --cov=udr_core
python scripts/generate_schema.py
```

See [SPEC.md](SPEC.md), [Plugin Contract](docs/PLUGIN_CONTRACT.md), [Schema Guide](docs/SCHEMA.md), and [M0–M1 Issues](docs/ISSUES_M0_M1.md).
