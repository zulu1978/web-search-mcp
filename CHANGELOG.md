# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.4] - 2026-12-31

### Fixed

- `read_appstore` now reads customer reviews from the App Store web API (`apps.apple.com/api/apps/v1/.../reviews`) when Apple's RSS review feed returns no entries. Apple's feed now answers 200 with an empty feed for every app; the listing was returned with no reviews.
- `read_x_trends` now retries an empty `trends` array (FxTwitter answers 200 with `trends: []` while its trending feed warms up) up to 3 times.
- `read_x_media` / `read_x_timeline` / all FxTwitter reads now use a 20s request timeout instead of 15s, since FxTwitter can take 7-16s to answer.
- `search_x` now keeps only posts that mention every plain query term, so unrelated posts from loose keyword matching are dropped. If no post matches all terms, it returns the original results.

## [1.1.3] - 2026-12-31

### Added

- Offline tests for the two fallbacks below (`tests/test_x.py`, `tests/test_linkedin.py`).

### Fixed

- `search_x` now falls back to the Bird CLI when Xquik rejects the API key (HTTP 401/403) and Bird is available and authenticated.
- `search_linkedin` now retries DuckDuckGo up to 3 times and falls back to Exa when DDG fails or returns no results.

## [1.1.2] - 2026-12-31

### Added

- `SearchResult` now has an optional `date` field. Items with `published_at` or `date` keep it, and the shared markdown formatter prints it under each result.
- Offline tests for the five fixes below (`tests/test_x.py`, `test_sources_x.py`, `test_github_internals.py`, `test_tools_wikipedia.py`, `test_sources_base.py`, `test_sources_formatters.py`).

### Fixed

- `search_x` now returns a single `XERR` item when the backend fails, instead of an empty "No X/Twitter results found" list that hid the error.
- `read_x_timeline` now retries transient `network_error` and `timeout` failures up to 3 tries (same as `not_found` / `upstream_error`).
- `search_github` adds `in:title` only to single-word queries; multi-word queries now search all fields and return results.
- `search_wikipedia` caps the default output at 12,000 chars (`WIKIPEDIA_MAX_CHARS` still overrides it).

## [1.1.1] - 2026-12-27

### Fixed

- `.mcp.json` now forwards `MONID_API_KEY` to the server, so the Monid-backed tools (Reddit, TikTok, YouTube) receive the free API key from the client environment instead of failing with "MONID_API_KEY is not set".

## [1.1.0] - 2026-12-25

### Added

- Circuit breaker for flaky upstreams (`web_search_mcp/_utils/circuit_breaker.py`): a per-source breaker (FxTwitter threshold 3, Monid threshold 5, 60s cooldown, half-open probe, bounded registry 512, injectable clock) that fails fast instead of retrying a known-sick upstream. Retries still cover transient blips; 4xx/404/429/auth/config errors never trip it. Wired into `search/ddg.py`, `search/exa.py`, `sources/monid_base.py`, `sources/x.py`.
- 22 unit tests for the breaker (`tests/test_circuit_breaker.py`) plus an autouse reset in `tests/conftest.py`.

## [1.0.1] - 2026-12-24

### Added

- `SECURITY.md` and a README reference to it (security policy).

## [1.0.0] - 2026-12-24

### Added

- First stable release. README badges for PyPI version/downloads, MIT license, and GitLab CI.
- Official MCP Registry install (`mcp add io.github.zulu1978/web-search-mcp`).

### Changed

- All install methods now use the PyPI package (`omni-search-mcp`) instead of the Git repository URL — Options A/B, `.mcp.json`, and OpenCode installs.
- Option D fixes: GitHub marketplace path uses `zulu1978/web-search-mcp`; OMP install uses the full GitLab repository URL; noted the GitHub mirror is a read-only replica.

## [0.12.13] - 2026-12-24

### Added

- Official MCP Registry prep: `<!-- mcp-name: io.github.zulu1978/web-search-mcp -->` marker as the README's first line (PyPI ownership verification) and `server.json` for `io.github.zulu1978/web-search-mcp` (PyPI package `omni-search-mcp`).

## [0.12.12] - 2026-12-21

### Added

- `read_x_post(url)` — one X post via FxTwitter `GET /2/status/{id}` (API v2 single-post endpoint).
- `read_x_trends(count=20)` — X trending topics via `GET /2/trends?count=N` (count clamped 1..50, default 20).
- `read_x_media(handle, depth)` — an account's posts with media via `GET /2/profile/{handle}/media`.
- `item_to_result` now carries `engagement` (additive, matches `items_to_search_response`), so `read_x_trends` surfaces each trend's `rank`; pinned by a unit test.
- Bundled plugin skills (`skills/research`, `skills/debug`, `skills/review-plan`) now document the three new tools.

## [0.12.11] - 2026-12-20

### Changed

- Bundled plugin skills (`skills/research`, `skills/debug`, `skills/review-plan`) now document the TikTok and YouTube tools. `research` gains a Video platforms row in the Tools table, YouTube/TikTok rows in Source Weighting and Phase 3 community mining, and per-platform notes (YouTube = transcripts for exact wording, TikTok = engagement, transcripts rarely archived). `debug` extends the thread/post/profile reader row with the video readers. `review-plan` adds rows for "a specific YouTube video/channel says X" (transcript for exact wording) and "a specific TikTok says X", and lists YouTube/TikTok among the platforms `fetch_page` cannot reach.

## [0.12.10] - 2026-12-20

### Fixed

- TikTok video author rendered as a Python dict repr (`@{'handle': 'webloved', ...}`) — Monid returns `author` as `{handle, displayName}`, not a plain string. The converter now handles both dict and string author shapes and renders `@<handle>`. Unit test `tests/test_sources_monid_tiktok.py` updated to the real dict shape so this is pinned.

## [0.12.9] - 2026-12-20

### Added

- **Monid Free TikTok API** (6 tools, provider `sft`, `$0.00`): `search_tiktok` (with `sort_by`/`posted_within`), `read_tiktok_profile`, `read_tiktok_videos`, `read_tiktok_video`, `read_tiktok_comments`, `read_tiktok_transcript`.
- **Monid Free YouTube API** (6 tools, provider `sft`, `$0.00`): `search_youtube`, `read_youtube_video`, `read_youtube_transcript` (with `language`), `read_youtube_comments`, `read_youtube_channel`, `read_youtube_channel_videos`.
- **Shared Monid transport** `web_search_mcp/sources/monid_base.py`: one `post_run` (`POST /v1/run`), the `classify_*` classifiers and a single `monid_limiter` for the whole provider. `monid_reddit.py` refactored onto it (its transport/classifiers removed; `classify_*`/`extract_output_payload` re-exported for backward compatibility).
- Tool count is now 37 (was 25). New `DEPTH_LIMITS` keys: `monid_tiktok_search/videos/comments`, `monid_youtube_search/comments/channel_videos`. New tests `tests/test_sources_monid_tiktok.py` / `test_sources_monid_youtube.py`; formatter + tool-surface tests extended.

### Changed

- Every Monid call now routes through the shared `monid_base` transport and one shared rate limiter (free tier: 50/hour, 200/day shared across the sft social tools).

## [0.12.8] - 2026-12-19

### Changed

- **Codebase cleanup**: removed dead private duplicate functions in `social/x.py` (bodies shadowed by legacy aliases); deduplicated the `ErrorResponse → ToolResult` error return across all 20+ MCP tools in `server.py` into a single `_error_tool_result` helper. Behavior-preserving.
- **Test fix**: `tests/test_sources_reddit.py` now stubs `validate_url` with an injectable public-IP resolver so the Arctic Shift read tests run offline (live DNS fails in sandboxed/CI environments). All 576 offline tests pass.

## [0.12.7] - 2026-12-17

### Fixed

- **Monid `search_reddit` misreported a no-results search as `upstream_error`**: Monid's `/v1/run` returns transport HTTP 404 as its documented no-match answer, but `classify_http_status` treated any non-200 as `upstream_error`. A normal "nothing found" search now maps to `not_found` (matching `classify_provider_status`), so an empty result surfaces honestly instead of as an infrastructure error. 401/402/429/5xx mapping unchanged. Pinned by `test_404_not_found` (was the wrong `test_404_upstream_error`).

## [0.12.6] - 2026-12-14

### Changed

- **`read_reddit` now reads a Reddit thread through the Monid free API** (`/free/reddit/post` + `/free/reddit/comments`), replacing the Arctic Shift archive reader (which intermittently 422'd). The first result is the post, the rest are up to 25 comments in thread order (depth quick/default/deep = 5/15/25). A non-reddit post URL is a `usage` error; a post Monid has no record of is `not_found`; a thread with no archived comments returns the post alone. Requires `MONID_API_KEY` (already wired). Arctic Shift is retained in `sources/reddit.py` but no longer wired to the tool.

## [0.12.5] - 2026-12-14

### Fixed

- **`search_polymarket` json-mode still showed `Volume: $0`**: the server's `response_format="json"` markdown branch rebuilt items with hardcoded empty `engagement` (and no body key), so the formatter rendered `$0` even though `SearchResult.engagement` carried the real figures. The branch now passes `engagement=r.engagement` (with `body` as a fallback), matching the digg fix. Pinned by a regression test.

## [0.12.4] - 2026-12-14

### Fixed

- **`search_wikipedia` empty query returned success**: an empty `query` produced `_Error: Empty query._` with `success: true` — now returns `ErrorResponse(error="usage")` (`is_error=True`). Pinned by a regression test.
- **`fetch_github_thread` nonexistent issue returned success**: a failed `gh view` surfaced `_Error: ...Could not resolve..._` with `success: true` — now returns `ErrorResponse(error="not_found")` (and `error="usage"` for missing/unauthorized `gh`). Pinned by a regression test.
- **`search_polymarket` json-mode showed `Volume: $0`**: the markdown renderer read empty engagement in json mode; it now parses the real volume/liquidity/outcomes from the body, and `Liquidity` is included in the body builder. Pinned by 3 regression tests.
- **`search_hackernews` silently ignored an invalid `from_date`/`to_date`**: a malformed date (or a half-specified range) was dropped, returning unfiltered results; it now raises `ValueError` and the server returns `ErrorResponse(error="usage")`. Pinned by 3 regression tests.
- **`search_digg` json-mode showed `0 posts, 0 authors`**: the server rebuilt items with hardcoded empty `engagement`; added an optional `engagement` field to `SearchResult` (populated by `items_to_search_response`) and read it in the digg markdown branch. Pinned by 4 regression tests.

## [0.12.3] - 2026-12-14

### Fixed

- **`structured_content` must be a `dict | None` for FastMCP 4.2.x**: `search_arxiv`, `search_wikipedia` and `fetch_github_thread` passed a markdown string as `structured_content`, and `search_hackernews`, `search_github`, `search_x`, `fetch_github_comments`, `search_digg`, `search_techmeme`, `search_polymarket` passed a raw list when `response_format="json"` — all rejected at the MCP boundary with `structured_content must be a dict or None`. Added `_structured_dict` (wraps lists as `{"results": ...}`, strings as `{"content": ...}`, passes dicts/None through) and applied it at every affected return site. Pinned by `tests/test_structured_content.py` (5 tests; suite now 573).

## [0.12.2] - 2026-12-14

### Fixed

- **Restored missing source markdown formatters**: the 8 OmniSearch read/search tools (`read_x_thread`, `read_x_replies`, `read_x_timeline`, `read_hackernews_thread`, `search_appstore`, `read_appstore`, `read_subreddit_posts`, `read_reddit_user`) failed at format time with `no attribute format_*_markdown` because their source modules lacked the formatter. Added a shared `format_search_response_markdown` in `_utils/formatting.py` and module-level delegates in `sources/appstore.py`, `sources/hackernews.py`, `sources/monid_reddit.py`, `sources/reddit.py`, `sources/x.py`. Pinned by `tests/test_sources_formatters.py` (22 tests; suite now 568).

## [0.12.1] - 2026-12-13

### Added

- **Pure-function test coverage**: 86 new tests across `tests/test_x_pure.py`, `tests/test_monid_reddit_pure.py`, `tests/test_cli_pure.py` (full suite now 546).

### Changed

- **Function-first refactor**: separated pure logic from I/O in `search_x` (`social/x.py`, 10 pure functions), `_post_run` (`sources/monid_reddit.py`, 4), `run_cli` (`tools/_cli.py`, 3, plus backward-compatible `coerce_list` alias). Behavior-preserving.
- **Codebase cleanup**: purged stale `rerank_results` references from `CLAUDE.md` and in-repo skills (`skills/debug`, `skills/research`, `skills/review-plan`).
- **Modernization**: E501 line-length fixes in `server.py`; string-concat → f-string in `reddit.py`/`appstore.py`; inlined `_cli_log` in `digg.py`/`techmeme.py`; removed dead code after early return in `search_linkedin` and duplicate `Literal` import.

## [0.12.0] - 2026-12-13

### Added

- **Structured Tool Output**: All 25 tools now return `ToolResult` with both human-readable markdown content and structured JSON (`structured_content`) plus runtime metadata (`meta`). Enables LLMs to consume typed data directly.
- **Response Caching Middleware**: 5-minute TTL caching for search tool results (`CallToolSettings`), 1-minute for `list_tools` (`ListToolsSettings`). Reduces duplicate API calls to DDG, Exa, GitHub, X, etc.
- **Observability Middleware Stack**: `ErrorHandlingMiddleware` (with tracebacks), `TimingMiddleware`, `LoggingMiddleware`, `RateLimitingMiddleware` (30 req/s).
- **Background Tasks Support**: Optional `fastmcp[tasks]` dependency with `TasksExtension` registered. Ready for async tools requiring long-running execution (returns task handles immediately).

### Removed

- **`rerank_results` removed** (tool count 26 → 25). The tool was superseded by `search_web`'s provider/domain scoping; its stale references were purged in v0.12.1. This reconciles the count with v0.11.7 (26 tools) and v0.12.9 ("was 25").

### Changed

- **FastMCP upgraded**: 2.14.4 → 4.2.9 (breaking migration handled: removed internal `_tool_manager` access, updated to `list_tools()` API).
- **Middleware order standardized**: Error handling → Rate limiting → Timing → Logging → Caching (inbound first).

### Fixed

- **Test compatibility**: Updated `test_tools_companion_read.py` to use FastMCP 4's public `list_tools()` method instead of removed `_tool_manager` internal attribute.

## [0.11.8] - 2026-12-12

### Changed

- Codebase cleanup: extracted shared CLI helpers into `web_search_mcp/tools/_cli.py`
  (`run_cli`, `coerce_list`, `is_available`, `_log`); deduped `digg` and `techmeme`
  to use them; replaced 29 per-tool `_get_*` lazy helpers in `server.py` with one
  `_lazy_import`; inlined `_get_criterion_map` in `arxiv`; removed unused
  `MAX_WORKERS` in `github`.

### Fixed

- `techmeme._run_cli` now normalizes a top-level JSON array from the CLI to the
  `{"results": [...]}` envelope (previously crashed with `AttributeError`).

### Added

- Unit tests for the shared CLI helpers (`tests/test_cli.py`) and a techmeme
  regression test for the top-level-array case.

## [0.11.7] - 2026-12-12

### Added

- Three Monid Free Reddit API tools: `search_reddit`, `read_subreddit_posts`,
  `read_reddit_user` (module `web_search_mcp/sources/monid_reddit.py`, provider
  `sft`). Every list call is bounded by `limit`; missing/invalid key returns an
  honest error instead of fabricated data.

## [0.11.6] - 2026-12-12

### Fixed

- The three `read_x_*` tools now retry FxTwitter's intermittent HTTP 404/5xx
  responses (up to 3 attempts, mirroring `research-sources` `FX_TRIES`), so a
  transient upstream failure no longer surfaces as a hard error; rate limits
  and usage errors still fail fast.
- Normalized `ruff format` across the repository.

## [0.11.5] - 2026-12-12

### Added

- Nine companion read/search tools for the search -> deep-read workflow, adapted
  from `research-sources` (MIT) onto the server's own HTTP/SSRF/rate-limit stack:

  - `read_hackernews_thread` - a story and its comments via the Algolia HN API.
  - `read_reddit` - a Reddit thread (post + comments) via the Arctic Shift archive; no request to reddit.com.
  - `read_linkedin_post` - a public LinkedIn post (author, text, comments).
  - `read_linkedin_profile` - a public LinkedIn profile (name, company, location, followers).
  - `read_x_thread` / `read_x_replies` / `read_x_timeline` - an X thread, its replies, or an account timeline via FxTwitter (no login).
  - `search_appstore` / `read_appstore` - App Store search and a listing plus customer reviews via the public iTunes feeds.

  The server now exposes **23 tools** (was 14). All new tools are read-only, return
  typed response models, SSRF-validate user-supplied URLs, and respect per-source
  rate limits. See `THIRD_PARTY_LICENSES.md` for the MIT attribution.
