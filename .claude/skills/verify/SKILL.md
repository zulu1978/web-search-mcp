---
name: verify
description: Run the repository's full verification gate (scripts/check.sh) and report the real result — used before claiming a change is done or a PR is ready.
---

# Verify Skill

Run the project's full verification gate exactly as CI does, and report the real
outcome (exit code + output), never a claimed one.

## When to use

- Before claiming any Python change is done.
- Before a PR is ready for review.
- Whenever CI is red and you need the real result.

## How to run

```bash
# From the repo root:
./scripts/check.sh
```

Offline by default (excludes the network-dependent `tests/test_e2e_tools.py`).
To include end-to-end network tests:

```bash
SEARCH_MCP_CHECK_ONLINE=1 ./scripts/check.sh
```

## What it covers

1. `uv sync --frozen` — dependencies match the lockfile
2. `uv run ruff check .` — lint
3. `uv run ruff format --check .` — formatting
4. `uv run mypy .` — type checking
5. `uv run pytest` — test suite (offline subset unless `SEARCH_MCP_CHECK_ONLINE=1`)

Any nonzero exit from any step fails the gate. Report the failing step, its exit
code, and the tail of its output.

## Success criteria

- All five steps exit 0.
- No commented-out code or debug artifacts left in the change.
- No secrets committed (.env, credentials, tokens).

## Report back

- Which step failed (if any) and its exit code.
- The relevant output tail.
- Whether `SEARCH_MCP_CHECK_ONLINE=1` was needed for network tests.
