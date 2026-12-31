"""Tests for web_search_mcp.sources.base — the shared rate-limited I/O and error taxonomy."""

from __future__ import annotations

import httpx
import pytest

from web_search_mcp.sources import base


class _FakeClient:
    """A stand-in for the target's httpx client: returns a canned response or raises."""

    def __init__(self, status=200, body=None, raise_exc=None):
        self.status = status
        self.body = body if body is not None else b'{"ok": true}'
        self.raise_exc = raise_exc
        self.calls = 0

    def get(self, url):
        self.calls += 1
        if self.raise_exc:
            raise self.raise_exc
        return httpx.Response(self.status, content=self.body, request=httpx.Request("GET", url))


class _FakeLimiter:
    def __init__(self):
        self.acquires = 0

    def acquire(self):
        self.acquires += 1


def test_fetch_json_returns_parsed_data(monkeypatch):
    client = _FakeClient(status=200, body=b'{"ok": true}')
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    result = base.fetch_json("https://api.example.com/x")
    assert result == {"ok": True}
    assert client.calls == 1


def test_fetch_json_acquires_limiter_before_request(monkeypatch):
    client = _FakeClient(status=200)
    limiter = _FakeLimiter()
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    base.fetch_json("https://api.example.com/x", limiter=limiter)
    assert limiter.acquires == 1


def test_fetch_json_429_raises_rate_limited(monkeypatch):
    client = _FakeClient(status=429, body=b"rate limited")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "rate_limited"


def test_fetch_json_401_raises_auth_failed(monkeypatch):
    client = _FakeClient(status=401, body=b"unauthorized")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "auth_failed"


def test_fetch_json_404_raises_not_found(monkeypatch):
    client = _FakeClient(status=404, body=b"missing")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "not_found"


def test_fetch_json_403_raises_blocked(monkeypatch):
    client = _FakeClient(status=403, body=b"forbidden")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "blocked"


def test_fetch_json_html_in_place_of_data_raises_blocked(monkeypatch):
    client = _FakeClient(status=200, body=b"<html>login wall</html>")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "blocked"


def test_fetch_json_network_error_raises_network_error(monkeypatch):
    client = _FakeClient(raise_exc=httpx.ConnectError("connection refused"))
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "network_error"


def test_fetch_json_invalid_json_raises_upstream_error(monkeypatch):
    client = _FakeClient(status=200, body=b"not json")
    monkeypatch.setattr(base, "get_json_client", lambda timeout=15.0: client)
    with pytest.raises(base.SourceError) as exc:
        base.fetch_json("https://api.example.com/x")
    assert exc.value.code == "upstream_error"


def test_source_error_rejects_unknown_code():
    with pytest.raises(ValueError):
        base.SourceError("bogus_code", "message")


def test_to_error_response_maps_source_error():
    err = base.SourceError("not_found", "no such item")
    resp = base.to_error_response(err)
    assert resp.error == "not_found"
    assert resp.details == "no such item"


def test_to_error_response_falls_back_to_upstream_error():
    resp = base.to_error_response(RuntimeError("boom"))
    assert resp.error == "upstream_error"


def test_item_to_result_maps_fields():
    item = {
        "id": "1",
        "url": "https://x.com/a/status/1",
        "title": None,
        "author": "alice",
        "text": "hello",
        "source": "x",
        "published_at": "2026-01-01T00:00:00Z",
    }
    result = base.item_to_result(item)
    assert result.title == "alice"
    assert result.url == "https://x.com/a/status/1"
    assert result.body == "hello"
    assert result.date == "2026-01-01T00:00:00Z"


def test_items_response_counts_and_filters():
    items = [
        {"url": "https://x.com/a/status/1", "author": "a", "text": "t1"},
        {"url": None, "author": "b", "text": "t2"},  # no url — still kept (has text)
    ]
    resp = base.items_response(items, "query")
    assert resp.query == "query"
    assert resp.total_results == 2
    assert len(resp.results) == 2
