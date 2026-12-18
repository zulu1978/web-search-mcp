# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **Design docs → [wiki](https://gitlab.com/sydasif/web-search-mcp)** — tool selection guide, design decisions, recommended workflows, tools status, plugin setup, and development standards.

## Common Commands

### Development

- **Install dependencies**: `uv sync`
- **Run server**: `uv run omnisearch` (or `uv run python -m web_search_mcp.server`)
- **Lint**: `uv run ruff check .`
- **Format**: `uv run ruff format .`
- **Type check**: `uv run mypy .`

### Version / Release

- **Bump version** in ALL five files: `pyproject.toml`, `web_search_mcp/__init__.py`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and the `uv.lock` editable entry (`name = "web-search-mcp"` block — HYPHENS)
- **After version bump**: run `uv sync` to update lockfile and rebuild package
- **Changelog**: add a `## [X] - YYYY-MM-DD` entry to `CHANGELOG.md` (Keep a Changelog + SemVer)
- **Ship**: `git add -A && git commit -m "release: vX"`, then `git tag vX`, `git push origin main`, `git push origin vX`
- **Plugin auto-updates** on reload when version changes

### Testing

- **Run all tests**: `uv run pytest`
- **Run single test file**: `uv run pytest tests/test_module.py`
- **Run specific test**: `uv run pytest tests/test_module.py::test_function_name`
- **Run with coverage**: `uv run pytest --cov=web_search_mcp`

## Architecture

### High-Level Design

The project is a **FastMCP** server that exposes a suite of web search and data retrieval tools to LLMs. It follows a "Registry-Implementation" pattern:

- **Registry (`server.py`)**: The central point where `FastMCP` is initialized and tools are decorated with `@mcp.tool`. It handles the mapping between MCP tool definitions and the underlying Python implementations.
- **Implementation Layers**:
  - `search/`: Implements core web search engines (e.g., DuckDuckGo, Exa).
  - `social/`: Integrates with community platforms (GitHub, Hacker News, X, LinkedIn).
  - `tools/`: Contains specialized utilities (arXiv, Wikipedia, Digg, Techmeme, Polymarket, Rerank).
- **Internal Infrastructure (`_` prefixed folders)**:
  - `_http/`: Centralized HTTP client logic to ensure consistent timeouts, headers, error handling, and SSRF protection (blocks private/internal IP addresses).
  - `_models/`: Shared Pydantic models for requests and responses to ensure type safety across the server.
  - `_config/`: Manages settings, environment variables, and global rate limits. See `limits.py` for hard-coded result depth constraints (e.g., `quick`, `default`, `deep`) used by social tools.
  - `_utils/`: Low-level helpers for markdown formatting, result scoring, and date-window utilities.

### Project Layout

```text
web_search_mcp/
├── server.py          # Entry point: FastMCP init, @mcp.tool registrations
├── search/            # Search engine implementations
│   ├── ddg.py         # DuckDuckGo search + trafilatura page fetch
│   └── exa.py         # Exa SDK search & content fetch (lazy-init client)
├── social/            # Community platform integrations
│   ├── github.py      # GitHub Search API + gh CLI issue rendering
│   ├── hackernews.py  # Algolia HN API + comment enrichment
│   ├── linkedin/      # LinkedIn search via DDG + Jina Reader
│   │   ├── __init__.py    # LinkedIn search tool registration
│   │   └── client.py      # DDG search + Jina Reader enrichment
│   └── x.py           # X/Twitter search via Xquik API or vendored Bird CLI
├── sources/           # Companion read tools (search → deep-read), adapted from research-sources (MIT)
│   ├── base.py        # Shared rate-limited fetch_json + error taxonomy
│   ├── hackernews.py  # read_hackernews_thread: story + comments via Algolia HN API
│   ├── reddit.py      # read_reddit: post + comments via Arctic Shift archive
│   ├── linkedin.py    # read_linkedin_post / read_linkedin_profile (public, no cookies)
│   ├── x.py           # read_x_thread / read_x_replies / read_x_timeline via FxTwitter
│   ├── appstore.py    # search_appstore / read_appstore via iTunes search API
│   └── monid_reddit.py # search_reddit / read_reddit / read_subreddit_posts / read_reddit_user via Monid Free API
├── tools/             # Specialized reference utilities
│   ├── arxiv.py       # arXiv paper search
│   ├── wikipedia.py   # Wikipedia MediaWiki API
│   ├── digg.py        # Digg AI 1000 clusters via digg-pp-cli
│   ├── techmeme.py    # Techmeme tech news via techmeme-pp-cli
│   └── polymarket.py  # Polymarket prediction markets via Gamma API
├── _config/           # Settings, env vars, rate limits, depth tiers
│   ├── settings.py    # pydantic-settings (EXA_API_KEY, SEARCH_MCP_ prefix)
│   └── limits.py      # Per-platform quick/default/deep limits, timeouts
├── _http/             # Shared HTTP + SSRF protection
│   └── client.py      # validate_url, http_client, get_json_client
├── _models/           # Pydantic request/response models
│   ├── requests.py    # SearchRequest
│   ├── responses.py   # ErrorResponse, SearchResponse, PageResponse
│   └── types.py       # Depth, ResponseFormat, SearchType, FetchOutputFormat
├── _utils/            # Shared helpers
│   ├── dates.py       # Time-range and date-window utilities
│   ├── formatting.py  # Markdown formatters, date/epoch utils
│   ├── rate_limiter.py # Token-bucket rate limiter
│   └── scoring.py     # Relevance scoring
└── vendor/            # Vendored third-party tools
    └── bird-search/   # Node.js CLI for X/Twitter search
```

### Tool Implementation Flow

When adding a new tool:

1. Define the logic in the appropriate module (`search/`, `social/`, `tools/`, or `sources/`).
2. Define necessary request/response models in `_models/`.
3. Register the tool in `server.py` using the `@mcp.tool` decorator, ensuring a clear docstring is provided as it serves as the tool's description for the LLM.

---

## Key Architectural Patterns

### Depth Tiers (`_config/limits.py`)

All social tools respect `Depth = "quick" | "default" | "deep"` with per-platform caps:

- Controls result limits AND enrichment counts (comments, posts)
- Example: GitHub `quick=15/default=30/deep=60` results, enrichment `quick=3/default=5/deep=8`

### SSRF Protection (`_http/client.py:validate_url`)

Blocks ALL private/internal IP ranges:

- Loopback (127/8, ::1)
- Private (10/8, 172.16/12, 192.168/16, fd00::/8)
- Link-local (169.254/16, fe80::/10)
- Carrier-grade NAT (100.64.0.0/10)
- Reserved (240.0.0.0/4, ::2)

### Graceful Degradation

- `search_web`: DDG first → Exa fallback on error/zero results
- `fetch_page`: httpx → trafilatura → Exa server-side render (if `EXA_API_KEY` set)

### Unified Response Models (`_models/responses.py`)

All tools return `SearchResponse` (structured) or markdown via `format_results_markdown()`:

- `SearchResult`: title, href, url, body
- `SearchResponse`: query, search_type, total_results, results[], has_more, next_page
- `PageResponse`: url, length, content, metadata, warning
- `ErrorResponse`: error, details

### Rate Limiting (`_utils/rate_limiter.py`)

Token-bucket limiters per endpoint:

- Search: 30/min (configurable via `SEARCH_MCP_RATE_LIMIT_SEARCH`)
- Fetch: 20/min (configurable via `SEARCH_MCP_RATE_LIMIT_FETCH`)
- GitHub: 30/min authenticated, 10/min unauthenticated
- X: depth-based timeouts (quick=30s, default=45s, deep=60s)
- Exa: 10/min (conservative for free tier)

### Relevance Scoring (`_utils/scoring.py`)

- `token_overlap_relevance(query, text)`: Jaccard-style token overlap (0-1)
- `compute_relevance(query, title, rank_index, engagement)`: Blends rank decay + content overlap + engagement boost

### Non-obvious Gotchas

- **FastMCP 4.2.x requires `structured_content` to be a dict or None** — a list/str is rejected (`must be a dict or None. Got list`). Route every non-dict value through `_structured_dict(...)` in `server.py` (lists wrap to `{"results": [...]}`, strings to `{"content": "..."}`). Never set it raw.
- **FxTwitter is flaky** — 404/500 for valid requests; `/2/profile/{handle}/statuses` can 500 for minutes. `read_x_*` retries `not_found`/`upstream_error` up to `FX_TRIES = 3` (`sources/x.py`) and fails fast on rate-limit/block. A single live failure is NOT proof of a bug — probe the exact URL with curl across a few minutes before "fixing".
- **`has no attribute 'format_*_markdown'` = a missing formatter, not a fetch failure** — the data call may have succeeded; the formatter was renamed/removed. Restore it (`_utils/formatting.py` has the shared `format_search_response_markdown(...)`); add a unit test that exercises the formatter.
- **Monid `/v1/run` 404 is the DOCUMENTED no-match answer** — `classify_http_status` must map 404 → `not_found` (Monid found no match), NOT `upstream_error`. `/v1/inspect` is the ground truth for an endpoint schema (the `{url}`→`{post}` drift caused a 400 `Unrecognized key`), so re-read `/v1/inspect` before writing code against a key. Monid is intermittently slow (>30s, ~4s on retry) — retry, don't "fix".

---

## Testing Strategy

Tests are organized by module with `_internals` suffix for unit tests of internal functions:

| Test File                          | Covers                               |
| ---------------------------------- | ------------------------------------ |
| `test_exa_helpers.py`              | Exa time-range, region conversion    |
| `test_github_internals.py`         | GitHub parsing, token resolution     |
| `test_hackernews_internals.py`     | Algolia params, comment extraction   |
| `test_internals_linkedin.py`       | DDG query building, Jina parsing     |
| `test_internals_scoring_limits.py` | Scoring formulas, depth limits       |
| `test_x.py`                        | Bird/Xquik parsing, auth checks      |
| `test_digg_internals.py`           | CLI parsing, age conversion          |
| `test_techmeme_internals.py`       | CLI parsing, date windowing          |
| `test_polymarket_internals.py`     | Query expansion, topic filtering     |
| `test_http_security.py`            | SSRF protection, URL validation      |
| `test_e2e_tools.py`                | End-to-end tool smoke tests          |

Run tests with: `uv run pytest [options]`

---

## Environment Variables (Developer Reference)

| Variable                       | Default              | Purpose                              |
| ------------------------------ | -------------------- | ------------------------------------ |
| `EXA_API_KEY`                  | ""                   | Exa SDK initialization               |
| `GITHUB_TOKEN`                 | ""                   | GitHub API auth (fallback to gh CLI) |
| `AUTH_TOKEN` + `CT0`           | ""                   | X Bird CLI session cookies           |
| `XQUIK_API_KEY`                | ""                   | Xquik API backend                    |
| `MONID_API_KEY`                | ""                   | Monid Free API (Reddit; free, no card) |
| `SEARCH_MCP_USER_AGENT`        | "web-search-mcp/1.0" | HTTP User-Agent                      |
| `SEARCH_MCP_RATE_LIMIT_SEARCH` | 30                   | Search RPM                           |
| `SEARCH_MCP_RATE_LIMIT_FETCH`  | 20                   | Fetch RPM                            |

---

## Dependencies

| Package                     | Purpose                |
| --------------------------- | ---------------------- |
| `fastmcp>=4.2`              | MCP server framework   |
| `ddgs>=9.10.0`              | DuckDuckGo search      |
| `exa-py`                    | Exa AI SDK             |
| `trafilatura>=1.12.0`       | HTML → text extraction |
| `arxiv>=4.0.0`              | arXiv API client       |
| `pydantic>=2.12.5`          | Data validation        |
| `pydantic-settings>=2.12.0` | Settings management    |
| `httpx>=0.28.1`             | HTTP client            |
| `tenacity>=9.1.4`           | Retry logic            |
| `ruff>=0.14.13`             | Lint/format (dev)      |
| `mypy>=1.19.1`              | Type checking (dev)    |
| `pytest>=9.0.2`             | Testing (dev)          |
