# GitHub Milestones and Issues: M0–M1

Create two GitHub milestones:

- **M0 — Specification & Architecture Contracts**
- **M1 — Core Schema v0.1.0**

Suggested labels: `area:architecture`, `area:core`, `area:schema`, `area:plugins`, `area:tests`, `type:task`, `type:decision`, `priority:P0`, `priority:P1`.

---

## M0 — Specification & Architecture Contracts

### M0-01: Approve UDR architecture and terminology

**Labels:** `area:architecture`, `type:decision`, `priority:P0`

**Goal:** Establish the vocabulary and responsibility boundaries for UDR.

**Tasks**
- [ ] Define Document, Page, Item, Section, Group, Body, Furniture, Asset, Source, Provenance, Transformation, Plugin, and Theme.
- [ ] Confirm WordPress-inspired separation: core owns data, plugins add behavior, themes own presentation.
- [ ] Confirm the core schema is independent of parser and renderer implementations.
- [ ] Record architecture decisions in ADRs.

**Acceptance criteria**
- [ ] `SPEC.md` is reviewed and approved.
- [ ] Core/plugin/theme responsibility boundaries are explicit.
- [ ] Open questions for v1.0 are recorded rather than silently decided.

### M0-02: Approve item identity and hierarchy semantics

**Labels:** `area:architecture`, `area:schema`, `type:decision`, `priority:P0`

**Goal:** Define how items are stored and ordered.

**Tasks**
- [ ] Decide single item store with UUID references.
- [ ] Define strict tree ownership and cycle rules.
- [ ] Define `body`, `furniture`, and `unplaced` root semantics.
- [ ] Define section versus generic group responsibilities.

**Acceptance criteria**
- [ ] Every item has one owner/root path.
- [ ] Multiple-parent and cycle behavior is documented.
- [ ] Reading order is defined by ordered root/child references.

### M0-03: Approve layout and coordinate contract

**Labels:** `area:schema`, `type:decision`, `priority:P1`

**Goal:** Make layout optional and unambiguous.

**Tasks**
- [ ] Define supported coordinate spaces and units.
- [ ] Define page origin and rotation metadata.
- [ ] Define multi-region item geometry.
- [ ] Record future polygon/baseline extension points.

**Acceptance criteria**
- [ ] Missing layout is represented without placeholder geometry.
- [ ] Every geometry declares enough information to interpret coordinates.

### M0-04: Approve provenance and transformation contract

**Labels:** `area:schema`, `area:architecture`, `type:decision`, `priority:P1`

**Goal:** Ensure extracted and transformed content can be audited.

**Tasks**
- [ ] Define source identity and source manifest.
- [ ] Define page and character-span provenance.
- [ ] Define extraction method, extractor version, and confidence.
- [ ] Define append-only transformation event semantics.

**Acceptance criteria**
- [ ] Provenance source IDs are resolvable.
- [ ] Extracted versus inferred/generated content can be distinguished.
- [ ] Transformation input/output references are specified.

### M0-05: Define plugin and theme boundaries

**Labels:** `area:plugins`, `area:architecture`, `type:decision`, `priority:P1`

**Goal:** Prevent plugin and theme APIs from leaking into the data model.

**Tasks**
- [ ] Define plugin manifest and API version.
- [ ] Define entry-point group and explicit loading policy.
- [ ] Define extension item envelope and schema registry.
- [ ] Define presentation-only theme contract and future `theme.json` manifest.

**Acceptance criteria**
- [ ] Plugin payloads can be validated without changing the core union.
- [ ] Plugin discovery does not imply code execution.
- [ ] Themes cannot mutate document semantics.

---

## M1 — Core Schema v0.1.0

### M1-01: Create Python package and quality toolchain

**Labels:** `area:core`, `type:task`, `priority:P0`

**Goal:** Establish a reproducible package baseline.

**Tasks**
- [ ] Add `pyproject.toml` and `src/` package layout.
- [ ] Configure Ruff, mypy, pytest, and coverage.
- [ ] Add CI for supported Python versions.
- [ ] Add README quickstart and contribution instructions.

**Acceptance criteria**
- [ ] Editable installation succeeds.
- [ ] Importing `udr_core` succeeds on Python 3.11+.
- [ ] Lint, type checks, and tests run in CI.

### M1-02: Implement common models, pages, and layout

**Labels:** `area:core`, `area:schema`, `type:task`, `priority:P0`

**Goal:** Implement shared identity, geometry, and page definitions.

**Tasks**
- [ ] Implement strict Pydantic base model.
- [ ] Implement `Page`, `BoundingBox`, and `LayoutReference`.
- [ ] Support optional and multiple layout references.
- [ ] Add unit and validation tests.

**Acceptance criteria**
- [ ] Invalid dimensions and unsupported coordinate declarations fail validation.
- [ ] Items without layout remain valid.
- [ ] Layout page references are validated at document level.

### M1-03: Implement content and structural item types

**Labels:** `area:core`, `area:schema`, `type:task`, `priority:P0`

**Goal:** Implement the discriminated item union.

**Tasks**
- [ ] Implement TextItem, TableItem/TableRow/TableCell, PictureItem.
- [ ] Implement SectionItem and GroupItem.
- [ ] Implement ExtensionItem envelope.
- [ ] Add common identity, layer, metadata, layout, and provenance fields.

**Acceptance criteria**
- [ ] JSON `kind` correctly selects the Pydantic model.
- [ ] Table cell spans and header flags serialize.
- [ ] Picture references are validated against the asset manifest.

### M1-04: Implement document envelope and graph validation

**Labels:** `area:core`, `area:schema`, `type:task`, `priority:P0`

**Goal:** Validate document-wide invariants.

**Tasks**
- [ ] Implement Document, Source, Asset, and TransformationRecord.
- [ ] Implement body/furniture/unplaced root lists.
- [ ] Validate item/page/source/asset identity uniqueness.
- [ ] Validate dangling refs, duplicate ownership, cycles, and layer boundaries.
- [ ] Validate all items are reachable or explicitly unplaced.

**Acceptance criteria**
- [ ] Valid document fixture passes.
- [ ] Dangling references, duplicate ownership, cycles, and body/furniture mixing fail.
- [ ] Header/footer items survive JSON round-trip as furniture.

### M1-05: Implement plugin payload registry and contracts

**Labels:** `area:plugins`, `area:core`, `type:task`, `priority:P1`

**Goal:** Make the core safely extensible without a mutable built-in union.

**Tasks**
- [ ] Add PluginManifest and UDRPlugin/ParserPlugin/ExporterPlugin/ProcessorPlugin protocols.
- [ ] Add extension model registration and payload validation.
- [ ] Add non-executing entry-point discovery.
- [ ] Document trust and compatibility rules.

**Acceptance criteria**
- [ ] Third-party payload model validates through UDRRegistry.
- [ ] Duplicate schema registration is rejected by default.
- [ ] Discovery returns metadata without loading plugin code.

### M1-06: Generate JSON Schema and canonical fixtures

**Labels:** `area:schema`, `area:tests`, `type:task`, `priority:P1`

**Goal:** Publish an inspectable interchange contract.

**Tasks**
- [ ] Add schema generation script.
- [ ] Commit generated JSON Schema.
- [ ] Add minimal document fixture.
- [ ] Add round-trip and schema regression tests.

**Acceptance criteria**
- [ ] Schema generation is deterministic under pinned dependency versions.
- [ ] Example JSON validates as a Document.
- [ ] Schema diff is reviewed for each model change.

### M1-07: Add graph and serialization regression suite

**Labels:** `area:tests`, `area:core`, `type:task`, `priority:P1`

**Goal:** Protect the most important interoperability guarantees.

**Tasks**
- [ ] Test duplicate IDs and page numbers.
- [ ] Test multiple-parent and duplicate-root cases.
- [ ] Test cycles and dangling references.
- [ ] Test furniture/body separation.
- [ ] Test layout and provenance reference resolution.
- [ ] Add property-based tree generation in a follow-up if needed.

**Acceptance criteria**
- [ ] All graph invariants have focused regression tests.
- [ ] JSON serialization round-trip preserves identity, order, layout, and provenance.
- [ ] Coverage report is available in CI.
