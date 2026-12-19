"""Tests for web_search_mcp.sources.reddit — read_reddit.

The Arctic Shift archive fetches are stubbed via ``base.fetch_json`` (no real
network, and nothing touches reddit.com); fixtures come from research-sources
and represent a real Reddit thread snapshot.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest

from web_search_mcp._http.client import validate_url
from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import base, reddit

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
POST_ID = "1641krf"
THREAD_URL = f"https://www.reddit.com/r/ModSupport/comments/{POST_ID}/example_post_title/"

API = "https://arctic-shift.photon-reddit.com/api"


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _stub_fetch(monkeypatch, post: Any, tree: Any) -> list[str]:
    """Point base.fetch_json at the post and comment-tree fixtures; return URLs.

    Stubbed ``validate_url`` resolves the post's hostname to a public IP so the
    tests stay offline — live DNS would fail in this sandbox.
    """
    urls: list[str] = []

    def _fake(url: str, *, limiter=None, timeout=15.0) -> Any:
        urls.append(url)
        if "/posts/ids" in url:
            return post
        if "/comments/tree" in url:
            return tree
        raise AssertionError(f"unexpected archive URL: {url}")

    monkeypatch.setattr(base, "fetch_json", _fake)
    monkeypatch.setattr(
        reddit,
        "validate_url",
        lambda url: validate_url(url, resolver=lambda host: ["93.184.216.34"]),
    )
    return urls


@pytest.fixture
def post() -> dict:
    return _load("reddit_archive_post.json")


@pytest.fixture
def tree() -> dict:
    return _load("reddit_archive_tree.json")


def test_returns_search_response_with_op_first(monkeypatch, post, tree) -> None:
    _stub_fetch(monkeypatch, post, tree)
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, SearchResponse)
    op = resp.results[0]
    assert op.title == "Example post title"
    assert op.body == "Example post text."
    assert op.url is not None
    assert POST_ID in op.url


def test_requests_archive_post_and_comment_tree(monkeypatch, post, tree) -> None:
    urls = _stub_fetch(monkeypatch, post, tree)
    reddit.read_reddit(THREAD_URL)
    assert urls == [
        f"{API}/posts/ids?ids={POST_ID}",
        f"{API}/comments/tree?link_id={POST_ID}&limit=200",
    ]


def test_includes_comments_as_items(monkeypatch, post, tree) -> None:
    _stub_fetch(monkeypatch, post, tree)
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, SearchResponse)
    # OP + every comment in the fixture tree (parent, its nested reply, and the removed one).
    assert resp.total_results == 4
    assert [r.title for r in resp.results[1:]] == ["example_parent", "example_reply", None]


def test_comment_bodies_and_permalinks(monkeypatch, post, tree) -> None:
    _stub_fetch(monkeypatch, post, tree)
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, SearchResponse)
    parent = resp.results[1]
    assert parent.body == "Example parent comment."
    assert parent.url is not None
    assert parent.url.startswith("https://www.reddit.com/r/ModSupport/comments/")
    assert "/jy5va23/" in parent.url


def test_respects_max_items(monkeypatch, post, tree) -> None:
    _stub_fetch(monkeypatch, post, tree)
    resp = reddit.read_reddit(THREAD_URL, max_items=2)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3  # OP + two comments


def test_removed_comment_shown_as_placeholder(monkeypatch, post, tree) -> None:
    _stub_fetch(monkeypatch, post, tree)
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, SearchResponse)
    assert resp.results[3].body == "[removed]"


def test_missing_post_returns_not_found(monkeypatch) -> None:
    _stub_fetch(monkeypatch, {"data": []}, {"data": []})
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_empty_comment_tree_returns_op_only(monkeypatch, post) -> None:
    _stub_fetch(monkeypatch, post, {"data": []})
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].body == "Example post text."


def test_rate_limited_archive_returns_rate_limited(monkeypatch) -> None:
    def _raise(url: str, *, limiter=None, timeout=15.0) -> Any:
        raise base.SourceError("rate_limited", "Arctic Shift rate limit (HTTP 429)")

    monkeypatch.setattr(base, "fetch_json", _raise)
    monkeypatch.setattr(
        reddit,
        "validate_url",
        lambda url: validate_url(url, resolver=lambda host: ["93.184.216.34"]),
    )
    resp = reddit.read_reddit(THREAD_URL)
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"


def test_ssrf_blocked_url_returns_usage(monkeypatch) -> None:
    _stub_fetch(monkeypatch, {}, {})
    resp = reddit.read_reddit("https://127.0.0.1/r/ModSupport/comments/1641krf/x/")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


@pytest.mark.parametrize(
    "url",
    [
        "not-a-url",
        "https://example.com/r/ModSupport/comments/1641krf/x/",
        "https://www.reddit.com/r/ModSupport/",
    ],
)
def test_invalid_url_returns_usage(monkeypatch, url) -> None:
    _stub_fetch(monkeypatch, {}, {})
    resp = reddit.read_reddit(url)
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"
