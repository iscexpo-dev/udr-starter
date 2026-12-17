# UDR Theme Contract (planned API, draft 0.1)

Themes are presentation packages. They do not define document meaning, parser behavior, provenance, or storage. A theme consumes a validated document view and selects templates/style tokens for rendering.

## Suggested package layout

```text
my-theme/
├── theme.json
├── style.css
├── templates/
│   ├── document.html
│   ├── page.html
│   ├── section.html
│   ├── text.html
│   ├── table.html
│   └── picture.html
├── parts/
│   ├── header.html
│   └── footer.html
└── assets/
```

## Manifest fields

- `name`: unique theme identifier.
- `version`: theme release version.
- `theme_api_version`: compatible UDR theme API version.
- `parent`: optional parent theme name/version.
- `templates`: template path map.
- `tokens`: design tokens for typography, color, spacing, borders, and page layout.

## Resolution order

1. Document-level explicit theme selection (when introduced).
2. User/application requested theme.
3. Child theme override.
4. Parent theme template/token.
5. Built-in default theme.

Missing optional templates fall back to the next parent/default implementation. A missing required template should produce a structured rendering error, not silently omit content.

## Non-negotiable invariants

- Theme rendering must not mutate the input `Document`.
- Themes cannot rewrite text, table cells, item IDs, hierarchy, layer, layout, source data, or provenance.
- Theme-specific annotations must be stored outside the canonical document or in an explicitly namespaced presentation profile.
- Templates must escape untrusted text and must not load arbitrary remote assets by default.
- Theme inheritance must be deterministic and must detect inheritance cycles.

## WordPress-inspired choices

The design intentionally adopts a recognizable manifest (`theme.json`), reusable templates/parts, style tokens, and child-theme overrides. It does not adopt PHP theme execution or assume the WordPress block runtime. A UDR theme is an asset/template package interpreted by a UDR renderer.
