"""Tests for the circuit breaker and its wiring into the flaky upstreams.

Unit tests use a fake clock to walk the closed → open → half-open → closed
transitions. Integration tests stub the HTTP layer so the real tool code runs
offline: the breaker must fail fast when open and recover after the cooldown,
while healthy answers must keep the old behavior.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp._utils.circuit_breaker import (
    CLOSED,
    HALF_OPEN,
    OPEN,
    CircuitBreaker,
    CircuitOpenError,
    get_breaker,
    reset_all,
)
from web_search_mcp.search import ddg as ddg_mod
from web_search_mcp.sources import base, monid_base
from web_search_mcp.sources import x as xmod

FIXTURES = Path(__file__).parent / "fixtures"


class _Clock:
    """A controllable monotonic clock."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _breaker(threshold: int = 3, cooldown: float = 60.0) -> tuple[CircuitBreaker, _Clock]:
    clock = _Clock()
    return CircuitBreaker(
        "test", failure_threshold=threshold, cooldown_seconds=cooldown, clock=clock
    ), clock


# ── Unit: states and transitions ──────────────────────────────────────────


def test_starts_closed_and_allows_calls() -> None:
    breaker, _ = _breaker()
    assert breaker.state == CLOSED
    breaker.acquire()  # does not raise


def test_failures_below_threshold_stay_closed() -> None:
    breaker, _ = _breaker(threshold=3)
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == CLOSED
    assert breaker.failures == 2
    breaker.acquire()


def test_success_resets_the_failure_count() -> None:
    breaker, _ = _breaker(threshold=3)
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    assert breaker.state == CLOSED
    assert breaker.failures == 0
    breaker.record_failure()
    assert breaker.state == CLOSED  # count restarted, so one failure is not enough


def test_threshold_trips_breaker_open() -> None:
    breaker, _ = _breaker(threshold=3)
    for _ in range(3):
        breaker.record_failure()
    assert breaker.state == OPEN


def test_open_breaker_fails_fast() -> None:
    breaker, clock = _breaker(threshold=1, cooldown=60.0)
    breaker.record_failure()
    with pytest.raises(CircuitOpenError) as excinfo:
        breaker.acquire()
    assert excinfo.value.retry_after == pytest.approx(60.0)
    clock.advance(59.0)
    assert breaker.state == OPEN
    with pytest.raises(CircuitOpenError):
        breaker.acquire()


def test_cooldown_moves_open_to_half_open() -> None:
    breaker, clock = _breaker(threshold=1, cooldown=60.0)
    breaker.record_failure()
    clock.advance(60.0)
    assert breaker.state == HALF_OPEN
    breaker.acquire()  # the probe call is allowed through


def test_half_open_success_closes_breaker() -> None:
    breaker, clock = _breaker(threshold=1, cooldown=60.0)
    breaker.record_failure()
    clock.advance(60.0)
    breaker.acquire()
    breaker.record_success()
    assert breaker.state == CLOSED
    assert breaker.failures == 0
    breaker.acquire()


def test_half_open_failure_reopens_with_fresh_cooldown() -> None:
    breaker, clock = _breaker(threshold=5, cooldown=60.0)
    for _ in range(5):
        breaker.record_failure()
    clock.advance(60.0)
    assert breaker.state == HALF_OPEN
    breaker.acquire()
    breaker.record_failure()  # probe failed: re-open at once, even below threshold
    assert breaker.state == OPEN
    with pytest.raises(CircuitOpenError) as excinfo:
        breaker.acquire()
    assert excinfo.value.retry_after == pytest.approx(60.0)  # full cooldown again
    clock.advance(60.0)
    assert breaker.state == HALF_OPEN


def test_reset_returns_to_fresh_closed_state() -> None:
    breaker, _ = _breaker(threshold=1)
    breaker.record_failure()
    assert breaker.state == OPEN
    breaker.reset()
    assert breaker.state == CLOSED
    assert breaker.failures == 0
    breaker.acquire()


@pytest.mark.parametrize(
    ("threshold", "cooldown"),
    [(0, 60.0), (-1, 60.0), (1, 0.0), (1, -5.0)],
)
def test_rejects_invalid_settings(threshold: int, cooldown: float) -> None:
    with pytest.raises(ValueError):
        CircuitBreaker("bad", failure_threshold=threshold, cooldown_seconds=cooldown)


# ── Unit: shared registry ─────────────────────────────────────────────────


def test_get_breaker_returns_the_same_instance_per_name() -> None:
    first = get_breaker("sample", failure_threshold=2)
    second = get_breaker("sample", failure_threshold=9)
    assert first is second
    assert first.failure_threshold == 2  # first creation wins
    assert get_breaker("other") is not first


def test_reset_all_resets_registered_breakers() -> None:
    # A unique name: the registry keeps a breaker once created, so settings only
    # apply on first use.
    breaker = get_breaker("sample-reset", failure_threshold=1)
    breaker.record_failure()
    assert breaker.state == OPEN
    reset_all()
    assert breaker.state == CLOSED


# ── Integration: FxTwitter read_x_* ───────────────────────────────────────


def _allow_public_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xmod, "validate_url", lambda url: url)


def test_fxtwitter_breaker_trips_fails_fast_and_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_public_urls(monkeypatch)
    payload = json.loads((FIXTURES / "x_fx_timeline.json").read_text())
    clock = _Clock()
    breaker = xmod._fxtwitter_breaker
    monkeypatch.setattr(breaker, "clock", clock)

    state = {"healthy": False}
    calls = {"n": 0}

    def fake_fetch(url: str, *, limiter: Any = None, timeout: float = 15.0) -> Any:
        calls["n"] += 1
        if state["healthy"]:
            return payload
        raise base.SourceError("upstream_error", "source answered HTTP 503")

    monkeypatch.setattr(base, "fetch_json", fake_fetch)

    # Three failing reads (each retried FX_TRIES times) trip the breaker.
    for _ in range(breaker.failure_threshold):
        resp = xmod.read_x_timeline("mitchellh")
        assert isinstance(resp, ErrorResponse)
        assert resp.error == "upstream_error"
    assert breaker.state == OPEN
    calls_at_trip = calls["n"]
    assert calls_at_trip == xmod.FX_TRIES * breaker.failure_threshold

    # Open: the next call fails fast without touching FxTwitter.
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"
    assert "failing fast" in resp.details
    assert calls["n"] == calls_at_trip

    # After the cooldown the breaker probes: a healthy answer closes it again.
    clock.advance(breaker.cooldown_seconds)
    assert breaker.state == HALF_OPEN
    state["healthy"] = True
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, SearchResponse)
    assert breaker.state == CLOSED
    assert calls["n"] == calls_at_trip + 1  # one probe, no retry needed


def test_fxtwitter_retries_after_cooldown_when_probe_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed half-open probe re-opens the breaker with a fresh cooldown."""
    _allow_public_urls(monkeypatch)
    clock = _Clock()
    breaker = xmod._fxtwitter_breaker
    monkeypatch.setattr(breaker, "clock", clock)

    def always_failing(url: str, *, limiter: Any = None, timeout: float = 15.0) -> Any:
        raise base.SourceError("upstream_error", "source answered HTTP 503")

    monkeypatch.setattr(base, "fetch_json", always_failing)

    for _ in range(breaker.failure_threshold):
        xmod.read_x_timeline("mitchellh")
    assert breaker.state == OPEN

    clock.advance(breaker.cooldown_seconds)
    assert breaker.state == HALF_OPEN
    resp = xmod.read_x_timeline("mitchellh")  # probe fails
    assert isinstance(resp, ErrorResponse)
    assert breaker.state == OPEN
    clock.advance(breaker.cooldown_seconds - 1.0)
    assert breaker.state == OPEN  # cooldown restarted from the failed probe


# ── Integration: Monid post_run ───────────────────────────────────────────


class _FailingMonidClient:
    def __init__(self, status_code: int | None = None) -> None:
        self.status_code = status_code
        self.posts = 0

    def post(self, url: str, *, json: dict, headers: dict) -> Any:
        self.posts += 1
        if self.status_code is None:
            raise httpx.ConnectError("boom")

        class _Resp:
            def __init__(self, code: int) -> None:
                self.status_code = code

            def json(self) -> dict:
                return {"status": "COMPLETED", "providerResponse": {"httpStatus": self.status_code}}

        return _Resp(self.status_code)


def test_monid_upstream_errors_trip_the_breaker_and_fail_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MONID_API_KEY", "test_key")
    clock = _Clock()
    breaker = monid_base._monid_breaker
    monkeypatch.setattr(breaker, "clock", clock)
    client = _FailingMonidClient(status_code=503)
    monkeypatch.setattr(monid_base, "get_json_client", lambda timeout=15.0: client)

    for _ in range(breaker.failure_threshold):
        with pytest.raises(base.SourceError) as excinfo:
            monid_base.post_run("/free/reddit/search", {"query": "x"})
        assert excinfo.value.code == "upstream_error"
    assert breaker.state == OPEN

    with pytest.raises(base.SourceError) as excinfo:
        monid_base.post_run("/free/reddit/search", {"query": "x"})
    assert "failing fast" in excinfo.value.message
    assert client.posts == breaker.failure_threshold  # no call reached Monid

    clock.advance(breaker.cooldown_seconds)
    assert breaker.state == HALF_OPEN


def test_monid_404_no_match_does_not_trip_the_breaker(monkeypatch: pytest.MonkeyPatch) -> None:
    """A documented 404 no-match is a normal answer, not an outage."""
    monkeypatch.setenv("MONID_API_KEY", "test_key")
    breaker = monid_base._monid_breaker
    client = _FailingMonidClient(status_code=404)
    monkeypatch.setattr(monid_base, "get_json_client", lambda timeout=15.0: client)

    for _ in range(breaker.failure_threshold + 2):
        with pytest.raises(base.SourceError) as excinfo:
            monid_base.post_run("/free/reddit/search", {"query": "x"})
        assert excinfo.value.code == "not_found"
    assert breaker.state == CLOSED
    assert breaker.failures == 0


def test_monid_network_error_counts_as_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONID_API_KEY", "test_key")
    breaker = monid_base._monid_breaker
    client = _FailingMonidClient(status_code=None)
    monkeypatch.setattr(monid_base, "get_json_client", lambda timeout=15.0: client)

    with pytest.raises(base.SourceError) as excinfo:
        monid_base.post_run("/free/reddit/search", {"query": "x"})
    assert excinfo.value.code == "network_error"
    assert breaker.failures == 1


# ── Integration: DuckDuckGo ───────────────────────────────────────────────


def test_ddg_breaker_trips_and_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    breaker = ddg_mod._ddg_breaker
    monkeypatch.setattr(ddg_mod.search_rate_limiter, "acquire", lambda: None)

    attempts = {"n": 0}

    class _BoomDDGS:
        def __enter__(self) -> _BoomDDGS:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def text(self, query: str, **kwargs: Any) -> list[dict]:
            attempts["n"] += 1
            raise RuntimeError("DDG broken")

        news = text

    monkeypatch.setattr(ddg_mod, "DDGS", _BoomDDGS)

    from web_search_mcp._models.requests import SearchRequest

    req = SearchRequest(query="python")
    for _ in range(breaker.failure_threshold):
        resp = ddg_mod.ddg_search(req)
        assert isinstance(resp, ErrorResponse)
    assert breaker.state == OPEN

    resp = ddg_mod.ddg_search(req)
    assert isinstance(resp, ErrorResponse)
    assert "failing fast" in resp.error
    assert attempts["n"] == breaker.failure_threshold  # no call reached DDG


def test_ddg_empty_results_count_as_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    breaker = ddg_mod._ddg_breaker
    monkeypatch.setattr(ddg_mod.search_rate_limiter, "acquire", lambda: None)

    class _EmptyDDGS:
        def __enter__(self) -> _EmptyDDGS:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def text(self, query: str, **kwargs: Any) -> list[dict]:
            return []

        news = text

    monkeypatch.setattr(ddg_mod, "DDGS", _EmptyDDGS)

    from web_search_mcp._models.requests import SearchRequest

    req = SearchRequest(query="python")
    for _ in range(breaker.failure_threshold):
        resp = ddg_mod.ddg_search(req)
        assert isinstance(resp, SearchResponse)
        assert resp.total_results == 0
    assert breaker.state == CLOSED
    assert breaker.failures == 0


# ── Integration: fetch_page per-host breaker ──────────────────────────────


def test_fetch_breaker_is_per_host() -> None:
    a = ddg_mod._host_breaker("https://a.example/page")
    b = ddg_mod._host_breaker("https://b.example/page")
    again = ddg_mod._host_breaker("https://A.example/other")
    assert a is not b
    assert a is again  # host key is case-insensitive


def test_fetch_4xx_does_not_count_as_outage() -> None:
    request = httpx.Request("GET", "https://a.example/")
    assert not ddg_mod._is_upstream_outage(
        httpx.HTTPStatusError("404", request=request, response=httpx.Response(404, request=request))
    )
    assert ddg_mod._is_upstream_outage(
        httpx.HTTPStatusError("503", request=request, response=httpx.Response(503, request=request))
    )
    assert ddg_mod._is_upstream_outage(httpx.ConnectError("boom"))


def test_fetch_host_trips_then_skips_httpx_for_exa(monkeypatch: pytest.MonkeyPatch) -> None:
    breaker = ddg_mod._host_breaker("https://flaky.example/page")
    httpx_calls = {"n": 0}

    def failing_get(url: str, timeout: int) -> httpx.Response:
        httpx_calls["n"] += 1
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(ddg_mod, "_get_with_redirects", failing_get)
    monkeypatch.setattr(ddg_mod, "exa_fetch", lambda urls, max_chars=15000: "rendered text")

    for _ in range(breaker.failure_threshold):
        content, used_exa = ddg_mod._request_with_fallback("https://flaky.example/page")
        assert content == "rendered text"
        assert used_exa is True
    assert breaker.state == OPEN

    content, used_exa = ddg_mod._request_with_fallback("https://flaky.example/page")
    assert content == "rendered text"
    assert used_exa is True
    assert httpx_calls["n"] == breaker.failure_threshold  # httpx skipped while open
