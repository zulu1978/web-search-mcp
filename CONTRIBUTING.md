# Contributing to web-search-mcp

Thank you for contributing to **web-search-mcp** (PyPI: `omni-search-mcp`). This guide documents the development workflow, conventions, and release process so your contribution lands cleanly.

> **Source of truth:** the repo itself. Read `CLAUDE.md` for the coding-agent view, `README.md` for the user-facing feature surface, and `docs/` for design notes. If this file and the code disagree, the code wins.

---

## Prerequisites

| Tool   | Version      | Why                                                            |
|--------|--------------|----------------------------------------------------------------|
| Python | `>=3.11`     | `requires-python` in `pyproject.toml`                           |
| uv     | latest       | Package manager, lockfile, dev environment                      |
| Node.js | `>=22`      | Only for the vendored Bird CLI search backend (`search_x`)      |
| Git    | any          | Branch + MR workflow (see [Branching](#branching-and-merge-requests)) |

`uv` is the only package manager used in this repo. Do not add a second one (no `pip`/`poetry`/`pipenv` files).

---

## Local setup

```bash
git clone git@gitlab.com:sydasif/web-search-mcp.git
cd web-search-mcp
uv sync                      # installs the package + dev group (mypy, pytest, ruff)
```

`uv sync` installs both the project and the `dev` dependency group defined in `pyproject.toml`'s `[dependency-groups]`. Use `uv sync --frozen` when you want to reproduce the exact lockfile (this is what CI does).

To exercise a tool **live**, run the server from the repo:

```bash
uv run omnisearch            # starts the FastMCP server on stdio
```

`omnisearch` and `omni-search-mcp` are both registered as console scripts pointing at `web_search_mcp.server:main`.

---

## Verification gate

Run the **same gate CI runs** — `scripts/check.sh`:

```bash
./scripts/check.sh
```

This runs, in order:

1. `uv sync --frozen`
2. `uv run ruff check .`
3. `uv run ruff format --check .`
4. `uv run mypy .`
5. `uv run pytest --ignore=tests/test_e2e_tools.py` (offline by default)

The gate is **offline by default**: the end-to-end network tests (`tests/test_e2e_tools.py`) are excluded. To include them (slower, needs network + keys):

```bash
SEARCH_MCP_CHECK_ONLINE=1 ./scripts/check.sh
```

You can run any single gate directly:

```bash
uv run pytest -q                       # unit tests only (offline)
uv run pytest tests/test_sources_x.py  # one file
uv run ruff check .                    # lint (must print "All checks passed!")
uv run ruff format --check .           # format check
uv run mypy .                          # type check (must print "no issues found")
```

**All four must pass before you open an MR.** CI runs `check.sh` on every MR and on `main`.

---

## Code style

Style is enforced by **Ruff** (configured in `pyproject.toml`):

- `line-length = 100`
- Rule set: `E`, `W`, `F`, `I`, `B`, `UP`, `SIM` (pycodestyle errors/warnings, pyflakes, isort, bugbear, pyupgrade, simplify)
- Ignored globally: `S603`, `S607`, `S310`, `S314` (subprocess/security rules that don't apply to this codebase's controlled use)
- Per-file ignores:
  - `tests/*.py`: `S101` (assert in tests), `E501` (long lines in fixtures are fine)
  - `web_search_mcp/social/x.py`: `S310`, `S603`
  - `web_search_mcp/social/github.py`: `S310`, `S603`, `S607`

Rules of thumb:

- Run `uv run ruff check .` and `uv run ruff format --check .` before every commit.
- **Do not reformat unrelated files.** `ruff format --check .` may flag files you did not touch — check `git status --short` first; a pre-existing deviation is not your regression. Format only your own files (`uv run ruff format <yours>`).
- Type hints and `from __future__ import annotations` are the norm. `mypy` must stay clean.
- Every outbound HTTP call goes through `web_search_mcp/_http/client.py` (SSRF `validate_url`) and the shared `web_search_mcp/_utils/rate_limiter.py`. **Never add a second HTTP stack.**

---

## Testing

Tests live in `tests/` and are **offline by default** — they stub `base.fetch_json` / the HTTP client and use real fixtures from `tests/fixtures/`.

- `tests/test_sources_x.py` — the FxTwitter `read_x_*` tools (retry on 404/5xx/timeout, parsing).
- `tests/test_x.py` — the `search_x` backend (Xquik / Bird CLI selection, tweet parsing, `XERR` error surfacing).
- `tests/test_tools_wikipedia.py` — the `search_wikipedia` default 12,000-char cap.
- `tests/test_e2e_tools.py` — **live** end-to-end suite; only runs with `SEARCH_MCP_CHECK_ONLINE=1` and needs credentials/network. It covers the original search tools — add live coverage here when you add a new `read_*`/`search_*` tool.

**When you add or change a tool, add a regression test.** Prefer a stateful stub over a mock: assert both the happy path and the failure path (`not_found`, `upstream_error`, `usage`, `rate_limited`). Never fabricate data in a fixture — seed it from a real upstream response so the fixture reflects the actual contract.

---

## Architecture (what to touch when adding a tool)

The server is a FastMCP registry in `server.py`; implementations are split by concern. **`@mcp.tool` registration happens only in `server.py`** — implementations are imported lazily via `_lazy_import`.

| Directory         | Holds                                                                 |
|-------------------|-----------------------------------------------------------------------|
| `search/`         | Web search backends (DDG, Exa)                                         |
| `social/`         | Social search backends (`x`, `github`, `hackernews`, `linkedin`, ...)  |
| `sources/`        | Read/companion sources (`x.py` FxTwitter, `monid_*`, `reddit`, ...)    |
| `tools/`          | Misc tools (polymarket, digg, techmeme, ...)                           |
| `_http/`          | Shared HTTP + SSRF (`client.py` → `validate_url`, `get_json_client`)   |
| `_utils/`         | `rate_limiter.py`, `circuit_breaker.py`, `formatting.py`               |
| `_models/`        | Typed responses (`SearchResponse`, `PageResponse`, `ErrorResponse`)    |
| `_config/`        | `limits.py` (depth tiers), `settings.py`                               |

### Adding a source/tool

1. Add the logic in the right directory (`search/`, `social/`, `sources/`, or `tools/`) — **not** in `server.py`.
2. Return the server's typed models (`SearchResponse` / `PageResponse` / `ErrorResponse`) — not ad-hoc dicts.
3. Reuse `_http/client.py` (SSRF `validate_url` + `get_json_client`) and the shared `RateLimiter`. Wire a per-source circuit breaker for flaky upstreams (`_utils/circuit_breaker.py`, `get_breaker("name", ...)`).
4. Register the `@mcp.tool` in `server.py` only; import the implementation lazily.
5. Add a markdown formatter if the tool renders markdown (`format_<tool>_markdown`), and expose it at module level so `server.py` can lazy-import it.
6. Add a depth-tier cap in `_config/limits.py` if the tool takes a `depth`/`max_items` argument.

### FastMCP 4.2 response-shape rule

`structured_content` **must be a `dict` or `None`** (FastMCP 4.2 requirement). Route any non-dict value through the shared `_structured_dict(...)` helper in `server.py` (wraps lists as `{"results": [...]}`, strings as `{"content": "..."}`). A tool returning a raw list/string as `structured_content` will fail at the MCP boundary — never set it raw.

### Upstream resilience

- **FxTwitter** (`api.fxtwitter.com/2`) intermittently answers 404 for a valid post and can 500 on `/profile/{handle}/statuses` for minutes (that endpoint has also hung for 28–48s before a 404/500). The `read_x_*` tools retry `not_found`/`upstream_error`/`network_error`/`timeout` up to 3 times (`FX_TRIES`, backoff `0.25 * (attempt + 1)`s) and fail fast on `rate_limited`/`blocked`/`usage`. A lasting 404/500 is an outage, not an empty result.
- **GitHub Search** — `search_github` adds `in:title` only to single-word queries; multi-word queries search all fields. Results sort by reactions.
- **Wikipedia** — `search_wikipedia` caps default output at 12,000 chars via `WIKIPEDIA_MAX_CHARS` (env override still wins).
- **Monid** `/v1/run` answers HTTP 404 as its documented no-match signal → map to `not_found`, **not** `upstream_error`. `/v1/inspect` is the ground truth for an endpoint's input schema.
- **Circuit breaker** (`_utils/circuit_breaker.py`): per-source, threshold (FxTwitter 3, Monid 5), 60s cooldown, half-open probe. Only sustained 5xx/network failures trip it; 4xx/404/429/auth/config errors never do.

---

## Commit conventions

Use **Conventional Commits** in this repo:

```
<type>(<scope>): <subject>

feat(tools): add circuit breaker for flaky upstreams
fix(x): retry FxTwitter transient 404/5xx in X read tools
docs: add mcprush badge to README
release: v1.1.0
ci: mirror main and tags to the GitHub mirror via deploy key
refactor(server): dedupe error returns
```

Types: `feat`, `fix`, `docs`, `chore`, `refactor`, `perf`, `ci`, `release`. Keep the subject imperative and under ~72 chars. Do not mix unrelated changes in one commit.

---

## Branching and merge requests

**`main` is protected — direct push is rejected** (`push_access_levels` = "No one"). The established path is branch + MR + merge:

```bash
git checkout -b feat/my-change
# ... work, commit ...
git push -u origin feat/my-change
```

Open the MR via the **raw API** (`glab`'s `mr create` is flaky on this repo):

```bash
glab api --method POST projects/sydasif%2Fweb-search-mcp/merge_requests \
  -f source_branch=feat/my-change -f target_branch=main \
  -f title="feat: my change" -f description="... what and why ..." \
  -f remove_source_branch=false
```

- A CI pipeline runs on the MR (`check` job → `scripts/check.sh`, offline, excludes `test_e2e_tools.py`).
- **Merge is blocked while CI runs** (`detailed_merge_status: ci_still_running` → the merge endpoint 405s). Wait for the pipeline to succeed, then merge:
  ```bash
  glab api --method PUT projects/sydasif%2Fweb-search-mcp/merge_requests/<iid>/merge \
    -f squash=false -f should_remove_source_branch=false
  ```
- GitLab creates a **merge commit** on `main` (not a fast-forward). Sync local `main` after merging:
  ```bash
  git fetch && git merge --ff-only origin/main
  ```
- Pause ~60s between destructive API steps (GitLab rate-limits bursts; `burst 0` observed).

---

## Release process

> Do this only if you are a maintainer with release intent. See `CHANGELOG.md` for the current version.

1. **All gates pass** — `./scripts/check.sh` (offline).
2. **Bump the version in all five files** — `pyproject.toml` (`version = "X"`), `web_search_mcp/__init__.py` (`__version__`), `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and `uv.lock` (the editable package entry is `name = "web-search-mcp"` — hyphenated). Alternatively bump `pyproject.toml` and run `uv sync` to regenerate the lock's version line.
3. **Add a `## [X] - YYYY-MM-DD` entry to `CHANGELOG.md`** (Keep a Changelog + SemVer). Anchor the patch on the exact `## [X]` line **plus** the following `### Added`/`### Changed` line, and reproduce that `###` line in the replacement — a loose patch silently deletes the section header.
4. **Check `git status --short`** before staging to catch pre-existing uncommitted changes (e.g. a stale `uv.lock` bump).
5. Commit and tag, then push the branch and open the MR (see above). **Pushing the tag alone ships the release** — the `build` + `release` CI jobs are `only: tags`, so the PyPI publish runs even if the MR is still open. Tags are not protected, so `git push origin vX` works independently.
6. **Update the MCP servers** to vX (Claude Code plugin, Hermes OmniSearch, omp plugin) and reconcile the README + bundled plugin skills (`skills/research`, `skills/debug`, `skills/review-plan`) with the actual tool surface.

### Version-bump gotchas

- Locate the `uv.lock` version by the exact `name = "web-search-mcp"` block — a bare grep for the old version can match a dependency first (e.g. `caio-0.12.10` contains `0.12.1`).
- `uv run uvx --refresh` can bump the lockfile version as a side effect — check `git status --short` before committing.

---

## Documentation consistency

The README and the bundled plugin skills can lag the registered tool surface. **Ground truth is the code** — AST-count `@mcp.tool(` in `server.py` (40 tools as of v1.1.0), not the README's "N tools" claim.

- Keep the README env-var table and the tool-count claim in sync with `server.py`.
- **Verify any badge/embed URL live before committing** — `curl -s -o /dev/null -w '%{http_code}' -L '<url>'` must return 200 (and `image/svg+xml` for a shields/mcprush badge). A dead badge renders as a broken image in both the GitLab README and the GitHub mirror.
- Design docs live in `docs/`; keep them updated when you change the architecture.

---

## Security

See `SECURITY.md`. In short:

- **Do not commit credentials.** API keys (Xquik, Monid, Exa), `AUTH_TOKEN`/`CT0` session cookies, and `.env` files are never committed. Load keys from the environment.
- **Every outbound URL is SSRF-checked** via `validate_url` in `_http/client.py` — never bypass it.
- Report a vulnerability privately (see `SECURITY.md` for contacts) rather than in a public issue.

---

## Attribution and licensing

This repo is MIT-licensed. It vendors or derives code from third parties — keep the attribution headers and `THIRD_PARTY_LICENSES.md` intact:

- **research-sources** (MIT) — https://github.com/SamuelZ12/research-sources — base of the FxTwitter reader and several sources.
- **@steipete/bird** v0.8.0 (MIT, Peter Steinberger) — vendored `bird-search.mjs` subset used by `search_x`.

No code is taken from the `last30days` skill ([mvanhorn/last30days-skill](https://github.com/mvanhorn/last30days-skill), MIT) — the bundled `research` skill's workflow is *inspired by* its pattern, credited in `skills/research/SKILL.md`, not derived from it.

When porting from research-sources (`rsrc`), keep the MIT attribution header, update `THIRD_PARTY_LICENSES.md`, and return the server's typed models — never the rsrc envelope dicts.

---

## When to ask before changing something

- **`CLAUDE.md` is protected** — edits require explicit user approval (the patch tool opens an approval prompt and refuses if unapproved). Do not bypass it via `terminal`/`execute_code`. Update `README.md` / `CHANGELOG.md` / `docs/*.md` instead and flag `CLAUDE.md` as needing a follow-up.
- **Do not hand-edit** `.venv/`, `vendor/` output, `dist/`, `*.egg-info/` (all gitignored build artifacts).
- **Confirm before any change beyond the literal request** — especially dependencies, config, or unrelated services.

---

*Last updated: 2026-12-27 — repo v1.1.0.*
