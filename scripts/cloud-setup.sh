#!/usr/bin/env bash
# Installs the locked dependencies when a Claude Code cloud session starts.
# On your own machine it does nothing: run `uv sync --locked --extra dev` yourself.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/..}"

if ! command -v uv >/dev/null; then
  echo "cloud-setup: uv is not installed, so dependencies were not installed." >&2
  exit 1
fi

uv sync --locked --extra dev --quiet
echo "Dependencies installed. Run checks with: uv run pytest, uv run ruff check ., uv run mypy netexplore"
