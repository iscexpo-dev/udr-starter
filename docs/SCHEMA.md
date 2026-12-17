# UDR Schema Guide (0.1.0)

## Canonical layout

```text
Document
├── sources[]
├── assets[]
├── pages[]
├── items[]
│   ├── text
│   ├── table
│   ├── picture
│   ├── section -> children[] item IDs
│   ├── group -> children[] item IDs
│   └── extension -> namespaced plugin payload
├── body[]      -> ordered root item IDs
├── furniture[] -> ordered root item IDs
├── unplaced[]  -> retained items without an assigned root/order
└── transformations[]
```

## Why the item store uses references

Keeping items in one list and referencing them by UUID prevents duplicate item payloads when restructuring sections. It also makes validation deterministic: every item must be owned by exactly one root path, all references must resolve, and the document tree must be acyclic.

## Layout

Any item may have multiple `layout` entries. Each layout entry can point at a page and contains one bounding box. This supports fragmented text, multi-region tables, and repeated page furniture. Coordinates are not assumed to be pixels or points; `unit` and `coordinate_space` carry the meaning.

## Furniture

`body` is the principal semantic reading flow. `furniture` contains repeated or non-body material such as headers and footers. The `layer` field makes the precise furniture role explicit. This distinction is semantic, not inferred from a y-coordinate threshold.

## Provenance

An item may have several provenance records, for example when a merged table cell is reconstructed from multiple source fragments. The source ID must resolve to the document source manifest. Transformation records provide operation-level traceability.

## Schema generation

```bash
python scripts/generate_schema.py
```

The generated schema is checked in at `schemas/udr-0.1.schema.json`. Regenerate it whenever a core model changes and review the diff as an API change.

## Compatibility notes

`kind`, root lists, UUID references, layer semantics, and coordinate declarations are important interchange contracts. Changes to these fields require a schema-version decision. Plugin payloads are governed by each plugin's schema and version, not by the built-in item union.

## Versioning and migration

`Document.schema_version` is a `major[.minor[.patch]]` string; this
release emits `0.1.0` (`udr_core.models.document.SCHEMA_VERSION`,
re-exported as `CURRENT_SCHEMA_VERSION`). Upgrade steps live in
`udr_core.migrations`: a `Migration` maps a raw payload dict from one
version to the next, and `MigrationRegistry` chains them
(`migrate_payload`, `migrate_document`, `plan`). The registry stamps
`schema_version` after each step, so migrations never need to set it.
Downgrades are unsupported; missing paths raise
`MigrationError("no-migration-path")`.

CLI: `udr-migrate INPUT.udr.json [-o out.json] [--target X.Y.Z]
[--check]` — `--check` reports the required migration chain without
writing. See `docs/ISSUES_M8_MIGRATIONS.md`.
