# M3 — Design System Runtime & Theme Engine

**Goal:** Turn theme packages and `DESIGN.md` design systems into a working render-time contract: theme loading, inheritance, variant selection, a safe template language, and an HTML renderer — without mutating the canonical `Document`.

Long-term objective: a WordPress-like ecosystem where developers publish entirely new visual systems (themes + design systems) without modifying UDR Core.

Scope decisions for M3:

- Template language: **UDR-native mini syntax** (`{{ expr }}`, `{% if %}`, `{% for %}`, `{% include %}`). No third-party template dependency; expressions are evaluated through a restricted Python `ast` subset.
- Renderer target: **HTML + CSS only**. PDF/print output via `LayoutReference` geometry is a later milestone.
- Theme packages are loaded from the filesystem. Remote/distribution formats remain deferred.

## Issue 1 — Theme package loader and resolver

- [x] Load `theme.json` into the existing `ThemeManifest` model.
- [x] Load every `design_systems` entry as a `DesignDocument` via `load_design_md`, resolving paths relative to the theme root with traversal protection.
- [x] Load template files declared in `templates` (and reject missing files at load time).
- [x] `ThemeResolver` resolves themes by name or path across configured search directories (directory name or manifest `name`).
- [x] Follow `parent` references into a deterministic inheritance chain; detect cycles and report the chain.
- [x] Merge child-over-parent: templates (child path wins), design-system variant map, and presentation `tokens`.

## Issue 2 — Design-system variant resolution

- [x] Select a variant by explicit key or fall back to `default_design_system` (then first declared key).
- [x] Merge the selected design system across the inheritance chain with `merge_design_systems` — two passes (per-level defaults as base, requested variant on top) so sparse variants inherit ancestor tokens and still win conflicts.
- [x] Expose a resolved `DesignSystem` plus generated CSS custom properties for renderer injection (`design_css` context value).
- [ ] Support per-variant CSS emission (for example `prefers-color-scheme` media queries) where the variant declares a `mode`.

## Issue 3 — UDR-native template engine

- [x] Tokenize `{{ expression }}` output, `{% statement %}` tags, and `{# comments #}`.
- [x] Evaluate expressions through a whitelisted `ast` subset: literals, names, attribute/subscript access, boolean/comparison/arithmetic operators, ternaries, and calls to context-provided functions only (method calls and private attributes rejected).
- [x] Autoescape all output as HTML; provide an explicit safe-HTML marker (`SafeHTML`) for renderer-produced markup.
- [x] Support `{% if %}...{% elif %}...{% else %}...{% endif %}`.
- [x] Support `{% for x in items %}...{% empty %}...{% endfor %}` with `loop.index`, `loop.index0`, `loop.first`, `loop.last`, `loop.length`, and two-target tuple unpacking.
- [x] Support `{% include "template-key" %}` with shared context and a recursion-depth guard.
- [x] Raise structured `TemplateError`s with template name and position for syntax and runtime failures.

## Issue 4 — HTML renderer

- [x] Build a render context exposing the `Document`, root item lists (`body_items`, `furniture_items`, `unplaced_items`), and helpers (`children`, `render_item`, `render_children`, `furniture_by_layer`, `asset`).
- [x] Dispatch each item to a template by `kind` (`text`, `table`, `picture`, `section`, `group`, `extension`) with documented fallbacks (`item`, then `RenderError`).
- [x] Render furniture roots into named regions so themes can place headers/footers (`furniture_by_layer`).
- [x] Inject resolved design-system CSS variables into the output (`design_css`).
- [x] Guarantee the input `Document` is never mutated (contract test comparing serialized form before/after).
- [x] Provide a `render_html(document, theme, design_system=None)` convenience entry point.

## Issue 5 — Default theme templates and dark variant

- [x] Add `templates/document.html`, `section.html`, `text.html`, `table.html`, `picture.html`, `group.html`, `extension.html`, `item.html` to `themes/default`.
- [x] Add `DESIGN.dark.md` and register it in `theme.json` with `mode: "dark"`.
- [x] Demonstrate variant switching and theme inheritance with a child-theme fixture in tests.

## Issue 6 — CLI and docs

- [x] Add a `udr-render` console script producing HTML from a document JSON and theme.
- [x] Update `THEME_CONTRACT.md` to reflect the implemented template syntax and resolution rules.
- [x] Update README repository map and development checks.

## Deferred

- `{% extends %}` / `{% block %}` template inheritance (include-based composition covers M3).
- PDF/print renderers consuming `LayoutReference` geometry.
- Remote template or asset loading; sandboxing of theme code (templates are data, not code).
- Theme/plugin distribution formats, signing, and marketplaces.
- i18n, RTL handling, and accessibility-tree rendering.
- `prefers-color-scheme` media-query emission for light/dark variant pairs.

## Acceptance criteria

- [x] `ThemeResolver` loads `themes/default` and resolves its design-system variants deterministically.
- [x] A child theme can override a single template and inherit everything else from its parent.
- [x] `render_html` produces a complete HTML document for `examples/minimal_document.json` under both light and dark variants.
- [x] Rendering never mutates the input `Document`; repeated renders are byte-identical.
- [x] Template syntax errors and missing templates produce structured errors, never silent omissions.
- [x] `pytest`, `ruff check .`, and `mypy src/udr_core` pass cleanly repo-wide (pre-existing lint/type debt cleared: E501 wraps, unused imports, `types-PyYAML` dev stub, `document.py` loop-variable shadowing fix).
