#!/usr/bin/env bash
# Lint the codebase (ruff check) and optionally type-check (mypy).
# Usage: scripts/lint.sh [--mypy] [ruff check args...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Prefer project virtualenvs (they carry the right plugin/deps),
# then fall back to whatever is on PATH.
find_tool() {
  local tool="$1"
  for candidate in ".venv-new/bin/$tool" ".venv/bin/$tool"; do
    if [[ -x "$candidate" ]]; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  if command -v "$tool" >/dev/null 2>&1; then
    printf '%s' "$tool"
    return 0
  fi
  return 1
}

RUFF="$(find_tool ruff)" || {
  echo "error: ruff not found" >&2
  exit 1
}

MYPY=""
if [[ "${1:-}" == "--mypy" ]]; then
  shift
  MYPY="$(find_tool mypy)" || {
    echo "error: --mypy requested but mypy not found" >&2
    exit 1
  }
fi

"$RUFF" check "$@"
if [[ -n "$MYPY" ]]; then
  "$MYPY" src/udr_core
fi
