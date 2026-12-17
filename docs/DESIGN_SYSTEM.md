# UDR Design System Architecture

## Purpose

UDR treats design systems as portable, versioned presentation contracts. A design system describes visual identity, exact token values, component states, layout behavior, accessibility rules, and human-readable rationale. It is consumed by themes and renderers; it is not document content and must not be stored inside `Document`.

## Interchange format

UDR supports the Google Labs `DESIGN.md` pattern: optional YAML front matter plus Markdown guidance, with additional YAML token blocks allowed under headings. The parser preserves the full Markdown body and validates the merged token tree. This enables humans and design/code agents to share one portable source of truth.

UDR's parser accepts the current token vocabulary (`name`, `version`, `description`, `omitted`, `colors`, `typography`, `rounded`, `spacing`, `motion`, and `components`) and adds open token groups for `layout`, `breakpoints`, `elevation`, `shapes`, `accessibility`, `assets`, and `patterns`. Unknown top-level groups are retained as extension tokens.

## Two-layer design contract

1. **Tokens:** machine-readable values are normative. Components refer to these values through `{group.token}` references.
2. **Guidance:** Markdown describes intent, when to use a token, component behavior, brand voice, responsive decisions, and do/don't rules.

The prose explains why; tokens provide exact values. If they conflict, consumers use tokens for numeric/style values and prose for selection and usage intent.

## Canonical sections

The parser recognizes the following section names and aliases while preserving unknown sections:

1. Overview (Brand & Style)
2. Colors
3. Typography
4. Layout (Layout & Spacing)
5. Elevation & Depth (Elevation)
6. Shapes
7. Motion & Micro-interaction (Motion)
8. Voice & Content Strategy
9. Components
10. Do's and Don'ts

Sections are optional. Authors can document intentional omissions with the `omitted` token list. Duplicate canonical sections are invalid; unknown headings are retained.

## Token vocabulary

| Group | Intended use |
|---|---|
| `colors` | Brand, surface, text, border, and semantic colors |
| `typography` | Font family, size, weight, line height, tracking |
| `spacing` | Named spacing scale |
| `rounded` | Corner-radius scale |
| `motion` | Duration, delay, easing, reduced-motion intent |
| `components` | Component properties and state variants |
| `layout` | Content widths, page gutters, grids, reading measure |
| `breakpoints` | Responsive breakpoints |
| `elevation` | Shadows and depth levels |
| `shapes` | Stroke widths, geometry, decorative shape rules |
| `accessibility` | Contrast targets, focus visibility, target sizes, motion policy |
| `assets` | Logo, icon, illustration, and texture references |
| `patterns` | Reusable compositions such as document header or data table |

Token groups accept nested maps. References use `{path.to.token}`. UDR resolves references recursively and reports unresolved references and cycles. Component tokens may reference composite typography values as well as primitive tokens.

## Components and variants

Component token keys are free-form names, typically `button-primary`, `button-primary-hover`, `button-primary-disabled`, `input-error`, or `card-outlined`. The value is a map of style properties. Known properties include `backgroundColor`, `textColor`, `typography`, `rounded`, `padding`, `size`, `height`, and `width`; unknown component properties are preserved for domain-specific extensions.

A component's Markdown guidance should describe structure, purpose, visual anatomy, interactive states, keyboard behavior, responsive behavior, and examples of appropriate and inappropriate use. Component source/template references may be recorded in `assets` or prose as external `@path#fragment` references; UDR preserves them and a future resolver may validate them against a package root.

## Themes and multiple design systems

A theme manifest may register multiple design systems (for example light, dark, high-contrast, compact, or brand variants) and choose one default. A theme may inherit from a parent theme. Design-system inheritance merges token maps recursively; child values override parent values. Themes may select and transform presentation, but may not mutate document text, hierarchy, layout provenance, or source metadata.

Suggested theme package layout:

```text
themes/my-theme/
  theme.json
  DESIGN.md
  DESIGN.dark.md
  DESIGN.high-contrast.md
  templates/
  components/
  assets/
```

## Accessibility and validation

`udr-design lint DESIGN.md` checks format structure, duplicate sections/keys, missing references, token reference cycles, recommended sections, presence of primary color and typography, and WCAG AA contrast for resolvable hexadecimal component foreground/background pairs. Contrast lint currently targets normal text at 4.5:1; non-hex CSS colors are preserved but not evaluated by this lightweight Python checker. Use a full CSS color parser for complete color-space support in a future release.

Design authors should also provide visible focus states, keyboard behavior, non-color status cues, minimum touch target sizing, semantic markup requirements, and reduced-motion behavior. A `reducedMotion` token is intent metadata; renderers still need to honor the host platform's preference.

## Interoperability

UDR can export the token tree to:

- W3C Design Tokens Format-shaped JSON (`udr-design export --format dtcg`)
- CSS custom properties (`udr-design export --format css`)

The parser deliberately preserves custom token groups so other design systems and tools can exchange domain-specific values without changing UDR core models.

## Separation from document representation

`Document` remains a content-and-source representation. Design systems are selected by the rendering environment or theme manifest. A document can be rendered with different design systems without changing its canonical representation.
