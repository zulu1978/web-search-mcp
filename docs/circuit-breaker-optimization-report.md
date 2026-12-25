# Circuit-Breaker Optimization for Flaky Upstreams

**Repo:** `web-search-mcp` (`omni-search-mcp` v1.0.1) · **Branch:** `main`
**Date:** 2026-12-25 · **Agent:** Freebuff CLI (DeepSeek V4.1 Flash Efficient)
**Status:** Implemented, tests passing, **uncommitted** — pending review

---

## 1. Goal

Optimize how the web tools handle retries and flaky upstreams by adding a
Python circuit breaker, so a sick upstream **fails fast** instead of hanging on
repeated timeouts, and **recovers automatically** after a cooldown, without
changing behavior for healthy upstreams.

## 2. What was implemented

### 2.1 The breaker (`web_search_mcp/_utils/circuit_breaker.py`)

A compact, thread-safe failure-count circuit breaker with three states:

| State       | Behavior                                                                 |
|-------------|--------------------------------------------------------------------------|
| `closed`    | Calls pass; consecutive failures counted; trips to `open` at threshold.  |
| `open`      | Fail fast — `acquire()` raises `CircuitOpenError` until cooldown passes. |
| `half-open` | After cooldown, a probe call decides: success closes, failure re-opens.  |

Key properties:

- **One logical operation records ONE outcome** — an internal retry loop
  records a single success/failure when the call ends, so retries alone never
  trip the breaker.
- **Shared per upstream**: `get_breaker("fxtwitter")` returns one breaker that
  survives across tool calls; settings frozen at first use.
- **Bounded registry** (512, evicts oldest closed) so per-host fetch breakers
  cannot grow without bound.
- Injectable `clock` for deterministic tests; `reset_all()` for test isolation.
- Lock ordering is consistent (registry → breaker), no deadlock.

### 2.2 Wiring into the flaky tools

| Tool / upstream | Breaker | Failure semantics |
|-----------------|---------|-------------------|
| **FxTwitter** (`sources/x.py`) | `fxtwitter`, threshold 3 | Keeps `FX_TRIES=3` retries for `not_found`/`upstream_error`; the whole retry sequence records **one** failure; `network_error`/`timeout` count; trips → fail fast 60s. |
| **Monid** (`sources/monid_base.py`) | `monid`, threshold 5 | Only `upstream_error`/`network_error`/`timeout` trip. **404 (documented no-match), 429, auth, config never trip.** |
| **DuckDuckGo** (`search/ddg.py`) | `duckduckgo`, threshold 5 | Trips → `search_web` falls straight to Exa. **Empty results count as healthy.** |
| **Exa** (`search/exa.py`) | `exa`, threshold 5 | Shared by search + fetch. **Missing/unusable key = config, not outage.** |
| **fetch_page** (`search/ddg.py`) | per-host `fetch:<host>`, threshold 5 | **4xx ≠ outage** (only 5xx/network). A dead site cannot block other sites; open breaker skips httpx straight to the Exa render fallback. |

## 3. Tests

- `tests/test_circuit_breaker.py` — 12 unit tests (state transitions,
  cooldown, half-open success/failure, reset, invalid settings, registry) +
  10 integration tests (per tool/upstream).
- `tests/conftest.py` — autouse fixture calls `circuit_breaker.reset_all()`
  around every test so process-wide breakers do not leak between tests.

Covered behaviors: trip / recover / half-open-success / half-open-failure-reopen,
cooldown, `fxtwitter` trip→fail-fast→recover, `fxtwitter` probe retry,
`monid` 404 no-trip, `monid` network-error counts, `ddg` empty-results healthy,
`fetch` per-host, `fetch` 4xx not outage, `fetch` host-trip→exa fallback.

## 4. Verification (independent run)

```
$ ./scripts/check.sh
ruff check        ✓
ruff format --check ✓
mypy (80 files)   ✓
pytest            672 passed in 10.58s
==> all checks passed
```

**Diff scope:** 5 files modified (+141 / −13), 3 files new. No changes to
`pyproject.toml`, `uv.lock`, `.gitignore`, or `.env` — **no dependency added**.

| File | Change |
|------|--------|
| `web_search_mcp/_utils/circuit_breaker.py` | new |
| `web_search_mcp/_utils/__init__.py` | exports breaker symbols |
| `web_search_mcp/search/ddg.py` | DDG breaker + per-host fetch breaker |
| `web_search_mcp/search/exa.py` | Exa breaker |
| `web_search_mcp/sources/monid_base.py` | Monid breaker |
| `web_search_mcp/sources/x.py` | FxTwitter breaker (retries preserved) |
| `tests/test_circuit_breaker.py` | new |
| `tests/conftest.py` | new (breaker reset fixture) |

## 5. Caveats / not covered

- **No live-upstream tests.** The breaker logic and tool paths were exercised
  with stubs only; real network behavior (FxTwitter actually tripping, Exa
  fallback under load) is unverified. A manual smoke test against live APIs is
  recommended before relying on this in production.
- **Defaults:** threshold 5 (FxTwitter 3), cooldown 60s. Tune per upstream if
  needed; settings are frozen at first `get_breaker()` call.
- **half-open concurrency:** multiple probes may pass concurrently; the first
  recorded outcome decides. Acceptable for a compact breaker.

## 6. Next steps

1. Review the diff: `git -C ~/Projects/web-search-mcp diff`
2. Optional live smoke test of a flaky path (e.g., FxTwitter read).
3. Commit on `main` with a conventional message (e.g.,
   `feat(tools): add circuit breaker for flaky upstreams`).
