#!/bin/bash
# scripts/check.sh — fresh-clone verification gate for web-search-mcp.
#
# Runs on a fresh clone, starts any services it needs, stays fast, and exits
# nonzero if any check fails. Offline by default: end-to-end network tests
# (test_e2e_tools.py) only run when SEARCH_MCP_CHECK_ONLINE=1.
set -euo pipefail

cd "$(dirname "$0")/.."

ONLINE="${SEARCH_MCP_CHECK_ONLINE:-0}"

echo "==> uv sync --frozen"
uv sync --frozen

echo "==> ruff check"
uv run ruff check .

echo "==> ruff format --check"
uv run ruff format --check .

echo "==> mypy"
uv run mypy .

echo "==> pytest"
if [ "$ONLINE" = "1" ]; then
  echo "    (online mode: including end-to-end network tests)"
  uv run pytest
else
  echo "    (offline mode: excluding test_e2e_tools.py; set SEARCH_MCP_CHECK_ONLINE=1 to include)"
  uv run pytest --ignore=tests/test_e2e_tools.py
fi

echo "==> all checks passed"
