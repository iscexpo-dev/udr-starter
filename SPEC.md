# UDR Engineering Specification

- **Project:** Unified Document Representation (UDR)
- **Specification version:** 0.1.0-draft
- **Implementation baseline:** `udr-core` 0.1.0
- **Primary language:** Python 3.11+
- **Validation/model library:** Pydantic v2
- **Status:** Draft for M0–M1 implementation

## 1. Summary

UDR is a canonical, serializable representation for heterogeneous documents. It provides a shared data contract for document content, semantic hierarchy, physical layout, source provenance, and processing history. The representation is independent of any source format, parser, renderer, storage backend, or AI model.

UDR is a platform architecture, not only a schema. Its long-term ecosystem consists of:

- **Core:** stable Pydantic types, graph invariants, JSON Schema, migrations.
- **Elements:** built-in and namespaced extension content types.
- **Plugins:** parsers, exporters, processors, validators, and element schemas.
- **Themes:** presentation packages with templates and style tokens.
- **Runtime:** orchestration, registry, asset resolution, and rendering.

## 2. Design principles

1. **Format-neutral:** source-specific details belong in provenance or namespaced metadata, not in core semantics.
2. **Loss-aware:** preserve raw text/asset references and extraction evidence where available; never invent missing layout or metadata.
3. **Stable identity:** each item has a stable UUID within the document; hierarchy uses references.
4. **Semantic/physical separation:** semantic hierarchy and reading order are distinct from page geometry.
5. **Body/furniture separation:** headers, footers, margins, and page backgrounds are not ordinary body content.
6. **Optional layout:** geometry is zero-or-many per item because an element may be fragmented or have no location.
7. **Traceable transformations:** processors append provenance/activity records instead of silently replacing evidence.
8. **Presentation isolation:** themes cannot modify document semantics or provenance.
9. **Extensibility without core forks:** plugin-defined data is namespaced and independently schema-validated.
10. **Safe by default:** plugin discovery does not imply automatic plugin execution.

## 3. Scope

### M0–M1 scope

- Pydantic document, page, item, layout, asset, source, and provenance models.
- Built-in text, table, picture, section, and group items.
- Extension item envelope for plugin-defined payloads.
- Body, furniture, and unplaced roots.
- Tree and cross-reference validation.
- JSON serialization and generated JSON Schema.
- Plugin manifest and parser/exporter/processor protocols.
- Extension schema registry.
- Canonical examples and tests.

### Deferred scope

- PDF, DOCX, HTML, Markdown, EPUB, OCR, and image parsers.
- HTML/PDF renderers and output exporters.
- Theme discovery, inheritance, template resolution, and theme marketplace.
- Persistent asset stores and storage adapters.
- Plugin sandboxing, permissions broker, signature verification, and marketplace.
- Schema migration framework and long-term compatibility guarantees.
- Rich inline text runs, annotations, comments, forms, charts, equations, and accessibility trees as first-class built-ins.

## 4. Canonical document model

### 4.1 Envelope

`Document` contains:

- `schema_version`: UDR schema version.
- `id`: document UUID.
- `title`, `language`, `metadata`: document-level descriptive fields.
- `sources`: declared original sources.
- `assets`: media manifest; binary bytes remain external.
- `pages`: physical page geometry.
- `items`: the unique item store.
- `body`: ordered root item IDs for the main content.
- `furniture`: ordered root item IDs for non-body content.
- `unplaced`: items retained without a known semantic/reading-order position.
- `transformations`: append-only processing activity records.

### 4.2 Item store and hierarchy

Each item is stored exactly once in `items`. Containers reference their children by UUID. `SectionItem` models semantic sections; `GroupItem` models non-section groupings such as lists, figures, and column groups. The order of child IDs defines local reading order.

Every item must be reachable exactly once from one of `body`, `furniture`, or `unplaced`. Multiple parents, repeated roots, cycles, and dangling references are invalid in v0.1. This deliberately defines a tree rather than a general graph. If later use cases require shared semantic references, introduce a separate relation/annotation model instead of allowing ambiguous ownership.

### 4.3 Main body and furniture

- `body` roots and all descendants must use `layer="body"`.
- `furniture` roots must use a non-body layer (`header`, `footer`, `page_background`, `margin`, or `floating`). Descendants inherit the root's layer in v0.1. Namespaced custom layer values are allowed for plugin-defined furniture roles.
- `unplaced` items are exempt from layer-based placement validation; they remain available without asserting reading order.
- Repeated headers and footers may be represented as separate items with distinct page layout references, or one item with multiple layout references where the source semantics justify it.

### 4.4 Built-in item kinds

| `kind` | Model | Purpose |
|---|---|---|
| `text` | `TextItem` | Paragraph, title, heading, caption, footnote, quote, list item |
| `table` | `TableItem` | Structured rows and cells, header annotations, caption |
| `picture` | `PictureItem` | Reference to an image asset, caption, alt text |
| `section` | `SectionItem` | Hierarchical semantic section with ordered children |
| `group` | `GroupItem` | Generic/list/figure/table/column container |
| `extension` | `ExtensionItem` | Namespaced plugin-defined structured content |

The built-in item union is discriminated by `kind`. Plugins should not patch the union at runtime; they register a Pydantic schema for the `ExtensionItem.data` payload.

### 4.5 Tables

Tables are represented as rows containing cells. Cells support `is_header`, `row_span`, and `column_span`. v0.1 does not require a rectangular grid because source tables may contain merged cells or irregular rows. Later revisions may add a normalized grid view alongside source-preserving cell order.

### 4.6 Assets

Pictures and other binary media reference an `Asset` by `asset_id`. UDR documents should not embed large binary blobs. An asset may contain a URI, MIME type, checksum, filename, byte size, and image dimensions. Asset storage and access control are outside M0–M1.

## 5. Layout model

`LayoutReference` is zero-or-many per item. Each reference has a bounding box, optional page ID, coordinate space, unit, and reading-order index.

- Coordinate spaces: `page`, `document`, `normalized`.
- Units: points, pixels, inches, millimeters, centimeters, or normalized units.
- Page-coordinate geometry must reference a declared page ID. Normalized geometry must use the `normalized` unit.
- Page dimensions and rotation are stored in `Page`.
- The page origin is declared as top-left or bottom-left.
- Bounding-box width and height must be positive. x/y may be negative to preserve clipped/transformed geometry.
- No layout must be represented as an empty list, not fabricated coordinates.

Future versions may add polygons, baselines, text lines, writing direction, visual regions, and layout confidence. These must be additive or versioned.

## 6. Provenance model

A `Source` identifies an original input or upstream source. `ProvenanceRecord` associates an item with a source and optionally records source page, character span, extraction method, extractor identity/version, confidence, and transformation activity ID.

`TransformationRecord` captures plugin ID, operation, input/output item IDs, configuration digest, and timestamp. Processors should append a new record for each transformation and preserve source-level evidence. A processor must not claim that generated or inferred text was directly extracted from a source.

Provenance invariants:

- Every `source_id` referenced by an item must exist in `Document.sources`.
- Confidence, when present, must be between 0 and 1.
- A provenance span must have `end >= start`.
- A transformation's item references must resolve to document items in the same serialized revision.
- Future append-only history may need immutable event IDs and external artifact digests for large transformations.

## 7. Extension architecture

### 7.1 Extension envelope

An `ExtensionItem` contains `plugin`, `name`, `version`, and arbitrary JSON-compatible `data`, plus all common item fields (identity, layer, layout, provenance, metadata). The registry maps `(plugin, name)` to a Pydantic model. Validation is explicit through `UDRRegistry.validate_extension`.

### 7.2 Plugin manifest

Each plugin declares:

- globally qualified package/plugin name;
- plugin version;
- supported UDR plugin API version;
- capabilities (for example `parser`, `exporter`, `processor`, `element_schema`, `validator`, `renderer`);
- human-readable description.

### 7.3 Discovery and loading

Python package entry points use the group `udr.plugins`. Discovery may list entry points without importing them. Loading imports and executes third-party Python code, so it must be an explicit caller action and later be guarded by an allowlist/trust policy. The M0–M1 implementation exposes discovery and plugin protocols; it does not auto-load plugins.

### 7.4 Contracts

- **Parser:** accepts a binary source and options; returns a validated `Document`.
- **Exporter:** accepts a `Document` and binary destination; writes an output representation.
- **Processor:** accepts a `Document` and options; returns a `Document` and records its transformation.
- **Element schema provider:** registers a Pydantic payload model for an extension name.
- **Validator:** reports structured errors/warnings without silently modifying the document.

A plugin must declare its API compatibility and must not mutate shared documents unexpectedly. Prefer return-new-document semantics or documented copy-on-write behavior.

## 8. Theme architecture (design contract; later milestone)

Themes are packages that affect presentation only. A theme may define:

- `theme.json` manifest and compatibility range;
- design tokens: typography, colors, spacing, borders, and page dimensions;
- templates for document, page, section, text, table, picture, and extension elements;
- reusable template parts (header, footer, title page);
- static assets and renderer-specific settings;
- parent theme / inheritance reference.

Theme resolution order: explicit document theme selection → requested theme → child theme overrides → parent theme → built-in default theme. Missing templates fall back to the parent/default template. Theme rendering receives a read-only document view. A theme cannot change item IDs, text, hierarchy, layout, or provenance.

WordPress inspiration is conceptual: use `theme.json`-style design tokens and a clear template hierarchy, but do not copy WordPress runtime assumptions or PHP-specific hooks.

## 9. Serialization and compatibility

- Canonical interchange format: UTF-8 JSON.
- UUIDs serialize as strings.
- Optional/unknown source metadata should be preserved in declared metadata or namespaced extension data.
- Core models use strict field declarations (`extra="forbid"`) to catch misspellings and prevent accidental schema drift.
- Plugin payloads are separately validated by their own models.
- `schema_version` is required in serialized documents after v0.1; v0.1 currently supplies a default for developer ergonomics.
- A future migration package will implement explicit `old_version -> new_version` migrations. Do not silently coerce incompatible schema versions.

## 10. Security and trust

- Parsing untrusted documents is a security boundary; parsers should enforce size, recursion, decompression, and resource limits.
- Plugin code runs with the host process privileges in the initial Python design. Entry-point discovery must not execute code; loading is explicit.
- Future marketplace installs must verify package provenance, versions, hashes/signatures, and permissions.
- Themes should be declarative where possible. If templates execute code, they require a restricted rendering environment.
- Asset URIs must be treated as untrusted input; renderers must enforce scheme/path/network policies.

## 11. Testing strategy

- Unit tests for each Pydantic model and field constraints.
- Graph tests for dangling refs, duplicate roots, multiple parents, cycles, and orphan items.
- Serialization round-trip tests.
- Golden JSON examples and JSON Schema validation.
- Property-based tests for random valid trees and invalid graph mutations.
- Plugin contract tests for extension registration and payload validation.
- Parser fixture suite in later milestones, with semantic checks separate from pixel-level fidelity checks.

## 12. Acceptance criteria for v0.1.0

1. Core item types validate and serialize as discriminated JSON objects.
2. Every item is reachable exactly once from body, furniture, or unplaced.
3. Body and furniture remain distinguishable after round-trip serialization.
4. Dangling, duplicate, cyclic, and cross-layer references fail validation.
5. Layout references can be absent, singular, or multiple, and page references resolve.
6. Provenance source references resolve to declared sources.
7. Picture asset references resolve to declared assets.
8. Plugin-specific payloads validate through a registry without modifying the built-in union.
9. JSON Schema generation is deterministic for a pinned dependency environment.
10. A documented quickstart and test suite are included.

## 13. Decisions required before v1.0

- License selection and contributor policy.
- Whether shared nodes / semantic cross-links are needed beyond a strict tree.
- Stable coordinate conventions for every supported parser.
- Inline text run and annotation model.
- Table grid normalization and merged-cell semantics.
- Plugin execution isolation and trust policy.
- Theme template language and inheritance semantics.
- Schema deprecation and migration guarantees.


---

# Appendix A — Portable Design System Layer (M2)

UDR provides a separate Pydantic design-system representation inspired by the open DESIGN.md format. A design system combines machine-readable YAML tokens with human-readable Markdown guidance. It may describe colors, typography, spacing, roundedness, motion, components, responsive layout, elevation, shapes, accessibility, assets, and reusable interface patterns.

The design system is not embedded in the canonical `Document`: themes and renderers select a design system at presentation time. The same document can be rendered with multiple visual identities without rewriting content, hierarchy, layout provenance, source data, or transformations.

See [`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md), [`docs/DESIGN_MD_FORMAT.md`](docs/DESIGN_MD_FORMAT.md), and [`docs/ISSUES_M2_DESIGN_SYSTEM.md`](docs/ISSUES_M2_DESIGN_SYSTEM.md) for the parser, token contract, validation behavior, exporters, and theme binding.
