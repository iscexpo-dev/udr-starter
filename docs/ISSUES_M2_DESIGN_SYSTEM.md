# M2 — Portable Design System Layer

**Goal:** Add a portable, AI-readable design-system contract to UDR without coupling design tokens to document content.

## Issue 1 — DESIGN.md parser and models

- [x] Add a Pydantic `DesignSystem` model.
- [x] Parse YAML front matter.
- [x] Parse interleaved YAML token blocks.
- [x] Preserve Markdown rationale and unknown headings.
- [x] Reject duplicate YAML keys and duplicate top-level groups.
- [x] Preserve custom top-level token groups.

## Issue 2 — Token resolution and inheritance

- [x] Resolve `{group.token}` references.
- [x] Detect unresolved references and cycles.
- [x] Merge parent and child design systems recursively.

## Issue 3 — Design linter

- [x] Check broken token references.
- [x] Check canonical section order and missing sections.
- [x] Check primary color and typography recommendations.
- [x] Check WCAG AA 4.5:1 for hex component text/background pairs.
- [ ] Add complete CSS Color 4 parsing and APCA reporting.
- [ ] Validate external `@path#fragment` references within theme roots.

## Issue 4 — Exporters and CLI

- [x] Export W3C Design Tokens Format-shaped JSON.
- [x] Export CSS custom properties.
- [x] Add `udr-design lint` and `udr-design export` commands.
- [ ] Add Tailwind v3/v4 exporters.
- [ ] Add Figma Variables and Style Dictionary adapters.

## Issue 5 — Theme integration

- [x] Define theme design-system references and default selection.
- [x] Demonstrate light theme binding.
- [ ] Add dark/high-contrast variants and theme inheritance resolution.
- [ ] Add renderer context injection and a no-document-mutation contract test.

## Acceptance criteria

- [x] `DESIGN.md` parses into a Pydantic model.
- [x] Unknown custom token groups survive parsing and export.
- [x] References resolve deterministically; cycles and missing tokens fail lint.
- [x] Design tokens remain outside the canonical `Document` model.
- [ ] Every renderer consumes a resolved design-system context.
- [ ] Full WCAG 2.2 AA checks for text, non-text UI, focus, and reflow are available.
