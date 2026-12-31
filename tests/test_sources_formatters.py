"""Regression tests: every sources tool exposes its markdown formatter.

``server.py`` calls ``format_<tool>_markdown(result)`` on a ``SearchResponse``
for each companion read/search tool. These tests pin that contract so a
missing or renamed formatter (the v0.12.x regression, where the formatters
were referenced but never defined) fails loudly here instead of at runtime.
"""

from __future__ import annotations

import importlib

import pytest

from web_search_mcp._models.responses import SearchResponse, SearchResult
from web_search_mcp._utils.formatting import format_search_response_markdown

# (module, formatter name, expected platform label in the rendered markdown)
CONTRACT = [
    ("web_search_mcp.sources.x", "format_x_thread_markdown", "X"),
    ("web_search_mcp.sources.x", "format_x_replies_markdown", "X"),
    ("web_search_mcp.sources.x", "format_x_timeline_markdown", "X"),
    ("web_search_mcp.sources.x", "format_x_post_markdown", "X"),
    ("web_search_mcp.sources.x", "format_x_trends_markdown", "X"),
    ("web_search_mcp.sources.x", "format_x_media_markdown", "X"),
    ("web_search_mcp.sources.hackernews", "format_hackernews_thread_markdown", "Hacker News"),
    ("web_search_mcp.sources.appstore", "format_appstore_search_markdown", "App Store"),
    ("web_search_mcp.sources.appstore", "format_appstore_read_markdown", "App Store"),
    ("web_search_mcp.sources.monid_reddit", "format_reddit_search_markdown", "Reddit"),
    ("web_search_mcp.sources.monid_reddit", "format_subreddit_posts_markdown", "Reddit"),
    ("web_search_mcp.sources.monid_reddit", "format_reddit_user_markdown", "Reddit"),
    ("web_search_mcp.sources.monid_reddit", "format_reddit_thread_markdown", "Reddit"),
    ("web_search_mcp.sources.reddit", "format_reddit_thread_markdown", "Reddit"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_search_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_profile_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_videos_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_video_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_comments_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_tiktok", "format_tiktok_transcript_markdown", "TikTok"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_search_markdown", "YouTube"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_video_markdown", "YouTube"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_transcript_markdown", "YouTube"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_comments_markdown", "YouTube"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_channel_markdown", "YouTube"),
    ("web_search_mcp.sources.monid_youtube", "format_youtube_channel_videos_markdown", "YouTube"),
]


def _sample_response(query: str = "free LLM API", n: int = 2) -> SearchResponse:
    results = [
        SearchResult(
            title=f"Result {i}",
            href=f"https://example.com/{i}",
            url=f"https://example.com/{i}",
            body="A short body." * (i + 1),
        )
        for i in range(1, n + 1)
    ]
    return SearchResponse(query=query, search_type="text", total_results=n, results=results)


@pytest.mark.parametrize("module,formatter,platform", CONTRACT)
def test_formatter_exists_and_renders(module: str, formatter: str, platform: str) -> None:
    """The formatter exists in the module and renders a SearchResponse."""
    mod = importlib.import_module(module)
    fn = getattr(mod, formatter)
    md = fn(_sample_response())
    assert platform in md
    assert "1. **" in md
    assert "free LLM API" in md


@pytest.mark.parametrize("module,formatter", [(m, f) for m, f, _ in CONTRACT])
def test_formatter_empty_results(module: str, formatter: str) -> None:
    """An empty SearchResponse renders the no-results message, not a traceback."""
    mod = importlib.import_module(module)
    fn = getattr(mod, formatter)
    md = fn(SearchResponse(query="q", search_type="text", total_results=0, results=[]))
    assert md.startswith("No ")


def test_shared_helper_truncates_long_body() -> None:
    """The shared helper truncates a long body to body_limit with an ellipsis."""
    long_body = "x" * 500
    resp = SearchResponse(
        query="q",
        search_type="text",
        total_results=1,
        results=[
            SearchResult(title="T", href="https://e.com/1", url="https://e.com/1", body=long_body)
        ],
    )
    md = format_search_response_markdown(resp, "Platform", "items", body_limit=200)
    assert "..." in md
    assert "x" * 200 in md


def test_shared_helper_renders_date() -> None:
    """A result date is shown under the body."""
    resp = SearchResponse(
        query="q",
        search_type="text",
        total_results=1,
        results=[
            SearchResult(
                title="T",
                href="https://e.com/1",
                url="https://e.com/1",
                body="body",
                date="2026-11-04T00:06:00Z",
            )
        ],
    )
    md = format_search_response_markdown(resp, "Platform", "items")
    assert "2026-11-04T00:06:00Z" in md


def test_shared_helper_handles_missing_title_and_url() -> None:
    """A result with no title or url still renders (falls back to 'Untitled')."""
    resp = SearchResponse(
        query="q",
        search_type="text",
        total_results=1,
        results=[SearchResult(title=None, href=None, url=None, body="only a body")],
    )
    md = format_search_response_markdown(resp, "Platform", "items")
    assert "Untitled" in md
    assert "only a body" in md
