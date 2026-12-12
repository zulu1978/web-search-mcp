"""Tests for web_search_mcp.sources.hackernews — read_hackernews_thread.

The Algolia item fetch is stubbed via ``base.fetch_json`` (no real network);
fixtures come from research-sources and represent a real Hacker News thread.
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import base, hackernews

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
STORY_ID = "50148855"
STORY_URL = f"https://news.ycombinator.com/item?id={STORY_ID}"
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")  # any surviving HTML tag


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _count_comments(node: dict) -> int:
    """Comments in the fixture tree that carry text (the ones we return)."""
    total = 0
    for child in node.get("children", []):
        if child.get("text"):
            total += 1
        total += _count_comments(child)
    return total


@pytest.fixture
def tree() -> dict:
    return _load("hn_item.json")


def _stub_fetch(monkeypatch, payload: Any) -> list[str]:
    """Point base.fetch_json at *payload*; return the list of requested URLs."""
    urls: list[str] = []

    def _fake(url: str, *, limiter=None, timeout=15.0) -> Any:
        urls.append(url)
        return payload

    monkeypatch.setattr(base, "fetch_json", _fake)
    return urls


def test_returns_search_response_with_story_first(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_ID)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results >= 1
    story = resp.results[0]
    assert story.title == tree["title"]
    assert story.url == STORY_URL


def test_accepts_full_item_url(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_URL)
    assert isinstance(resp, SearchResponse)
    assert resp.results[0].url == STORY_URL


def test_includes_comments_up_to_default_cap(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_ID)
    assert isinstance(resp, SearchResponse)
    expected = 1 + min(50, _count_comments(tree))
    assert resp.total_results == expected
    assert len(resp.results) == expected


def test_respects_max_comments(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_ID, max_comments=5)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 6
    assert len(resp.results) == 6


def test_comment_bodies_have_no_html_tags(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_ID, max_comments=50)
    assert isinstance(resp, SearchResponse)
    for result in resp.results[1:]:
        assert result.body
        assert not _TAG.search(result.body)
        assert "<p>" not in result.body
        assert "</" not in result.body


def test_comment_urls_are_discussion_links(monkeypatch, tree) -> None:
    _stub_fetch(monkeypatch, tree)
    resp = hackernews.read_hackernews_thread(STORY_ID, max_comments=10)
    assert isinstance(resp, SearchResponse)
    for result in resp.results[1:]:
        assert result.url is not None
        assert result.url.startswith("https://news.ycombinator.com/item?id=")


def test_requests_algolia_items_endpoint(monkeypatch, tree) -> None:
    urls = _stub_fetch(monkeypatch, tree)
    hackernews.read_hackernews_thread(STORY_ID)
    assert urls == [f"https://hn.algolia.com/api/v1/items/{STORY_ID}"]


def test_non_numeric_item_returns_usage(monkeypatch) -> None:
    _stub_fetch(monkeypatch, {})
    resp = hackernews.read_hackernews_thread("not-an-item")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_wrong_host_returns_usage(monkeypatch) -> None:
    _stub_fetch(monkeypatch, {})
    resp = hackernews.read_hackernews_thread("https://example.com/item?id=123")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_api_404_returns_not_found(monkeypatch) -> None:
    def _raise(url: str, *, limiter=None, timeout=15.0) -> Any:
        raise base.SourceError("not_found", "source answered HTTP 404")

    monkeypatch.setattr(base, "fetch_json", _raise)
    resp = hackernews.read_hackernews_thread("99999999")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"
