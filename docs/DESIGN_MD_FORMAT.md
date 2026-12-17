# DESIGN.md Format Support

UDR's design layer implements an interoperable subset-plus-extension of the open Google Labs DESIGN.md format. The format is in alpha and evolves independently from the UDR document schema.

## File shape

```markdown
---
name: Product Design System
version: alpha
colors:
  primary: "#2457A7"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
---

## Overview
Explain the visual identity and intent.

## Components
Describe how components should be used.
```

YAML may appear in the front matter or fenced `yaml` blocks in the Markdown body. Each top-level token group must be defined once. Duplicate mapping keys are rejected. Unknown sections and unknown top-level token groups are preserved.

## Python API

```python
from udr_core.design import (
    load_design_md,
    lint_design_document,
    resolve_token,
    export_design_system,
)

design = load_design_md("themes/default/DESIGN.md")
report = lint_design_document(design)
assert report.ok
primary = resolve_token(design.design_system, "colors.primary")
css = export_design_system(design.design_system, "css")
dtcg = export_design_system(design.design_system, "dtcg")
```

## CLI

```bash
udr-design lint themes/default/DESIGN.md
udr-design lint --format json themes/default/DESIGN.md
udr-design export --format css themes/default/DESIGN.md --output theme.tokens.css
udr-design export --format dtcg themes/default/DESIGN.md --output tokens.json
```

Exit codes: `0` means no lint errors; `1` means lint errors; `2` means file or format parsing errors.

## Compatibility notes

- Colors and CSS dimensions are preserved as authored rather than normalized.
- Token references are `{dot.separated.path}`.
- Unknown token groups and custom headings are retained.
- The Markdown prose is preserved verbatim.
- This version validates duplicate sections and duplicate YAML keys, but does not claim full conformance with every rule in the upstream CLI.
- UDR's contrast linter evaluates hex foreground/background pairs; advanced CSS color spaces require a future color-engine adapter.
