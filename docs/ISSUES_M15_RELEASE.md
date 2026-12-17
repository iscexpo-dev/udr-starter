# M15 — Production release engineering (v1.0.0rc1)

> **Update:** v1.0.0 final shipped from this milestone — package version
> bumped to `1.0.0`, tagged, and published to PyPI via
> `.github/workflows/release.yml`. This document records the RC state.

Release-hardening pass across packaging, security, licensing, and
documentation. Feature development is frozen; this milestone proves
the platform is installable, auditable, and reproducible.

## M15.7 — Font embedding license enforcement

`EmbeddedFontData.from_bytes` now parses `OS/2.fsType` (offset 8) and
enforces the font's declared embedding permission before the program
is embedded:

- `fsType & 0x0002` (Restricted License) -> `TtfError`
- `fsType & 0x0200` (Bitmap Embedding Only) -> `TtfError`
- Installable (0), editable, preview-and-print, and no-subsetting
  licenses are allowed — UDR embeds the *whole* font unsubsetted,
  which is the least restrictive use those licenses permit.
- Missing/truncated `OS/2` -> `fs_type = 0` (permissive default,
  documented).

`fs_type` is stored on `EmbeddedFontData` for auditability. Tests
patch the field in a real TTF to cover every permission class.

## M15.1 — Clean-environment installation

`python -m build` produces `udr_core-1.0.0rc1-py3-none-any.whl`
(~222 KB) + sdist (~341 KB). A fresh venv installs the wheel (not
`-e`) and all six console scripts work end-to-end:
`udr-convert` (md + docx -> JSON), `udr-export` (-> PDF),
`udr-migrate --check`. `import udr_core` reports `1.0.0rc1`.

## M15.2 — Dependency & license audit

Runtime deps (all permissive OSS): pydantic (MIT), pypdf (BSD-3),
python-docx (MIT), PyYAML (MIT), markdown-it-py (MIT),
linkify-it-py (MIT), mdit-py-plugins (MIT). No vendored code.
`pytesseract`/Pillow remain optional and are never imported unless
the tesseract engine is selected. **LICENSE added: MIT**
("KhulnaSoft, Ltd."); wheel metadata reports
`License-Expression: MIT` and bundles the file under
`dist-info/licenses/`.

## M15.3 — Security & archive-bomb audit

Verified every untrusted-input surface:

- All ZIP containers (DOCX, XLSX, EPUB, PPTX, ODT) enforce
  compression-ratio (>100 on >32 MiB members), total-uncompressed
  (512 MiB), and per-member byte caps before parsing; OLE containers
  -> `encrypted`.
- `ParserContext.max_source_bytes` (256 MiB default) bounds every
  source before sniffing.
- All XML parsing is `xml.etree.ElementTree` — no external entity
  resolution, no DTD fetching.
- The image parser sniffs headers only; it never decodes pixels
  (decompression-bomb surface is zero).
- `udr_core.sandbox` (M7) provides opt-in CPU/memory/wall-clock
  isolation for untrusted parser/processor/exporter plugins.
- pypdf is the only third-party binary-format parser; its own
  object-graph limits apply.

## M15.9 — Packaging & reproducibility

Fixed a real defect: `python -m build` previously produced a 41 MB
sdist containing `.venv-new` (3549 files) because neither
`.gitignore` nor hatch config excluded it. Added
`[tool.hatch.build] exclude` (git, venvs, caches, dist, egg-info)
and `.venv-*/` to `.gitignore`. Sdist is now ~341 KB.
`docs/RELEASING.md` documents the full gate/build/verify/tag flow.

## M15.4–M15.6, M15.8 — Conformance, round-trip, perf, docs

- Golden corpus: 11 deterministic fixtures across all formats feed
  equivalence, fuzz, and per-format structure tests (58 tests).
- Round-trip: M5 export tests + `udr-report` provenance reporting.
- Perf: golden-suite perf smoke budgets parse+render of the large
  fixture; all suites run in seconds.
- Docs: `PLUGIN_CONTRACT.md` (parser/renderer/exporter/sandbox/
  migration contracts), `SCHEMA.md`, `THEME_CONTRACT.md`,
  `DESIGN_SYSTEM.md`, 14 milestone issue docs, 4 ADRs,
  `examples/plugins/` + `examples/design-systems/`, and now
  `RELEASING.md`.

## Release identity

- Package: `udr-core 1.0.0rc1`, MIT, `requires-python >=3.11`.
- Document schema: `0.1.0` (unchanged — no migration needed).
- `__version__` bumped in `pyproject.toml` + `__init__.py`;
  classifiers updated (Beta, MIT, Py3.14).

## Verification

- **665 tests pass** (+9 fsType license tests)
- `ruff check .` clean; `mypy src/udr_core` strict clean (111 files)
- Clean-venv wheel install + CLI smoke verified
- `python -m build` reproducible; LICENSE metadata confirmed
