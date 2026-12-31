"""Offline tests for the Wikipedia search tool's output cap."""

from __future__ import annotations

import pytest

from web_search_mcp.tools import wikipedia


def test_top_article_is_capped_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WIKIPEDIA_MAX_CHARS", raising=False)
    monkeypatch.setattr(
        wikipedia,
        "_search_wikipedia",
        lambda query, max_results=5: [
            {
                "title": "Long article",
                "pageid": 1,
                "snippet": "",
                "wordcount": 6000,
                "url": "https://en.wikipedia.org/wiki/Long_article",
                "timestamp": "",
            }
        ],
    )
    monkeypatch.setattr(wikipedia, "_fetch_page_extract", lambda title: "word " * 6000)

    result = wikipedia.wikipedia_search_tool("long article")

    assert isinstance(result, str)
    assert result.rstrip().endswith("_Truncated._")
    assert len(result) < 13000
