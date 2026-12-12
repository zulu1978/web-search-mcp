# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
