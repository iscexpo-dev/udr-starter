#!/usr/bin/env bash
# Run the test suite with coverage reporting.
# Usage: scripts/test-cov.sh [pytest args...]
#   scripts/test-cov.sh              # full suite + term-missing report
#   scripts/test-cov.sh tests/test_pdf.py -q
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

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

exec "$PYTEST" --cov=udr_core --cov-report=term-missing "$@"
