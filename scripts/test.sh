#!/usr/bin/env bash
# Run the test suite.
# Usage: scripts/test.sh [pytest args...]
#   scripts/test.sh                  # full suite
#   scripts/test.sh tests/test_pdf.py -q
#   scripts/test.sh --cov=udr_core    # with coverage
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Prefer project virtualenvs, then fall back to PATH.
PYTEST=""
for candidate in .venv-new/bin/pytest .venv/bin/pytest; do
  if [[ -x "$candidate" ]]; then
    PYTEST="$candidate"
    break
  fi
done
if [[ -z "$PYTEST" ]] && command -v pytest >/dev/null 2>&1; then
  PYTEST="pytest"
fi
if [[ -z "$PYTEST" ]]; then
  echo "error: pytest not found on PATH or in .venv*/bin" >&2
  exit 1
fi

exec "$PYTEST" "$@"
