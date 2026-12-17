# Themes

A theme is a presentation package. It may define one or more DESIGN.md files, templates, reusable components, and assets. `theme.json` declares the default design system and all named variants.

Themes must never change canonical document content, hierarchy, layout provenance, source metadata, or transformation history. Different themes and design systems should be able to render the same `Document` without mutating it.

The default theme demonstrates a portable light design system in `default/DESIGN.md` plus a dark variant in `default/DESIGN.dark.md`, and HTML templates in `default/templates/`. Render a document with:

```bash
udr-render examples/minimal_document.json udr-default -d editorial-dark -o out.html
```
