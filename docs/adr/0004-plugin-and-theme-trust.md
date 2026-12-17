# ADR 0004: Explicit plugin loading and presentation-only themes

- **Status:** Accepted for v0.1
- **Date:** 2026-12-17

## Context

Python plugins execute code with the host process's privileges. Themes need substantial visual freedom but must not rewrite source content or provenance.

## Decision

Plugin discovery returns entry-point metadata without importing plugin code. Loading is explicit. Themes are declarative/template packages and receive a read-only document view; themes cannot mutate canonical document fields.

## Consequences

- Plugin execution remains an explicit trust decision.
- A future sandbox/permission broker is required before an open marketplace is considered safe.
- Theme rendering and document transformation remain separate pipelines.
