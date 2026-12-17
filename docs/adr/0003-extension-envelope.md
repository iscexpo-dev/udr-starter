# ADR 0003: Namespaced extension envelope

- **Status:** Accepted for v0.1
- **Date:** 2026-12-17

## Context

A runtime-mutated global discriminated union would couple independently installed plugins to core model registration and make serialized documents harder to validate without loading plugins.

## Decision

Use a built-in `ExtensionItem` carrying `plugin`, `name`, `version`, and JSON-compatible `data`. Plugins register Pydantic payload models in `UDRRegistry` and validation is explicit.

## Consequences

- The core union remains stable as new plugin-defined content types appear.
- Consumers without a plugin can still preserve the extension envelope.
- Plugin payload semantics require that plugin's schema to validate fully.
