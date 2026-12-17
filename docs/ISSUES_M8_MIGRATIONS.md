# M8 — Migration Tooling

Status: **implemented** (versioned payload migrations, registry with
chain planning, `udr-migrate` CLI).

## Scope

Upgrade path for UDR document JSON across `schema_version` values.
Migrations operate on **raw payload dicts** (pre-validation), so they
can repair shapes the current `Document` model would reject — e.g.
renamed fields, moved keys — before `Document.model_validate` runs.

## API

`udr_core.migrations`:

- `SCHEMA_VERSION` / `CURRENT_SCHEMA_VERSION` — `"0.1.0"`, single
  source of truth now in `models/document.py` (the `Document` field
  default references it).
- `Migration(name, from_version, to_version, migrate)` — frozen
  dataclass; `migrate` maps `dict → dict`. Validated eagerly:
  versions must parse and strictly advance.
- `MigrationRegistry(migrations)`:
  - `register` / `migrations` / `versions`
  - `plan(from, to)` → ordered `Migration` chain; raises
    `MigrationError("no-migration-path")` for missing paths and
    `downgrades` (targets older than source are rejected).
  - `migrate_payload(payload, *, target=None)` → new dict; input not
    mutated; stamps `schema_version` after every step.
  - `migrate_document(document_or_mapping, *, target=None)` →
    validated `Document`; post-migration validation failures raise
    `MigrationError("invalid-payload")`.
  - `builtin()` — currently empty; the schema is at its first
    version.
- `MigrationError` codes: `invalid-version`, `invalid-payload`,
  `no-migration-path`, `migration-failed` (with `step` name).
- `parse_version` / `format_version` — `major[.minor[.patch]]` tuples.

## CLI

`udr-migrate INPUT.udr.json [-o out.json] [--target X.Y.Z] [--check]`

- Default target is `CURRENT_SCHEMA_VERSION`; already-current input
  passes through unchanged (still re-validated).
- `--check` prints `{schema_version, target, migrations, up_to_date}`
  without writing — suitable for CI gating.
- Errors are JSON payloads on stderr; exit codes 0/2/3/1
  (ok/usage/migration/internal).

## Design decisions

- **Dict-level, not model-level**: a model-level migration could not
  fix payloads that fail current validation. Dicts also keep plugins'
  `extension` payloads untouched — plugins own their sub-schemas.
- **Registry-stamped versions**: each step's `to_version` is written
  by the registry, so a buggy migration can't mislabel its output.
- **No downgrade support**: reverse migrations are almost never
  correct; explicit error beats silent data loss.
- **Chain resolution is deterministic**: lowest-version successor
  wins when multiple migrations leave a version; cycles are
  impossible by construction (versions strictly increase) but still
  guarded.

## Verification

- 24 tests in `tests/test_migrations.py`: version parsing, registry
  ordering/dedup, plan chains/no-path/downgrade, multi-step payload
  migration with input immutability, partial chains, step-failure
  wrapping, non-dict results, `migrate_document` validation, CLI
  (noop, `--check`, bad input, output file, stdin).
- Suite: **522 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (98 files).
- CLI verified: `udr-migrate sample.udr.json --check` →
  `up_to_date: true`.
