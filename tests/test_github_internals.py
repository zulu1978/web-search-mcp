"""Offline unit tests for GitHub issue/PR rendering internals."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from web_search_mcp.social import github
from web_search_mcp.social.github import (
    _render_header,
    _render_reactions_bar,
    _sum_reactions,
    format_comments_markdown,
    parse_github_url,
    render_issue_markdown,
)


def _capture_search_query(monkeypatch: pytest.MonkeyPatch, topic: str) -> str:
    """Run search_github with a stubbed API and return the sent ``q`` value."""
    seen: dict[str, str] = {}

    def fake_fetch(url: str, token: str | None = None, timeout: int = 15) -> dict[str, Any]:
        seen["q"] = parse_qs(urlparse(url).query)["q"][0]
        return {"items": []}

    monkeypatch.setattr(github, "_fetch_json", fake_fetch)
    monkeypatch.setattr(github, "_resolve_token", lambda token: "test-token")
    github.search_github(topic, depth="quick")
    return seen["q"]


class TestSearchGithubQuery:
    """The GitHub query keeps in:title for one word and relaxes it for more."""

    def test_single_word_uses_in_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert _capture_search_query(monkeypatch, "nornir") == "nornir in:title"

    def test_multi_word_drops_in_title(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert (
            _capture_search_query(monkeypatch, "network automation nornir")
            == "network automation nornir"
        )


class TestParseGithubUrl:
    """Test GitHub URL parsing."""

    def test_valid_issue_url(self) -> None:
        owner, repo, num, kind = parse_github_url("https://github.com/owner/repo/issues/42")
        assert (num, kind) == (42, "issue")

    def test_valid_pr_url(self) -> None:
        owner, repo, num, kind = parse_github_url("https://github.com/owner/repo/pull/7")
        assert (num, kind) == (7, "pr")

    def test_www_subdomain_accepted(self) -> None:
        owner, repo, num, kind = parse_github_url("https://www.github.com/owner/repo/issues/1")
        assert kind == "issue"

    def test_unsupported_host_raises(self) -> None:
        from pytest import raises

        with raises(ValueError, match="Unsupported GitHub host"):
            parse_github_url("https://gitlab.com/owner/repo/issues/1")

    def test_missing_host_raises(self) -> None:
        from pytest import raises

        with raises(ValueError, match="missing"):
            parse_github_url("https:///issues/1")

    def test_non_matching_path_raises(self) -> None:
        from pytest import raises

        with raises(ValueError, match="not a recognized"):
            parse_github_url("https://github.com/owner/repo/wiki")


class TestSumReactions:
    """Test _sum_reactions aggregation."""

    def test_none_input_returns_empty(self) -> None:
        assert _sum_reactions(None) == {}

    def test_empty_list_returns_empty(self) -> None:
        assert _sum_reactions([]) == {}

    def test_aggregates_counts(self) -> None:
        groups = [
            {"content": "THUMBS_UP", "users": {"totalCount": 3}},
            {"content": "HEART", "users": {"totalCount": 2}},
            {"content": "THUMBS_UP", "users": {"totalCount": 1}},
        ]
        result = _sum_reactions(groups)
        assert result == {"THUMBS_UP": 4, "HEART": 2}

    def test_skips_non_dict_entries(self) -> None:
        groups: list[Any] = [{"content": "LAUGH", "users": {"totalCount": 5}}, "not a dict"]
        result = _sum_reactions(groups)
        assert result == {"LAUGH": 5}

    def test_skips_zero_counts(self) -> None:
        groups = [{"content": "ROCKET", "users": {"totalCount": 0}}]
        assert _sum_reactions(groups) == {}

    def test_handles_invalid_count_as_zero(self) -> None:
        groups = [{"content": "EYES", "users": {"totalCount": "bad"}}]
        result = _sum_reactions(groups)
        assert result == {}  # count=0 is skipped


class TestRenderReactionsBar:
    """Test _render_reactions_bar formatting."""

    def test_empty_counts_returns_empty_string(self) -> None:
        assert _render_reactions_bar({}) == ""

    def test_single_reaction(self) -> None:
        result = _render_reactions_bar({"THUMBS_UP": 3})
        assert "👍 3" in result

    def test_multiple_reactions_joined_with_pipe(self) -> None:
        result = _render_reactions_bar({"THUMBS_UP": 2, "HEART": 5})
        parts = result.split(" | ")
        assert len(parts) == 2

    def test_unknown_emoji_returns_empty(self) -> None:
        result = _render_reactions_bar({"UNKNOWN_FLAG": 1})
        assert result == ""


class TestRenderHeader:
    """Test _render_header output."""

    def test_issue_kind(self) -> None:
        data = {"title": "Bug fix", "url": "https://gh.io/1", "state": "open"}
        lines = _render_header(data, "issue")
        assert "# Issue" in lines
        assert "Bug fix" in lines[1]

    def test_pr_kind(self) -> None:
        data = {"title": "Feature", "url": "https://gh.io/2", "state": "open"}
        lines = _render_header(data, "pr")
        assert "# Pull Request" in lines

    def test_merged_state_emoji(self) -> None:
        data = {"title": "Merged", "url": "u", "state": "merged"}
        lines = _render_header(data, "issue")
        assert "merged" in lines[1]

    def test_closed_state_emoji(self) -> None:
        data = {"title": "Closed", "url": "u", "state": "closed"}
        lines = _render_header(data, "issue")
        assert "closed" in lines[1]

    def test_author_from_dict(self) -> None:
        data = {
            "title": "T",
            "url": "u",
            "state": "open",
            "author": {"login": "alice"},
        }
        lines = _render_header(data, "issue")
        assert "@alice" in lines[1]

    def test_missing_author_empty(self) -> None:
        data = {"title": "T", "url": "u", "state": "open"}
        lines = _render_header(data, "issue")
        assert "Author: @" in lines[1]

    def test_title_defaults_to_untitled(self) -> None:
        data = {"url": "u", "state": "open"}
        lines = _render_header(data, "issue")
        assert "Untitled" in lines[1]


class TestFormatCommentsMarkdown:
    """Test format_comments_markdown over REST-shaped comment dicts."""

    def test_no_comments_shows_placeholder(self) -> None:
        result = format_comments_markdown([], "https://gh.io/1")
        assert "https://gh.io/1" in result
        assert "_No comments._" in result

    def test_renders_author_date_score(self) -> None:
        comments = [
            {
                "author": "alice",
                "date": "2024-01-01",
                "score": 5,
                "excerpt": "Hello",
                "url": "https://gh.io/c/1",
            }
        ]
        result = format_comments_markdown(comments, "https://gh.io/1")
        assert "## Comment 1" in result
        assert "@alice" in result
        assert "2024-01-01" in result
        assert "👍 5" in result
        assert "Hello" in result
        assert "[permalink](https://gh.io/c/1)" in result

    def test_comments_numbered_in_order(self) -> None:
        comments = [
            {"author": "a", "score": 2, "excerpt": "first", "url": "u1"},
            {"author": "b", "score": 1, "excerpt": "second", "url": "u2"},
        ]
        result = format_comments_markdown(comments, "u")
        assert result.index("## Comment 1") < result.index("## Comment 2")
        assert result.index("first") < result.index("second")

    def test_missing_fields_omit_meta(self) -> None:
        comments = [{"excerpt": "bare"}]
        result = format_comments_markdown(comments, "u")
        assert "bare" in result
        assert "Author:" not in result
        assert "Date:" not in result
        assert "permalink" not in result


class TestRenderIssueMarkdown:
    """Test render_issue_markdown end-to-end with dict fixtures."""

    def test_minimal_issue(self) -> None:
        data = {"title": "Bug", "url": "https://gh.io/1", "state": "open", "body": "Steps: 1"}
        result = render_issue_markdown(data, "issue")
        assert "# Issue" in result
        assert "Bug" in result
        assert "Steps: 1" in result

    def test_pr_with_reactions(self) -> None:
        data = {
            "title": "Fix #42",
            "url": "https://gh.io/2",
            "state": "merged",
            "body": "This PR fixes the bug.",
            "reactionGroups": [{"content": "HOORAY", "users": {"totalCount": 3}}],
        }
        result = render_issue_markdown(data, "pr")
        assert "# Pull Request" in result
        assert "🎉 3" in result

    def test_no_comments_section(self) -> None:
        data = {"title": "T", "url": "u", "state": "open"}
        result = render_issue_markdown(data)
        assert "# Comments" not in result
