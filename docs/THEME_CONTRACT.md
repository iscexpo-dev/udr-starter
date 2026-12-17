# UDR Theme Contract (implemented in M3, draft 0.2)

Themes are presentation packages. They do not define document meaning, parser behavior, provenance, or storage. A theme consumes a validated document view and selects templates/style tokens for rendering.

## Package layout

```text
my-theme/
├── theme.json
├── DESIGN.md              # and DESIGN.<variant>.md files
├── templates/
│   ├── document.html
│   ├── section.html
│   ├── text.html
│   ├── table.html
│   ├── picture.html
│   ├── group.html
│   ├── extension.html
│   └── item.html          # optional generic fallback
└── assets/
```

`theme.json` is validated by `udr_core.design.models.ThemeManifest`. A `$schema` key is permitted and ignored. All paths in the manifest are resolved relative to the theme root; paths escaping the root are rejected.

## Loading and resolution

`ThemeResolver(search_paths)` locates themes by directory name or by manifest `name` beneath each search path, or by direct directory path. `resolver.resolve(theme)` returns a `ResolvedTheme`: the manifest merged child-over-parent, template paths contributed by the deepest declaring theme, and the inheritance `chain` (child first).

Inheritance follows `parent` references recursively. Cycles raise `ThemeInheritanceError`. Merging is deep for `templates`, `design_systems`, and `tokens`; scalar fields (name, version, `default_design_system`) come from the child unless unset.

## Design-system variants

Each `design_systems` entry points at a `DESIGN.md`-format file and may declare a `mode` (`light`, `dark`, etc.). `ResolvedTheme.design_system(variant)` selects a variant — explicit key, else `default_design_system`, else the first declared key — and resolves it in two passes, root ancestor to leaf: first every level contributes its own default variant as a base layer, then every level that defines the requested key contributes that variant on top (merged with `merge_design_systems`). A sparse variant therefore inherits all ancestor tokens while still winning conflicts.

## Template syntax

Templates are data files interpreted by `udr_core.theme.template.TemplateEngine` — no code execution, no third-party engine.

```text
{{ expression }}                    escaped output
{{{ ... }}}                         not supported; use SafeHTML producers only
{% if expr %}...{% elif expr %}...{% else %}...{% endif %}
{% for x in items %}...{% empty %}...{% endfor %}
{% for k, v in pairs %}...{% endfor %}   # pairs must already be pairs (no .items() calls)
{% include "template-key" %}        shares the current context
{# comment #}
```

Expressions are a whitelisted Python `ast` subset: literals, dotted attribute and subscript access, `and`/`or`/`not`, comparisons (including `in`, `is`), arithmetic, ternary `a if cond else b`, and calls to callables supplied by the render context. Method calls (including `.items()`, `.keys()`, `.split()`), private (`_`-prefixed) attributes, and arbitrary expressions are rejected with `TemplateError`. Iterating a mapping yields its keys; use `mapping[key]` for values. Missing names evaluate to an undefined value that renders as empty and is falsy.

`{% for %}` exposes `loop.index` (1-based), `loop.index0`, `loop.first`, `loop.last`, and `loop.length`.

## Render context

`HTMLRenderer.render(document, design_system=None)` exposes:

- `document`, `title`, `language`
- `body_items`, `furniture_items`, `unplaced_items` — resolved item objects in root order
- `children(item)`, `render_item(item)`, `render_children(item)` — recursive dispatch helpers returning safe HTML
- `furniture_by_layer(layer)` — furniture roots filtered by layer (`header`, `footer`, ...)
- `asset(asset_id)` — the declared `Asset` or undefined
- `render_runs(runs, text)` — renders optional `TextRun` inline formatting (bold/italic/code/strike/links/footnotes/inline images) to escaped safe HTML; pass `item.runs`/`item.text`, `item.title_runs`/`item.title`, or `cell.runs`/`cell.text`. Falls back to escaped plain `text` when `runs` is empty.
- `design_css` — resolved design-system CSS custom properties (safe HTML)
- `design_system_name`, `design_system_variant`, `theme_name`, `theme_version`, `theme_tokens`

Item dispatch maps `kind` to a same-named template (`text`, `table`, `picture`, `section`, `group`, `extension`), falling back to `item`, then raising `RenderError`. A missing `document` template is a `RenderError`. Themes without design systems render with empty `design_css`.

## CLI

```bash
udr-render examples/minimal_document.json udr-default -d editorial-dark -o out.html
udr-render doc.json /path/to/theme --theme-dir /more/themes
```

## Non-negotiable invariants

- Theme rendering must not mutate the input `Document` (enforced by contract test).
- Themes cannot rewrite text, table cells, item IDs, hierarchy, layer, layout, source data, or provenance.
- Theme-specific annotations must be stored outside the canonical document or in an explicitly namespaced presentation profile.
- Templates autoescape untrusted text; only renderer-produced `SafeHTML` bypasses escaping.
- Template paths and design-system paths cannot escape the theme root.
- Theme inheritance must be deterministic and must detect inheritance cycles.

## WordPress-inspired choices

The design intentionally adopts a recognizable manifest (`theme.json`), reusable templates/parts, style tokens, child-theme overrides, and named design-system variants. It does not adopt PHP theme execution or assume the WordPress block runtime. A UDR theme is an asset/template package interpreted by a UDR renderer.
