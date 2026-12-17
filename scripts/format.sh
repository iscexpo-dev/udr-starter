#!/usr/bin/env bash
# Format the codebase with ruff format.
# Usage: scripts/format.sh [ruff format args...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Prefer project virtualenvs, then fall back to PATH.
RUFF=""
for candidate in .venv-new/bin/ruff .venv/bin/ruff; do
  if [[ -x "$candidate" ]]; then
    RUFF="$candidate"
    break
  fi
done
if [[ -z "$RUFF" ]] && command -v ruff >/dev/null 2>&1; then
  RUFF="ruff"
fi
if [[ -z "$RUFF" ]]; then
  echo "error: ruff not found on PATH or in .venv*/bin" >&2
  exit 1
fi

exec "$RUFF" format "$@"
