# Unified Document Representation (UDR)

**UDR** is an extensible, Pydantic-based document representation designed to normalize document content, hierarchy, layout, and provenance across formats. It also provides a portable, AI-readable design-system layer inspired by the open Google Stitch `DESIGN.md` format.

The design borrows the *separation of concerns* behind WordPress: a stable core owns the content contract; plugins add capabilities; themes control presentation. Themes must never mutate document semantics.

> Status: **v1.0.0 / MIT licensed**. The document schema remains v0.1.0; the package includes the portable design-system layer (M2), the theme runtime with an HTML renderer (M3), and document ingestion for plain text, Markdown, HTML, PDF, DOCX, EPUB, images, XLSX workbooks, PPTX presentations, and ODT documents via the parser plugin API, plus a processor pipeline (OCR via pluggable engines), asset management/provenance reporting, a golden corpus with cross-format equivalence/perf/fuzz smoke tests (M4.1–M4.9), and round-trip export to Markdown/HTML/plain text/PDF via `udr-export` (M5–M6), and opt-in subprocess sandboxing for parser/processor/exporter execution (M7), plus versioned schema migration tooling with `udr-migrate` (M8), and parser completeness: Markdown front matter, EPUB nav/NCX TOC metadata, and PDF link annotations (M9), plus PDF output link annotations and accurate table spans (M10), and XLSX workbook ingestion (M11), plus PPTX presentation and ODT document ingestion with shared OOXML/ODF package infrastructure (M12), an expanded cross-format golden corpus covering all eleven fixtures, and geometric PDF table detection on ingest (M13), plus opt-in TrueType font embedding for PDF output covering non-Latin scripts (M14).

## Goals

- Represent text, tables, pictures, structural groups/sections, and plugin-defined content.
- Preserve reading order and hierarchy using stable item IDs and references.
- Separate main-body content from page furniture such as headers, footers, margins, and backgrounds.
- Attach zero or more layout regions to any item.
- Preserve source-level provenance and processing history.
- Keep content independent from themes, parsers, and exporters.
- Describe visual identity through portable `DESIGN.md` files combining YAML tokens and Markdown rationale.
- Resolve semantic token references, lint accessibility basics, and export tokens to CSS or W3C Design Tokens Format-shaped JSON.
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

## Design-system layer

UDR supports a portable `DESIGN.md` file combining YAML design tokens and Markdown rationale. The Pydantic design-system model preserves custom token groups, resolves `{group.token}` references, supports parent/child token merging, lints broken references and basic WCAG AA contrast for hex colors, and exports CSS variables or W3C Design Tokens Format-shaped JSON.

```python
from udr_core.design import load_design_md, lint_design_document, resolve_token

design = load_design_md("themes/default/DESIGN.md")
report = lint_design_document(design)
assert report.ok
print(resolve_token(design.design_system, "colors.primary"))
```

CLI examples:

```bash
udr-design lint themes/default/DESIGN.md
udr-design export --format css themes/default/DESIGN.md
udr-design export --format dtcg themes/default/DESIGN.md --output tokens.json
```

See [Design System Architecture](docs/DESIGN_SYSTEM.md), [DESIGN.md Format Support](docs/DESIGN_MD_FORMAT.md), and [M2 Design System Issues](docs/ISSUES_M2_DESIGN_SYSTEM.md).

## WordPress-inspired separation

| WordPress concept | UDR concept | Responsibility |
|---|---|---|
| Core | `udr-core` | Stable schema and validation |
| Blocks | Document items | Content primitives |
| Plugins | Plugin packages | Parsing, enrichment, validation, new payload schemas |
| Themes | Theme packages | Styling and template selection only |
| Hooks | Processor lifecycle | Controlled extension points |
| Media Library | Asset manifest | Media references and metadata |

Themes remain presentation-only. A theme may bind one or more `DESIGN.md` files (light, dark, high-contrast, compact, or brand variants), choose a default design system, and supply templates and component patterns. Design tokens never mutate the canonical document. See [Design System Architecture](docs/DESIGN_SYSTEM.md) and [DESIGN.md Format Support](docs/DESIGN_MD_FORMAT.md).

## Repository map

```text
src/udr_core/       Pydantic document models, design-system parser/linter/exporters, registry, plugin contracts
src/udr_core/theme/ Theme loader/inheritance, template engine, HTML renderer
src/udr_core/parsers/ Parser plugin API, deterministic registry, built-in parsers
themes/             Theme packages (theme.json + DESIGN.md variants + templates)
schemas/            Generated document and design-system JSON Schemas
examples/           Canonical example documents
docs/               Architecture, plugin contract, M0–M4 issue docs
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
udr-render examples/minimal_document.json udr-default -d editorial-dark -o out.html
udr-convert document.txt -o document.udr.json
```

See [SPEC.md](SPEC.md), [Design System Architecture](docs/DESIGN_SYSTEM.md), [DESIGN.md Format Support](docs/DESIGN_MD_FORMAT.md), [Theme Contract](docs/THEME_CONTRACT.md), [Plugin Contract](docs/PLUGIN_CONTRACT.md), [Schema Guide](docs/SCHEMA.md), [M0–M1 Issues](docs/ISSUES_M0_M1.md), [M2 Design System Issues](docs/ISSUES_M2_DESIGN_SYSTEM.md), [M3 Theme Engine Issues](docs/ISSUES_M3_THEME_ENGINE.md), [M4 Document Integrations Issues](docs/ISSUES_M4_DOCUMENT_INTEGRATIONS.md), [M5 Round-Trip Issues](docs/ISSUES_M5_ROUNDTRIP.md), [M6 PDF Renderer Issues](docs/ISSUES_M6_PDF_RENDERER.md), [M7 Plugin Sandbox Issues](docs/ISSUES_M7_PLUGIN_SANDBOX.md), [M8 Migration Issues](docs/ISSUES_M8_MIGRATIONS.md), [M9 Parser Completeness Issues](docs/ISSUES_M9_PARSER_COMPLETENESS.md), [M10 Renderer Polish Issues](docs/ISSUES_M10_RENDERER_POLISH.md), [M11 XLSX Issues](docs/ISSUES_M11_XLSX.md), and [M12 Package Format Issues](docs/ISSUES_M12_PACKAGE_FORMATS.md), and [M13 Corpus & Detection Issues](docs/ISSUES_M13_CORPUS_AND_TABLES.md), and [M14 Embedded Fonts Issues](docs/ISSUES_M14_EMBEDDED_FONTS.md), and [Releasing](docs/RELEASING.md), and [M15 Release Issues](docs/ISSUES_M15_RELEASE.md), and [M16 Release Integrity Issues](docs/ISSUES_M16_RELEASE_INTEGRITY.md).
