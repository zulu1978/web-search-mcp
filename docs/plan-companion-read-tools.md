# Plan — Companion Read Tools (Deep Research) for web-search-mcp

**Status:** Superseded | **Target repo:** `~/Projects/web-search-mcp` (branch `main`) | **Date:** 2026-12-12

> **Superseded (as of v0.12.12):** This plan covered the original 9 companion read tools. Since then Reddit search (`search_reddit`, `read_subreddit_posts`, `read_reddit_user`, v0.11.7), TikTok and YouTube (Monid free API, v0.12.9), and `read_x_post`/`read_x_media`/`read_x_trends` (v0.12.12) were all added — so the "deliberately out of scope: Reddit search, TikTok, YouTube" line below no longer holds. `read_reddit` now uses the Monid free API, not the Arctic Shift archive. See README.md and CHANGELOG.md for the current surface.

## Goal

Add **companion read tools** that run *after* a search to go deep: search finds candidates (existing 14 tools), then a read tool fetches the full thread / post / profile / listing. The pattern mirrors the existing `search_web` → `fetch_page` workflow.

## Sources (scope)

Adopt the **pure-stdlib, zero-setup** channels from `research-sources` (rsrc, MIT, 1681 tests, zero deps). Deliberately **out of scope** (need browser/session/external tools — per review): Reddit *search*, Instagram, TikTok, YouTube.

| New tool | Source | Backend | Reference (rsrc) |
|---|---|---|---|
| `read_hackernews_thread` | Hacker News thread | Algolia API | `channels/hn.py` `run_read` |
| `read_reddit` | Reddit thread | Arctic Shift archive (no request to Reddit) | `channels/reddit_archive.py` |
| `read_linkedin_post` | LinkedIn public post | 1 HTTPS request, no cookies | `channels/linkedin.py` |
| `read_linkedin_profile` | LinkedIn public profile | 1 HTTPS request, no cookies | `channels/linkedin.py` |
| `read_x_thread` | X self-thread | FxTwitter public (no creds) | `channels/x/fx.py` + `record.py` |
| `read_x_replies` | X replies to a post | FxTwitter public | `channels/x/fx.py` + `record.py` |
| `read_x_timeline` | X account timeline | FxTwitter public | `channels/x/fx.py` + `record.py` |
| `search_appstore` | App Store apps | Apple iTunes search API | `channels/appstore.py` |
| `read_appstore` | App Store reviews | Apple RSS + review feed | `channels/appstore.py` |

## Design decisions (from Claude Code review — must-fix items)

1. **Do NOT port `rsrc/http.py`.** Route all I/O through the target's existing `_http/client.py` (`validate_url`, `get_json_client`, `http_client`) and `_utils/rate_limiter.py`. No second HTTP stack, no SSRF gap.
2. **Return typed models** (`SearchResponse` / `PageResponse` / `ErrorResponse`), never the rsrc envelope dict. The envelope is a CLI contract; the MCP contract is Pydantic.
3. **SSRF-validate every user-supplied URL** (`validate_url`) before any outbound call (LinkedIn post/profile URL, X thread/replies URL, Reddit URL, App Store read URL).
4. **Per-source rate limits + depth tiers** in `_config/limits.py` (add `appstore`, `arctic_shift`, `linkedin_read`, `fxtwitter_read`, `hn_read`).
5. **MIT attribution**: keep a license header in each ported file + add `THIRD_PARTY_LICENSES.md` (rsrc LICENSE is `Copyright (c) 2026 Samuel Zhang`, MIT).
6. **`read_` prefix** for ID/URL fetch tools — consistent with `fetch_page`, `fetch_github_thread`, `fetch_github_comments`.
7. **Port/adapt rsrc's tests** — its fixtures are the behavioral oracle (rsrc's 1681 tests prove the parsing is correct).

## New package layout

```
web_search_mcp/sources/
  __init__.py
  base.py        # rate-limited JSON GET via _http/client.py + per-source RateLimiter; SourceError(code, message)
  hackernews.py  # read_hackernews_thread
  reddit.py      # read_reddit
  linkedin.py    # read_linkedin_post, read_linkedin_profile
  x.py           # read_x_thread, read_x_replies, read_x_timeline
  appstore.py    # search_appstore, read_appstore
tests/
  fixtures/      # copied from rsrc tests/fixtures/ (the oracle)
  test_sources_base.py
  test_sources_hackernews.py
  test_sources_reddit.py
  test_sources_linkedin.py
  test_sources_x.py
  test_sources_appstore.py
  test_tools_companion_read.py   # server.py registration + tool-level behavior
```

`base.py` exposes:
- `class SourceError(Exception)` with `.code` (one of the rsrc taxonomy: `auth_failed`, `rate_limited`, `blocked`, `not_found`, `timeout`, `url_mismatch`, `upstream_error`) and `.message`.
- `fetch_json(client, url, *, rate_limiter) -> Any` — rate-limited GET, returns parsed JSON, raises `SourceError` mapping HTTP 429/401/403/404 + HTML-page-in-place-of-data (the `raise_refusal` semantics from `rsrc/http.py`).
- `fetch_text(client, url, *, rate_limiter) -> str` — for HTML sources (LinkedIn).
- `to_error_response(exc) -> ErrorResponse` — converts a `SourceError` into the target's `ErrorResponse`.

## Step-wise TDD plan (strict RED → GREEN → REFACTOR, vertical slices)

Iron law: **no production code without a failing test first.** One behavior slice per cycle. Config constants (`_config/limits.py`) are the one documented exception (per TDD skill) but still get behavior tests via the depth-cap path.

### Phase 0 — Foundation (shared helpers)

**Step 0.1 — `sources/base.py` (fetch_json/fetch_text/SourceError)**
- RED: `tests/test_sources_base.py` — with an injected fake `client`/`RateLimiter`: (a) 200 + valid JSON returns parsed data; (b) 429 raises `SourceError("rate_limited")`; (c) 401 → `auth_failed`; (d) 404 → `not_found`; (e) 403 or an HTML body in place of data → `blocked`; (f) network error → `upstream_error`; (g) the rate limiter is awaited before each request. Run: `.venv/bin/pytest tests/test_sources_base.py -q` → fails (module absent).
- GREEN: implement `base.py` (adapt the `raise_refusal` / status-mapping logic from `rsrc/http.py`; keep the error taxonomy; no cookie/credential leakage in messages). Run the test → passes.
- REFACTOR: dedupe; keep `RateLimiter` injection clean.

**Step 0.2 — `_config/limits.py` per-source entries**
- RED: `tests/test_config_limits.py` — `DEPTH_LIMITS` contains `appstore`, `arctic_shift`, `linkedin_read`, `fxtwitter_read`, `hn_read`, each with `quick`/`default`/`deep`; the new read tools cap results by the depth tier. → fails (keys absent).
- GREEN: add the entries. → passes.
- (Config constants are the TDD exception; the behavior test is the depth cap in each tool.)

### Phase 1 — One TDD cycle per source (vertical slice, uses rsrc fixtures as oracle)

For each source: copy the relevant rsrc fixtures into `tests/fixtures/`, write the test (RED), implement the module (GREEN) by adapting the rsrc parsing logic and rewiring I/O to `base.py` + typed models, refactor.

**Step 1.1 — `read_hackernews_thread`**
- RED: `tests/test_sources_hackernews.py` — given the stubbed Algolia item/search response (rsrc `hn_search.json`, `hn_item.json`), returns a `SearchResponse` whose `results[0]` carries the story title/author/date and a body with comments; 404 → `ErrorResponse`; `max_comments` caps the comment count.
- GREEN: `sources/hackernews.py` (adapt `hn.py` `run_read`; ID from URL, `validate_url` not needed for pure IDs, fetch via `get_json_client` + `hn_read` limiter).
- REFACTOR.

**Step 1.2 — `read_reddit`**
- RED: `tests/test_sources_reddit.py` — given rsrc `reddit_archive_*.json` fixtures, returns a `SearchResponse`/`PageResponse` with the thread title, OP body, comment items, and engagement (score/comment counts are snapshots); a URL that fails `validate_url` (e.g. `http://127.0.0.1/`) → `ErrorResponse`; 429 → `rate_limited`; the archive is the only backend (no request to reddit.com).
- GREEN: `sources/reddit.py` (adapt `reddit_archive.py`; call `validate_url` on the input URL first; `arctic_shift` limiter).
- REFACTOR.

**Step 1.3 — `read_linkedin_post` / `read_linkedin_profile`**
- RED: `tests/test_sources_linkedin.py` — given rsrc `linkedin_post.html` / `linkedin_profile.html` fixtures, parses the public post (author, text, published_at, comments) and profile (name, company, location, followers); `validate_url` enforced on the URL; a `login_wall.html`/`linkedin_missing.html` fixture → `ErrorResponse` (not a fabricated result).
- GREEN: `sources/linkedin.py` (adapt `linkedin.py`; one HTTPS request, no cookies; `linkedin_read` limiter).
- REFACTOR.

**Step 1.4 — `read_x_thread` / `read_x_replies` / `read_x_timeline`**
- RED: `tests/test_sources_x.py` — given rsrc `x_fx_thread_single.json`, `x_fx_thread_series.json`, `x_fx_thread_reply.json`, `x_fx_thread_missing.json`, `x_fx_search_latest.json`, `x_fx_timeline.json`, `x_fx_status_reply.json` fixtures, returns the thread/replies/timeline items with author, text, date, engagement; `validate_url` on URL params; missing-credentials case returns a clean `config`-style `ErrorResponse` (never a fake result).
- GREEN: `sources/x.py` (adapt `x/fx.py` + `record.py`; FxTwitter only, no session; `fxtwitter_read` limiter).
- REFACTOR.

**Step 1.5 — `search_appstore` / `read_appstore`**
- RED: `tests/test_sources_appstore.py` — given rsrc `tests/fixtures/appstore/` fixtures (app.json, rss.json, rows.json, count.json, empty_feed.json, missing.json, zero.json, mapstr.json, mapstr_rss.json, xcode.json, xcode_*.json, wiki.json — search results, RSS reviews, count), `search_appstore(name, country)` returns apps (title, id, url, rating) and `read_appstore(url_or_id, country, sort)` returns the listing + reviews with stars/helpful-votes; URL read path validates the `apps.apple.com` URL; ambiguous name → clear `ErrorResponse`.
- GREEN: `sources/appstore.py` (adapt `appstore.py`; iTunes API + RSS; `appstore` limiter; keep the strict ID/storefront/URL verification — a mismatch is an error, not a result).
- REFACTOR.

### Phase 2 — Wire tools into `server.py`

**Step 2.1 — Register the 9 tools**
- RED: `tests/test_tools_companion_read.py` — (a) each new tool function exists on the server; (b) the registered tool surface grows from 14 to 23 — the 9 new tools are 8 read tools (`read_hackernews_thread`, `read_reddit`, `read_linkedin_post`, `read_linkedin_profile`, `read_x_thread`, `read_x_replies`, `read_x_timeline`, `read_appstore`) + 1 search tool (`search_appstore`); count `@mcp.tool(` decorators — deterministic; FastMCP 2.x has no public `list_tools()`; (c) each tool returns typed models or `ErrorResponse` on error; (d) `read_x_*`/`read_linkedin_*`/`read_reddit`/`read_appstore` call `validate_url` on user-supplied URLs (assert the validator is invoked on an internal URL).
- GREEN: add the `@mcp.tool` wrappers in `server.py` (thin: validate URL → call `sources.*` → return typed model; catch `SourceError` → `ErrorResponse`). → tests pass.
- REFACTOR: keep wrappers thin; no duplicated validation logic.

### Phase 3 — Attribution + docs

**Step 3.1 — MIT attribution**
- Add a `# Derived from research-sources (MIT License) — https://github.com/SamuelZ12/research-sources — commit <SHA>` header to each ported file; add `THIRD_PARTY_LICENSES.md` with per-file attribution + the full MIT text (`Copyright (c) 2026 Samuel Zhang`). Non-code, no test required (but lint/CI must stay green).

**Step 3.2 — Docs sweep**
- Update `README.md` (tool count 14 → 23, add the read tools to the table, note the search→read workflow) and `CLAUDE.md`; grep for the old "14 tools"/"read-only" invariants. Add `VENDORED_FROM` notes.

### Phase 4 — Verification (done)

- `.venv/bin/pytest -q` (full suite, no e2e) → all pass, no regressions.
- `.venv/bin/ruff check .` → clean.
- `.venv/bin/mypy .` → clean.
- Tool count check: 23 `@mcp.tool(` decorators; every README-listed tool registered.
- Docs sweep: no stale "14 tools"/"read-only" claims.
- No changes to `.env`, dependencies, or unrelated files.

## Risks / notes

- The ported parsing is adapted from proven rsrc code, but **our tests are the source of truth** — write them first, watch them fail, then implement (strict TDD). Do not copy rsrc's channel modules wholesale (they are CLI-coupled); extract the parsing/extraction logic and rewire I/O.
- Rate limits: pick conservative RPM per source (rsrc's own `min_interval`/caps are the guide); never hammer a source.
- `read_x_*` returns a clean error (not fabricated data) when FxTwitter is unreachable/rate-limited — mirror rsrc's honesty guarantee.
- Keep every new tool read-only; no `destructiveHint`/write semantics.

## Review gate

This plan was reviewed by Claude Code (independent second opinion). Verdict: **APPROVE WITH CHANGES** — the changes are incorporated above (no `rsrc/http.py`; typed models; SSRF on user URLs; per-source limits; attribution; `read_` prefix; ported tests). Re-review the final implementation against the 7 must-fix items before merge.
