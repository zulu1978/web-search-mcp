"""Tests for web_search_mcp.sources.monid_youtube — the Monid Free YouTube API tools.

Covers the six tools (search_youtube, read_youtube_video, read_youtube_transcript,
read_youtube_comments, read_youtube_channel, read_youtube_channel_videos) against
real Monid-shaped responses, with ``monid_base.get_json_client`` stubbed so no
network is touched. Every list run must carry a bounded ``limit`` (the free tier
caps list calls), and a missing/invalid key is an honest error, never a fake result.
"""

from __future__ import annotations

from typing import Any

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import monid_base as base_mod
from web_search_mcp.sources import monid_youtube as mod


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
    "id": "jNQXAC9IVRw",
    "url": "https://youtu.be/jNQXAC9IVRw",
    "title": "Me at the zoo",
    "text": "The first video on YouTube",
    "channel": {"id": "UC1", "name": "zoo", "handle": "@zoo"},
    "views": 100,
    "likes": 5,
    "comments": 2,
    "durationSeconds": 19,
    "postedAt": "2005-04-24T00:00:00Z",
    "thumbnailUrl": "https://example.com/thumb.jpg",
}


def test_search_youtube_returns_videos(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope({"videos": [_VIDEO]}))
    resp = mod.search_youtube("deno 2 release")
    assert isinstance(resp, SearchResponse)
    assert resp.query == "deno 2 release"
    assert resp.total_results == 1
    first = resp.results[0]
    assert first.title == "Me at the zoo"
    assert first.url and first.url.startswith("https://youtu.be/")
    assert first.body
    _, body, headers = client.posts[0]
    assert body["provider"] == "sft"
    assert body["endpoint"] == "/free/youtube/search"
    assert 1 <= body["input"]["limit"] <= 10
    assert headers["Authorization"].startswith("Bearer ")


def test_search_youtube_empty_query_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.search_youtube("   ")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_youtube_missing_key_is_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MONID_API_KEY", raising=False)
    resp = mod.search_youtube("x")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "config"


def test_read_youtube_video_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope(_VIDEO))
    resp = mod.read_youtube_video("jNQXAC9IVRw")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].url == _VIDEO["url"]
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/youtube/video"
    assert body["input"]["video"] == "jNQXAC9IVRw"


def test_read_youtube_transcript_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "videoId": "jNQXAC9IVRw",
                "language": "en",
                "text": "Full transcript",
                "segments": [{"startMs": 0, "durationMs": 1000, "text": "Hello"}],
            }
        ),
    )
    resp = mod.read_youtube_transcript("jNQXAC9IVRw", language="en")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert "Full transcript" in (resp.results[0].body or "")
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/youtube/transcript"
    assert body["input"]["language"] == "en"


def test_read_youtube_transcript_bad_language_is_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    resp = mod.read_youtube_transcript("jNQXAC9IVRw", language="english")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_youtube_comments_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "comments": [
                    {
                        "id": "c1",
                        "author": "u1",
                        "text": "Great",
                        "likes": 2,
                        "replies": 0,
                        "postedAt": "2026-12-01T00:00:00Z",
                    }
                ]
            }
        ),
    )
    resp = mod.read_youtube_comments("jNQXAC9IVRw")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "u1"
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/youtube/comments"
    assert 1 <= body["input"]["limit"] <= 20


def test_read_youtube_channel_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(
        monkeypatch,
        200,
        _run_envelope(
            {
                "handle": "@mkbhd",
                "displayName": "MKBHD",
                "bio": "Tech",
                "followers": 1000000,
                "posts": 500,
                "verified": True,
                "avatarUrl": "https://example.com/a.jpg",
                "url": "https://youtube.com/@mkbhd",
                "channelId": "UC1",
            }
        ),
    )
    resp = mod.read_youtube_channel("@mkbhd")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "MKBHD"
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/youtube/channel"
    assert body["input"]["channel"] == "@mkbhd"


def test_read_youtube_channel_videos_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    client = _stub(monkeypatch, 200, _run_envelope({"videos": [_VIDEO]}))
    resp = mod.read_youtube_channel_videos("@mkbhd")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    _, body, _ = client.posts[0]
    assert body["endpoint"] == "/free/youtube/channel-videos"
    assert 1 <= body["input"]["limit"] <= 10


def test_provider_not_found_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(
        monkeypatch,
        200,
        {"status": "COMPLETED", "output": None, "providerResponse": {"httpStatus": 404}},
    )
    resp = mod.search_youtube("zzz nothing")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_rate_limited_is_honest(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_key(monkeypatch)
    _stub(monkeypatch, 429, {"code": 429, "message": "rate limited"})
    resp = mod.search_youtube("x")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"
