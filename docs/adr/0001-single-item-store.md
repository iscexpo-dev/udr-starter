# ADR 0001: Single item store with UUID references

- **Status:** Accepted for v0.1
- **Date:** 2026-12-17

## Context

A document may contain nested sections and groups while parsers may discover content in a different order from the final reading order. Duplicating the same item in multiple containers makes edits, provenance, and identity ambiguous.

## Decision

Store each item once in `Document.items`. Express document reading order through ordered `body`, `furniture`, and `unplaced` root IDs and ordered child IDs on `SectionItem` and `GroupItem`.

## Consequences

- IDs remain stable when an item moves within the tree.
- The core must validate references, ownership, cycles, and reachability.
- v0.1 defines a strict tree; semantic cross-links require a separate relation model.
