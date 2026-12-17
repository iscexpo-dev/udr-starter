# UDR — Unified Document Representation

Pydantic-based unified document model with an extensible, WordPress-inspired ecosystem of plugins and themes.

See `SPEC.md` and `docs/` for the engineering specification and contracts.

## Status

Starter scaffold for UDR v0.1.0. Core models, JSON Schema, tests, plugin example, theme manifest, and CI configuration are included.

## Development

```bash
uv sync --all-groups
uv run pytest
uv run python scripts/generate_schema.py
```
