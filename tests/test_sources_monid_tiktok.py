"""Tests for web_search_mcp.sources.monid_tiktok — the Monid Free TikTok API tools.

Covers the six tools (search_tiktok, read_tiktok_profile, read_tiktok_videos,
read_tiktok_video, read_tiktok_comments, read_tiktok_transcript) against real
Monid-shaped responses, with ``monid_base.get_json_client`` stubbed so no
network is touched. Every run must carry a bounded ``limit`` (the free tier
caps list calls), and a missing/invalid key is an honest error, never a fake
result.
"""

from __future__ import annotations

from typing import Any

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import monid_base as base_mod
from web_search_mcp.sources import monid_tiktok as mod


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
    monkeypatch.setattr(base_mod, "get_json_client", lambda timeout=15.0: client)
    return client


def _set_key(monkeypatch: pytest.MonkeyPatch, value: str = "monid_live_test") -> None:
    monkeypatch.setenv("MONID_API_KEY", value)


_VIDEO: dict[str, Any] = {
    "id": "7665075736742530317",
    "url": "https://www.tiktok.com/@nasa/video/7665075736742530317",
    "author": {"handle": "nasa", "displayName": "NASA"},
    "text": "Look at this amazing footage from the ISS",
    "likes": 100,
    "comments": 5,
    "shares": 2,
    "views": 1000,
    "durationSeconds": 15,
    "postedAt": "2026-12-01T00:00:00Z",
    "thumbnailUrl": "https://example.com/thumb.jpg",
}


def test_search_tiktok_returns_videos(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope({"videos": [_VIDEO]}))
    resp = mod.search_tiktok("space telescope")
    assert isinstance(resp, SearchResponse)
    assert resp.query == "space telescope"
    assert resp.total_results == 1
    first = resp.results[0]
    assert first.title
    assert first.url and first.url.startswith("https://www.tiktok.com/")
    assert first.body
    _, body, headers = client.posts[0]
    assert body["provider"] == "sft"
    assert body["endpoint"] == "/free/tiktok/search"
    assert 1 <= body["input"]["limit"] <= 20
    assert headers["Authorization"].startswith("Bearer ")


def test_search_tiktok_passes_sort_and_window(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope({"videos": []}))
    mod.search_tiktok("claude", sort_by="most-liked", posted_within="this-month")
    _, body, _ = client.posts[0]
    assert body["input"]["sortBy"] == "most-liked"
    assert body["input"]["postedWithin"] == "this-month"


def test_search_tiktok_empty_query_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.search_tiktok("   ")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_tiktok_bad_sort_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.search_tiktok("x", sort_by="oldest")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_tiktok_bad_window_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.search_tiktok("x", posted_within="last-year")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_tiktok_missing_key_is_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MONID_API_KEY", raising=False)
    resp = mod.search_tiktok("x")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "config"


def test_search_tiktok_bad_key_is_auth_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(monkeypatch, 401, {"code": 401, "message": "Unauthorized"})
    resp = mod.search_tiktok("x")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "auth_failed"


def test_read_tiktok_profile_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "handle": "nasa",
                "displayName": "NASA",
                "bio": "Exploration",
                "followers": 1000,
                "following": 10,
                "posts": 5,
                "likes": 10000,
                "verified": True,
                "private": False,
                "avatarUrl": "https://example.com/a.jpg",
                "url": "https://www.tiktok.com/@nasa",
            }
        ),
    )
    resp = mod.read_tiktok_profile("nasa")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "NASA"
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/tiktok/profile"
    assert body["input"]["handle"] == "nasa"


def test_read_tiktok_videos_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope({"videos": [_VIDEO]}))
    resp = mod.read_tiktok_videos("nasa")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/tiktok/videos"
    assert 1 <= body["input"]["limit"] <= 10


def test_read_tiktok_video_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope(_VIDEO))
    resp = mod.read_tiktok_video(_VIDEO["url"])
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].url == _VIDEO["url"]
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/tiktok/video"
    assert body["input"]["video"] == _VIDEO["url"]


def test_read_tiktok_video_missing_input_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.read_tiktok_video("")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_tiktok_comments_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "comments": [
                    {
                        "id": "c1",
                        "author": "user1",
                        "text": "Nice",
                        "likes": 3,
                        "replies": 1,
                        "postedAt": "2026-12-01T00:00:00Z",
                    }
                ]
            }
        ),
    )
    resp = mod.read_tiktok_comments(_VIDEO["url"])
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "user1"
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/tiktok/comments"
    assert 1 <= body["input"]["limit"] <= 20


def test_read_tiktok_transcript_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "videoId": "7665075736742530317",
                "text": "Full caption transcript",
                "segments": [{"startMs": 0, "durationMs": 1000, "text": "Hello"}],
            }
        ),
    )
    resp = mod.read_tiktok_transcript(_VIDEO["url"])
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert "Full caption transcript" in (resp.results[0].body or "")
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/tiktok/transcript"


def test_provider_not_found_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(
        monkeypatch,
        200,
        {"status": "COMPLETED", "output": None, "providerResponse": {"httpStatus": 404}},
    )
    resp = mod.search_tiktok("zzz nothing")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_rate_limited_is_honest(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(monkeypatch, 429, {"code": 429, "message": "rate limited"})
    resp = mod.search_tiktok("x")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"
