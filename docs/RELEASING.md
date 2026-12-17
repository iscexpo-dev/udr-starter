# Releasing UDR

How the `udr-core` package is built, verified, and released.
Current identity: **v1.0.0**, MIT license, schema version 0.1.0
(document schema versions are independent of package versions — see
`docs/SCHEMA.md` and `udr_core.migrations`).

## Quality gates (all must pass before tagging)

```bash
python -m pytest tests/            # full suite (665+ tests)
ruff check .
mypy src/udr_core                  # strict mode
python scripts/generate_schema.py && git diff --exit-code -- schemas
udr-design lint themes/default/DESIGN.md
```

CI (`.github/workflows/ci.yml`) runs the same gates — including strict
`mypy` — on Python 3.11–3.14 for every push/PR.

## Build

```bash
python -m build          # produces dist/*.whl + dist/*.tar.gz
```

Hatchling excludes VCS dirs, virtualenvs, caches, and `dist/` via
`[tool.hatch.build] exclude` in `pyproject.toml` — keep that list
current when adding top-level directories. The wheel contains only
`src/udr_core`; the sdist carries sources, tests, docs, schemas,
themes, and examples.

## Clean-environment verification

```bash
python -m venv /tmp/udr-clean
/tmp/udr-clean/bin/pip install dist/udr_core-*.whl   # wheel, not -e
/tmp/udr-clean/bin/udr-convert tests/golden/sample.md -o /tmp/out.json
/tmp/udr-clean/bin/udr-export /tmp/out.json -o /tmp/out.pdf
```

All six console scripts must work from the installed wheel:
`udr-design`, `udr-render`, `udr-convert`, `udr-report`, `udr-export`,
`udr-migrate`.

## Release checklist

1. Bump `version` in `pyproject.toml` and `__version__` in
   `src/udr_core/__init__.py` together.
2. Update the README status line.
3. Run all quality gates.
4. `python -m build`; verify wheel + sdist sizes are sane (no venvs
   or caches leaked — the sdist should be ~300 KB).
5. Clean-venv install smoke test (above).
6. Tag: `git tag v<version>` (canonical; bare `<version>` tags also
   trigger the workflow). The release workflow verifies the tag version
   matches `pyproject.toml` before building, then publishes to PyPI and
   attaches the wheel + sdist to the GitHub Release
   (`.github/workflows/release.yml`). Manual fallback:
   `python -m build` + `twine upload dist/*`.
7. If the document schema changed, ship a `Migration` in
   `udr_core.migrations` **before** the release that bumps
   `SCHEMA_VERSION` — migrations must exist in the version users are
   upgrading *from*.

## Repository governance

- `main` should be a protected branch: require the CI `test` job
  (tests, ruff, mypy, design lint, schema drift) on pull requests and
  restrict direct pushes. This is a GitHub repository setting, not a
  file in the repo — configure it under Settings → Branches.
- Dependency and license auditing: `pip install pip-audit &&
  pip-audit` against the built environment; all runtime dependencies
  are permissive-licensed (see `docs/ISSUES_M15_RELEASE.md`).
- Reproducibility: the release workflow rebuilds from the tagged commit
  and smoke-installs the wheel in a clean venv before publishing; treat
  any local `dist/` artifacts as unverified until CI confirms them.

## Versioning policy

- **Package version** (`pyproject.toml`): semver; pre-releases use
  PEP 440 (`1.0.0rc1`).
- **Document schema** (`SCHEMA_VERSION` in
  `src/udr_core/models/document.py`): independent, starts at 0.1.0;
  changes require a registered `Migration` and `docs/SCHEMA.md`
  updates.
- **Plugin/renderer API**: tracked via `PluginManifest.api_version`;
  breaking changes bump it and are documented in
  `docs/PLUGIN_CONTRACT.md`.
