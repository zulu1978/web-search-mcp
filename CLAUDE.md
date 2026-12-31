# CLAUDE.md

Guidance for Claude Code working in this repo. Design docs live on the [wiki](https://gitlab.com/sydasif/web-search-mcp).

## Commands

- Install: `uv sync`
- Run server: `uv run omnisearch` (or `uv run python -m web_search_mcp.server`)
- Lint: `uv run ruff check .` | Format: `uv run ruff format .` | Type check: `uv run mypy .`
- Tests: `uv run pytest` (one file: `uv run pytest tests/test_module.py`; coverage: `uv run pytest --cov=web_search_mcp`)

## Architecture (not obvious from the code)

FastMCP server exposing web search / social / reference tools. Registry (`server.py`) maps `@mcp.tool` definitions to implementations in `search/`, `social/`, `tools/`, `sources/`; shared HTTP + SSRF protection in `_http/`, models in `_models/`, config in `_config/`, helpers in `_utils/`.

- Depth tiers `quick`/`default`/`deep` (`_config/limits.py`) cap results and enrichment.
- `validate_url` (`_http/client.py`) blocks loopback/private/link-local/CGNAT/reserved IPs (SSRF).
- `search_web`: DDG first → Exa fallback on error or zero results.
- `fetch_page`: httpx → trafilatura → Exa server-side render (if `EXA_API_KEY`).
- FastMCP 4.2 requires `structured_content` to be a dict or `None` — route non-dicts through `_structured_dict(...)` in `server.py`.
- FxTwitter is flaky; `read_x_*` retries `not_found`/`upstream_error`/`network_error`/`timeout` up to 3 times (`FX_TRIES`, short backoff), fails fast on rate-limit/block. A single live failure is not a bug — probe with curl across a few minutes.
- `search_x` prefers Xquik when `XQUIK_API_KEY` is set. If Xquik returns HTTP 401/403 and the Bird CLI is available and authenticated, it falls back to Bird. `search_x` returns a single `XERR` item when the backend fails — never an empty list that hides the error. `search_github` adds `in:title` only for single-word queries; multi-word queries search all fields. `search_wikipedia` caps default output at 12,000 chars (`WIKIPEDIA_MAX_CHARS` overrides). Items with `published_at`/`date` carry `SearchResult.date`, shown by the shared formatter.
- `search_linkedin`: DDG `site:` search with up to 3 retries on errors or unusable URLs, then Exa fallback (`domain="linkedin.com"`, needs `EXA_API_KEY`) when DDG errors or returns no results. If DDG raised and Exa returns nothing, the DDG error is re-raised.
- Monid `/v1/run` 404 = documented no-match → `not_found`, not `upstream_error`; `/v1/inspect` is the schema ground truth.
- Upstream resilience: `_utils/circuit_breaker.py` is a per-source circuit breaker (threshold: FxTwitter 3, Monid 5; 60s cooldown; half-open probe; bounded registry 512; injectable clock). Retries cover transient blips; a tripped breaker fails fast with a `CircuitOpenError` (retry_after) instead of retrying a known-sick upstream. 4xx/404/429/auth/config errors never trip it — only sustained 5xx/network failures do.

## Done / off limits (cloud sessions)

- Done = verification gate green: `./scripts/check.sh` exits 0 (offline by default; `SEARCH_MCP_CHECK_ONLINE=1` includes end-to-end network tests).
- Do not edit `.claude/hooks/on-stop.sh`, `.claude/settings.json`, or `scripts/check.sh` — protected by deny rules in `.claude/settings.json`.
- Secret reads (`.env`, `.git/**`), destructive git (`reset --hard`, `push --force`, `tag`, `commit --amend/-am`), and `rm -rf` are denied.
- The stop hook runs `scripts/check.sh` in cloud sessions (`CLAUDE_CODE_REMOTE=true`) with a 3-strike backoff before letting Claude stop.
