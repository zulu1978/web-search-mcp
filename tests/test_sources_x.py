"""Tests for web_search_mcp.sources.x — the FxTwitter companion read tools.

Covers the pure parsing (status object → canonical item, URL/handle
normalization) and the three read functions (thread, replies, timeline)
against real FxTwitter fixtures, with ``base.fetch_json`` stubbed so no
network is touched. An invalid argument is an ``ErrorResponse`` with
``error == "usage"``; an upstream refusal is an honest ``ErrorResponse``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import base
from web_search_mcp.sources import x as xmod

FIXTURES = Path(__file__).parent / "fixtures"
FX_API = "https://api.fxtwitter.com/2"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class _Stub:
    """Canned ``base.fetch_json``: returns a payload dict or raises a SourceError."""

    def __init__(self, payload: object):
        self.payload = payload
        self.urls: list[str] = []

    def __call__(self, url: str, *, limiter=None, timeout: float = 15.0) -> object:
        self.urls.append(url)
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def _stub_json(monkeypatch: pytest.MonkeyPatch, fixture: str) -> _Stub:
    stub = _Stub(_load(fixture))
    monkeypatch.setattr(base, "fetch_json", stub)
    return stub


def _stub_error(monkeypatch: pytest.MonkeyPatch, code: str, message: str) -> _Stub:
    stub = _Stub(base.SourceError(code, message))
    monkeypatch.setattr(base, "fetch_json", stub)
    return stub


def _allow_public_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xmod, "validate_url", lambda url: url)


def _block_all_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(url: str) -> str:
        raise ValueError(f"URL resolves to a blocked address range: {url}")

    monkeypatch.setattr(xmod, "validate_url", blocked)


# ── Pure parsing ──────────────────────────────────────────────────────────


def test_parse_id_accepts_status_url() -> None:
    assert (
        xmod.parse_id("https://x.com/spermracing/status/1917421753820930420")
        == "1917421753820930420"
    )


def test_parse_id_accepts_web_status_url() -> None:
    assert xmod.parse_id("https://x.com/i/web/status/12345") == "12345"


def test_parse_id_rejects_non_url() -> None:
    assert xmod.parse_id("not a post url") is None


def test_parse_handle_normalizes_bare_at_and_url() -> None:
    assert xmod.parse_handle("mitchellh") == "mitchellh"
    assert xmod.parse_handle("@mitchellh") == "mitchellh"
    assert xmod.parse_handle("https://x.com/mitchellh") == "mitchellh"


def test_parse_handle_rejects_non_account() -> None:
    assert xmod.parse_handle("home") is None
    assert xmod.parse_handle("https://x.com/home") is None


def test_status_item_maps_canonical_fields() -> None:
    status = _load("x_fx_status.json")["status"]
    item = xmod._status_item(status)
    assert item["id"] == "2117770299454177696"
    assert item["url"] == "https://x.com/bkdgiffug/status/2117770299454177696"
    assert item["author"] == "bkdgiffug"
    assert item["text"].startswith("AI 一开新对话就失忆")
    assert item["published_at"] == "2026-11-04T00:06:00Z"
    assert item["engagement"] == {
        "likes": 9,
        "reposts": 3,
        "replies": 14,
        "quotes": 0,
        "views": 1140,
    }
    assert item["source"] == "fxtwitter"


def test_status_item_tolerates_missing_fields() -> None:
    item = xmod._status_item({})
    assert item["id"] is None
    assert item["url"] is None
    assert item["author"] is None
    assert item["text"] is None
    assert item["published_at"] is None
    assert item["engagement"] == {
        "likes": None,
        "reposts": None,
        "replies": None,
        "quotes": None,
        "views": None,
    }


# ── read_x_thread ─────────────────────────────────────────────────────────


def test_read_x_thread_returns_thread_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    stub = _stub_json(monkeypatch, "x_fx_thread_series.json")
    resp = xmod.read_x_thread("https://x.com/spermracing/status/1917421753820930420")
    assert stub.urls == [f"{FX_API}/thread/1917421753820930420"]
    assert isinstance(resp, SearchResponse)
    assert resp.query == "https://x.com/spermracing/status/1917421753820930420"
    assert resp.total_results == 6
    assert resp.results[0].url == "https://x.com/spermracing/status/1917421746086633833"
    assert resp.results[0].title == "spermracing"
    assert resp.results[0].body is not None
    assert resp.results[0].body.startswith("How Sperm Racing Works (1/6)")
    assert resp.results[-1].url == "https://x.com/spermracing/status/1917421758036242715"


def test_read_x_thread_single_post(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_json(monkeypatch, "x_fx_thread_single.json")
    resp = xmod.read_x_thread("https://x.com/gilad/status/2039011345199403174")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].url == "https://x.com/gilad/status/2039011345199403174"
    assert resp.results[0].title == "gilad"


def test_read_x_thread_own_only_excludes_ancestor(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_json(monkeypatch, "x_fx_thread_reply.json")
    resp = xmod.read_x_thread("https://x.com/advprop/status/2102487830349992400")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].url == "https://x.com/advprop/status/2102487830349992400"
    assert resp.results[0].title == "advprop"


def test_read_x_thread_respects_max_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_json(monkeypatch, "x_fx_thread_series.json")
    resp = xmod.read_x_thread("https://x.com/spermracing/status/1917421753820930420", max_items=2)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 2
    assert resp.results[0].url == "https://x.com/spermracing/status/1917421746086633833"
    assert resp.results[1].url == "https://x.com/spermracing/status/1917421748179591468"


def test_read_x_thread_invalid_url_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    resp = xmod.read_x_thread("https://example.com/not-a-status")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_thread_blocked_url_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _block_all_urls(monkeypatch)
    resp = xmod.read_x_thread("https://x.com/spermracing/status/1917421753820930420")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_thread_fetch_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_error(monkeypatch, "not_found", "source answered HTTP 404")
    resp = xmod.read_x_thread("https://x.com/spermracing/status/1917421753820930420")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_read_x_thread_missing_thread_code_404(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_json(monkeypatch, "x_fx_thread_missing.json")
    resp = xmod.read_x_thread("https://x.com/spermracing/status/1917421753820930420")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


# ── read_x_replies ────────────────────────────────────────────────────────


def test_read_x_replies_returns_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    stub = _stub_json(monkeypatch, "x_fx_conversation.json")
    resp = xmod.read_x_replies("https://x.com/bkdgiffug/status/2117770299454177696")
    assert stub.urls == [f"{FX_API}/conversation/2117770299454177696"]
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 14
    assert resp.results[0].url == "https://x.com/_xuvyn/status/2117821068237062474"
    assert resp.results[0].title == "_xuvyn"


def test_read_x_replies_respects_max_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_json(monkeypatch, "x_fx_conversation.json")
    resp = xmod.read_x_replies("https://x.com/bkdgiffug/status/2117770299454177696", max_items=3)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3


def test_read_x_replies_invalid_url_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    resp = xmod.read_x_replies("not a url")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_replies_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_error(monkeypatch, "rate_limited", "source rate limit (HTTP 429)")
    resp = xmod.read_x_replies("https://x.com/bkdgiffug/status/2117770299454177696")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"


# ── read_x_timeline ───────────────────────────────────────────────────────


def test_read_x_timeline_bare_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _stub_json(monkeypatch, "x_fx_timeline.json")
    resp = xmod.read_x_timeline("mitchellh")
    assert stub.urls == [f"{FX_API}/profile/mitchellh/statuses?count=30"]
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 4
    assert resp.results[0].url == "https://x.com/mitchellh/status/2123516770812387809"
    assert resp.results[0].title == "mitchellh"


def test_read_x_timeline_profile_url_normalizes_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    stub = _stub_json(monkeypatch, "x_fx_timeline.json")
    resp = xmod.read_x_timeline("https://x.com/mitchellh")
    assert isinstance(resp, SearchResponse)
    assert stub.urls == [f"{FX_API}/profile/mitchellh/statuses?count=30"]
    assert resp.total_results == 4


def test_read_x_timeline_respects_max_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_json(monkeypatch, "x_fx_timeline.json")
    resp = xmod.read_x_timeline("mitchellh", max_items=2)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 2


def test_read_x_timeline_invalid_handle_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = xmod.read_x_timeline("home")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_timeline_fetch_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_error(monkeypatch, "network_error", "network error")
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "network_error"


def test_read_x_timeline_retries_transient_404(monkeypatch: pytest.MonkeyPatch) -> None:
    """FxTwitter intermittently 404s valid requests; the read retries, then succeeds."""
    _allow_public_urls(monkeypatch)
    payload = _load("x_fx_timeline.json")
    calls = {"n": 0}

    class _Flaky:
        def __call__(self, url: str, *, limiter=None, timeout: float = 15.0) -> object:
            calls["n"] += 1
            if calls["n"] == 1:
                raise base.SourceError("not_found", "source answered HTTP 404")
            return payload

    monkeypatch.setattr(base, "fetch_json", _Flaky())
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 4
    assert calls["n"] == 2  # 404 retried once, then success


def test_read_x_timeline_retries_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transient FxTwitter timeout is retried and can still succeed."""
    _allow_public_urls(monkeypatch)
    monkeypatch.setattr(xmod.time, "sleep", lambda _s: None)
    payload = _load("x_fx_timeline.json")
    calls = {"n": 0}

    class _Flaky:
        def __call__(self, url: str, *, limiter=None, timeout: float = 15.0) -> object:
            calls["n"] += 1
            if calls["n"] == 1:
                raise base.SourceError("timeout", "source timed out")
            return payload

    monkeypatch.setattr(base, "fetch_json", _Flaky())
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 4
    assert calls["n"] == 2  # timeout retried once, then success


def test_read_x_timeline_permanent_timeout_reports_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_public_urls(monkeypatch)
    monkeypatch.setattr(xmod.time, "sleep", lambda _s: None)
    stub = _stub_error(monkeypatch, "timeout", "source timed out")
    resp = xmod.read_x_timeline("mitchellh")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "timeout"
    assert len(stub.urls) == xmod.FX_TRIES


def test_read_x_timeline_permanent_404_reports_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """A lasting 404 (all FX_TRIES exhausted) is still reported honestly as not_found."""
    _allow_public_urls(monkeypatch)
    stub = _stub_error(monkeypatch, "not_found", "source answered HTTP 404")
    resp = xmod.read_x_timeline("ghost")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"
    assert len(stub.urls) == xmod.FX_TRIES  # retried FX_TRIES times, then gave up


# ── read_x_post ─────────────────────────────────────────────────────────────


def test_read_x_post_returns_single_post(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    stub = _stub_json(monkeypatch, "x_fx_status.json")
    resp = xmod.read_x_post("https://x.com/bkdgiffug/status/2117770299454177696")
    assert stub.urls == [f"{FX_API}/status/2117770299454177696"]
    assert isinstance(resp, SearchResponse)
    assert resp.query == "https://x.com/bkdgiffug/status/2117770299454177696"
    assert resp.total_results == 1
    assert resp.results[0].url == "https://x.com/bkdgiffug/status/2117770299454177696"
    assert resp.results[0].title == "bkdgiffug"
    assert (resp.results[0].body or "").startswith("AI 一开新对话就失忆")


def test_read_x_post_invalid_url_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    resp = xmod.read_x_post("https://example.com/not-a-status")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_post_not_found_maps_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_error(monkeypatch, "not_found", "source answered HTTP 404")
    resp = xmod.read_x_post("https://x.com/ghost/status/0000000000000000001")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_read_x_post_upstream_error_maps_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_error(monkeypatch, "upstream_error", "FxTwitter answered code 500 for post")
    resp = xmod.read_x_post("https://x.com/bkdgiffug/status/2117770299454177696")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"


# ── read_x_media ────────────────────────────────────────────────────────────


def test_read_x_media_returns_account_media_posts(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _stub_json(monkeypatch, "x_fx_media.json")
    resp = xmod.read_x_media("mitchellh")
    assert stub.urls == [f"{FX_API}/profile/mitchellh/media?count=30"]
    assert isinstance(resp, SearchResponse)
    assert resp.query == "mitchellh"
    # The "other" post is filtered by owner; only mitchellh's post remains.
    assert resp.total_results == 1
    assert resp.results[0].url == "https://x.com/mitchellh/status/2123516770812387809"
    assert resp.results[0].title == "mitchellh"


def test_read_x_media_profile_url_normalizes_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    stub = _stub_json(monkeypatch, "x_fx_media.json")
    resp = xmod.read_x_media("https://x.com/mitchellh")
    assert isinstance(resp, SearchResponse)
    assert stub.urls == [f"{FX_API}/profile/mitchellh/media?count=30"]
    assert resp.total_results == 1


def test_read_x_media_respects_max_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_json(monkeypatch, "x_fx_media.json")
    resp = xmod.read_x_media("mitchellh", max_items=0)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 0


def test_read_x_media_invalid_handle_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = xmod.read_x_media("home")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_media_uses_longer_fxtwitter_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """FxTwitter can take 7-16s; reads pass FX_TIMEOUT above the 15s default."""
    timeouts: list[float] = []

    def fake(url: str, *, limiter=None, timeout: float = 15.0) -> object:
        timeouts.append(timeout)
        return _load("x_fx_media.json")

    monkeypatch.setattr(base, "fetch_json", fake)
    resp = xmod.read_x_media("mitchellh")
    assert isinstance(resp, SearchResponse)
    assert timeouts == [xmod.FX_TIMEOUT]
    assert xmod.FX_TIMEOUT > 15.0


def test_read_x_media_not_found_maps_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    _allow_public_urls(monkeypatch)
    _stub_error(monkeypatch, "not_found", "source answered HTTP 404")
    resp = xmod.read_x_media("ghost")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


# ── read_x_trends ───────────────────────────────────────────────────────────


def test_read_x_trends_returns_trending_topics(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _stub_json(monkeypatch, "x_fx_trends.json")
    resp = xmod.read_x_trends(count=3)
    assert stub.urls == [f"{FX_API}/trends?count=3"]
    assert isinstance(resp, SearchResponse)
    assert resp.query == "trends?count=3"
    assert resp.total_results == 3
    assert resp.results[0].title == "#OpenSource"
    assert resp.results[0].body == "Trending in United States"
    assert resp.results[0].engagement == {"rank": 1}
    assert resp.results[1].title == "AI Agents"
    assert resp.results[1].engagement == {"rank": 2}
    assert resp.results[2].title == "#TechTuesday"


def test_read_x_trends_default_count(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_json(monkeypatch, "x_fx_trends.json")
    resp = xmod.read_x_trends()
    assert isinstance(resp, SearchResponse)
    assert resp.query == "trends?count=20"


def test_read_x_trends_count_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _stub_json(monkeypatch, "x_fx_trends.json")
    xmod.read_x_trends(count=0)
    assert stub.urls[-1] == f"{FX_API}/trends?count=1"
    xmod.read_x_trends(count=999)
    assert stub.urls[-1] == f"{FX_API}/trends?count=50"


def test_read_x_trends_empty_is_valid_empty_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty trends list is a valid empty result, not an error (retried first)."""
    monkeypatch.setattr(xmod.time, "sleep", lambda _s: None)
    stub = _stub_json(monkeypatch, "x_fx_trends_empty.json")
    resp = xmod.read_x_trends()
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 0
    assert resp.results == []
    assert len(stub.urls) == xmod.FX_TRIES


def test_read_x_trends_retries_empty_answer_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FxTwitter can answer 200 with an empty trends array; retry and return trends."""
    monkeypatch.setattr(xmod.time, "sleep", lambda _s: None)
    full = _load("x_fx_trends.json")
    empty = _load("x_fx_trends_empty.json")
    calls = {"n": 0}

    def fake(url: str, *, limiter=None, timeout: float = 15.0) -> dict:
        calls["n"] += 1
        return full if calls["n"] == 2 else empty

    monkeypatch.setattr(base, "fetch_json", fake)
    resp = xmod.read_x_trends(count=3)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3
    assert calls["n"] == 2


def test_read_x_trends_code_404_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_json(monkeypatch, "x_fx_thread_missing.json")  # {"code": 404}
    resp = xmod.read_x_trends()
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_read_x_trends_no_trends_key_is_upstream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _NoTrends:
        def __call__(self, url: str, *, limiter=None, timeout: float = 15.0) -> dict:
            return {"code": 200, "timeline_type": "trending"}

    monkeypatch.setattr(base, "fetch_json", _NoTrends())
    resp = xmod.read_x_trends()
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"
