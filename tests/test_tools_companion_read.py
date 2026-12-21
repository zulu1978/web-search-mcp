"""Tests for the companion read tools registered on the server (server.py).

The tool *behavior* is covered by tests/test_sources_*.py (the underlying
source functions). Here we verify the MCP surface: count, names, read-only
annotations, and that the SSRF/usage guards are wired (exercised through the
source functions' validation, which the tools delegate to).
"""

from __future__ import annotations

import pathlib

import pytest

from web_search_mcp import server
from web_search_mcp._models.responses import ErrorResponse

SERVER_SOURCE = pathlib.Path(server.__file__)

NEW_TOOLS = [
    "read_hackernews_thread",
    "read_reddit",
    "read_linkedin_post",
    "read_linkedin_profile",
    "read_x_thread",
    "read_x_replies",
    "read_x_timeline",
    "search_appstore",
    "read_appstore",
    "search_reddit",
    "read_subreddit_posts",
    "read_reddit_user",
    "search_tiktok",
    "read_tiktok_profile",
    "read_tiktok_videos",
    "read_tiktok_video",
    "read_tiktok_comments",
    "read_tiktok_transcript",
    "search_youtube",
    "read_youtube_video",
    "read_youtube_transcript",
    "read_youtube_comments",
    "read_youtube_channel",
    "read_youtube_channel_videos",
    "read_x_post",
    "read_x_media",
    "read_x_trends",
]


def test_tool_surface_grows_to_40():
    src = SERVER_SOURCE.read_text()
    assert src.count("@mcp.tool(") == 40


@pytest.mark.asyncio
async def test_runtime_tool_registry_has_40():
    # Inspect the live FastMCP registry (not just the decorator count) so the
    # assertion fails if a tool is removed from registration but kept in source.
    tools = await server.mcp.list_tools()
    registered = {tool.name for tool in tools}
    assert len(registered) == 40
    for name in NEW_TOOLS:
        assert name in registered, f"{name} is not registered on the FastMCP server"


def test_new_tools_are_defined_on_server():
    for name in NEW_TOOLS:
        assert hasattr(server, name), f"{name} is not defined on the server module"


def test_new_tools_have_read_only_annotations():
    src = SERVER_SOURCE.read_text()
    for name in NEW_TOOLS:
        start = src.index(f"def {name}(")
        block = src[max(0, start - 400) : start]
        assert "readOnlyHint" in block and "True" in block, f"{name} lacks readOnlyHint True"
        assert "destructiveHint" in block and "False" in block, (
            f"{name} lacks destructiveHint False"
        )


def test_new_tools_use_read_prefix():
    # The read tools follow the fetch_*/read_ naming convention (search tools keep search_).
    read_tools = [t for t in NEW_TOOLS if not t.startswith("search_")]
    assert all(t.startswith("read_") for t in read_tools)


def test_read_reddit_source_rejects_ssrf_url():
    # The source function (which the server tool delegates to) refuses a blocked
    # URL before any network call — this is the SSRF guard the tool relies on.
    from web_search_mcp.sources.monid_reddit import read_reddit

    resp = read_reddit("https://127.0.0.1/r/ModSupport/comments/1641krf/x/")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_x_timeline_source_rejects_invalid_handle():
    from web_search_mcp.sources.x import read_x_timeline

    resp = read_x_timeline("home")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"
