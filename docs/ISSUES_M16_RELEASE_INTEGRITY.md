# M16 — Release integrity & security hardening (v1.0.1 prep)

Phase A of the post-1.0 roadmap: make the release pipeline trustworthy
and close the URL-policy gap identified in review. No new features;
all changes are governance, CI, and defensive hardening.

## A1 — Release metadata consistency

- `docs/RELEASING.md` updated from `1.0.0rc1`/656 tests to `v1.0.0`/665+.
- `docs/ISSUES_M15_RELEASE.md` annotated: it records the RC state;
  v1.0.0 final shipped from it.
- Tag convention documented: canonical `vX.Y.Z`, bare `X.Y.Z` also
  accepted (the published `1.0.0` release used the bare form).

## A2 — Release workflow fixes

`.github/workflows/release.yml`:

- Tag trigger widened to `v*` **and** `*.*.*` so both conventions work.
- New **version-match guard**: the tag version (minus leading `v`) must
  equal `pyproject.toml`'s version or the build fails before anything
  is published. This prevents a repeat of the `v1.0.0`-tag-on-rc1-tree
  incident that produced the duplicate-upload failure.
- `twine upload --skip-existing` (already in place) keeps re-runs
  idempotent.
- GitHub Release already attaches `dist/*` (wheel + sdist); the earlier
  release lacked assets only because the publish job failed first.

## A3 — CI enforcement

`.github/workflows/ci.yml`:

- `mypy src/udr_core` (strict, pydantic plugin) added as a gate — it was
  previously local-only via `scripts/lint.sh --mypy`.
- Python matrix extended `3.11–3.13` → `3.11–3.14`, matching the
  classifiers and `requires-python >=3.11`.

## A4 — Branch protection

Cannot be expressed in repo files; documented as a required manual
step in `docs/RELEASING.md` (Settings → Branches: require the CI `test`
job, restrict direct pushes to `main`).

## A5 — Dependency/license audit

Audit procedure documented in `docs/RELEASING.md` (`pip-audit` against
the built environment). The M15 dependency/license audit stands; all
runtime deps are permissive-licensed.

## A6 — Artifact verification

The release workflow now smoke-installs the built wheel into a clean
venv and exercises `udr-convert` + `udr-export` end-to-end **before**
publishing — catching broken wheels that `twine check` alone misses.

## A7 — Centralized URL safety policy

New module `src/udr_core/urls.py` — the single place that decides
which link/image targets may become markup:

- `ALLOWED_URL_SCHEMES`: `http`, `https`, `mailto`, `tel`, `ftp`
  (plus relative/fragment/query/protocol-relative URLs).
- `is_safe_link` / `safe_link` for link targets.
- `is_safe_image_src` / `safe_image_src` additionally permits raster
  `data:` URIs (`png|jpeg|gif|webp|bmp`); SVG and other active `data:`
  types rejected.
- Scheme detection strips ASCII whitespace/control characters, so
  `java\tscript:`-style obfuscation is caught; single-letter "schemes"
  are treated as Windows drive prefixes, not schemes.

Enforced at every emission point:

- `theme/render.py::_render_runs` — `<a href>` and `<img src>`
- `exporters/html.py` — run links/images and `PictureItem` figures
- `exporters/markdown.py` — run links/images and picture items
- `renderers/pdf/writer.py::PdfPage.link` — PDF `/URI` annotations
- `parsers/html/inline.py` — ingest-side `<a href>` (refactored onto
  the shared policy, now an allowlist rather than a blocklist) and
  `<img src>` (previously unchecked)

Unsafe targets are dropped while text content is preserved. The
Markdown parser already rejected `javascript:` links via micromark;
DOCX/ODT/PPTX/PDF-derived links are sanitized at emission.

## A8 — Sandbox security clarity

`docs/PLUGIN_CONTRACT.md` and `src/udr_core/sandbox.py` now state
explicitly: the subprocess sandbox is *resource isolation*, not a
security boundary — the child shares filesystem/network/credentials,
and `max_memory_mb` is best-effort (`RLIMIT_AS`, skipped where
unsupported). Genuinely untrusted plugins require OS-level isolation
(container/VM/seccomp); `--sandbox` is defense-in-depth only.

## Verification

- **704 tests pass** (+39: `tests/test_urls.py` — scheme detection,
  obfuscation, data-URI policy, and emitter enforcement for HTML/MD
  exporters)
- `ruff check .` clean; `mypy src/udr_core` clean (**112 files**)
- Release workflow version-guard logic verified locally
- Both workflow files parse as valid YAML

## Remaining manual steps (repo admin)

- Enable branch protection on `main` (A4).
- Optionally configure PyPI trusted publishing (OIDC) to retire the
  `PYPI_API_TOKEN` secret.
