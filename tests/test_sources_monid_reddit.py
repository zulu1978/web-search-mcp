"""Tests for web_search_mcp.sources.monid_reddit — the Monid Free Reddit API tools.

Covers the three tools (search_reddit, read_subreddit_posts, read_reddit_user)
against real Monid responses (fixtures), with ``get_json_client`` stubbed so no
network is touched. Every run must carry a bounded ``limit`` (the free tier caps
list calls), and a missing/invalid key is an honest error, never a fake result.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import monid_reddit as mod

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _run_envelope(output: object, http: int = 200) -> dict:
    return {"status": "COMPLETED", "output": output, "providerResponse": {"httpStatus": http}}


class _FakeResp:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeClient:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload
        self.posts: list[tuple[str, dict, dict]] = []

    def post(self, url: str, *, json: dict, headers: dict) -> _FakeResp:
        self.posts.append((url, json, headers))
        return _FakeResp(self.status_code, self._payload)


def _stub(monkeypatch: pytest.MonkeyPatch, status: int, payload: object) -> _FakeClient:
    client = _FakeClient(status, payload)
    monkeypatch.setattr(mod, "get_json_client", lambda timeout=15.0: client)
    return client


def _set_key(monkeypatch: pytest.MonkeyPatch, value: str = "monid_live_test") -> None:
    monkeypatch.setenv("MONID_API_KEY", value)


def test_search_reddit_returns_posts(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope(_load("monid_reddit_search.json")))
    resp = mod.search_reddit("claude code")
    assert isinstance(resp, SearchResponse)
    assert resp.query == "claude code"
    assert resp.total_results == 3
    first = resp.results[0]
    assert first.title
    assert first.url and first.url.startswith("https://www.reddit.com/r/")
    assert first.body
    # every run body carries a bounded limit + the sft provider + free endpoint
    _, body, headers = client.posts[0]
    assert body["provider"] == "sft"
    assert body["endpoint"] == "/free/reddit/search"
    assert 1 <= body["input"]["limit"] <= 10
    assert headers["Authorization"].startswith("Bearer ")


def test_search_reddit_empty_query_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.search_reddit("   ")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_reddit_missing_key_is_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MONID_API_KEY", raising=False)
    resp = mod.search_reddit("claude code")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "config"


def test_search_reddit_bad_key_is_auth_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(monkeypatch, 401, {"code": 401, "message": "Unauthorized"})
    resp = mod.search_reddit("claude code")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "auth_failed"


def test_read_subreddit_posts_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope(_load("monid_reddit_subreddit.json")))
    resp = mod.read_subreddit_posts("python", sort="top")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/reddit/subreddit-posts"
    assert body["input"]["subreddit"] == "python"
    assert body["input"]["sort"] == "top"
    assert 1 <= body["input"]["limit"] <= 25


def test_read_subreddit_posts_bad_sort_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.read_subreddit_posts("python", sort="controversial")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_reddit_user_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope(_load("monid_reddit_user.json")))
    resp = mod.read_reddit_user("spez")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "spez"
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/reddit/user"
    assert body["input"]["handle"] == "spez"


def test_read_reddit_user_missing_handle_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.read_reddit_user("")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_provider_not_found_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(
        monkeypatch,
        200,
        {"status": "COMPLETED", "output": None, "providerResponse": {"httpStatus": 404}},
    )
    resp = mod.search_reddit("zzz nothing")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_run_failed_is_upstream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(
        monkeypatch,
        200,
        {"status": "FAILED", "output": None, "providerResponse": {"httpStatus": 502}},
    )
    resp = mod.search_reddit("claude code")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"


def test_rate_limited_is_honest(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(monkeypatch, 429, {"code": 429, "message": "rate limited"})
    resp = mod.search_reddit("claude code")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"
