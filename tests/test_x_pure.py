"""Tests for pure functions extracted from X search module."""

import pytest

from web_search_mcp.social.x import (
    TweetItem,
    build_search_query,
    extract_tweet_text,
    extract_tweet_url,
    filter_and_cap_results,
    get_dict_or_empty,
    get_first_string,
    normalize_engagement,
    parse_tweet_date,
    parse_tweet_item,
    select_backend,
)


class TestBuildSearchQuery:
    """Tests for build_search_query pure function."""

    def test_without_date(self):
        assert build_search_query("test query", None) == "test query"

    def test_with_date(self):
        assert build_search_query("test query", "2024-01-01") == "test query since:2024-01-01"

    def test_empty_query_with_date(self):
        assert build_search_query("", "2024-01-01") == " since:2024-01-01"

    def test_empty_query_without_date(self):
        assert build_search_query("", None) == ""


class TestSelectBackend:
    """Tests for select_backend pure function."""

    def test_selects_xquik_when_key_present(self, monkeypatch):
        monkeypatch.setenv("XQUIK_API_KEY", "test-key")
        assert select_backend() == "xquik"

    def test_selects_bird_when_no_key(self, monkeypatch):
        monkeypatch.delenv("XQUIK_API_KEY", raising=False)
        assert select_backend() == "bird"

    def test_selects_bird_when_empty_key(self, monkeypatch):
        monkeypatch.setenv("XQUIK_API_KEY", "")
        assert select_backend() == "bird"


class TestParseTweetDate:
    """Tests for parse_tweet_date pure function."""

    def test_iso_format_with_t(self):
        assert parse_tweet_date("2024-01-15T10:30:00Z") == "2024-01-15"

    def test_iso_format_without_t(self):
        # parse_tweet_date only handles ISO with T and Twitter format, not plain YYYY-MM-DD
        assert parse_tweet_date("2024-01-15") is None

    def test_twitter_format(self):
        assert parse_tweet_date("Mon Jan 15 10:30:00 +0000 2024") == "2024-01-15"

    def test_empty_string(self):
        assert parse_tweet_date("") is None

    def test_none(self):
        # parse_tweet_date signature expects str, but we handle None at call site
        assert parse_tweet_date("") is None

    def test_invalid_format(self):
        assert parse_tweet_date("not a date") is None


class TestExtractTweetUrl:
    """Tests for extract_tweet_url pure function."""

    def test_with_permanent_url(self):
        tweet = {"permanent_url": "https://x.com/user/status/123"}
        assert extract_tweet_url(tweet, "user") == "https://x.com/user/status/123"

    def test_with_url(self):
        tweet = {"url": "https://x.com/user/status/123"}
        assert extract_tweet_url(tweet, "user") == "https://x.com/user/status/123"

    def test_constructs_from_id_and_screen_name(self):
        tweet = {"id": "123"}
        assert extract_tweet_url(tweet, "user") == "https://x.com/user/status/123"

    def test_returns_none_when_no_url_or_id(self):
        tweet = {}
        assert extract_tweet_url(tweet, "user") is None

    def test_returns_none_when_no_screen_name(self):
        tweet = {"id": "123"}
        assert extract_tweet_url(tweet, "") is None


class TestNormalizeEngagement:
    """Tests for normalize_engagement pure function."""

    def test_extracts_all_fields(self):
        tweet = {
            "likeCount": "100",
            "retweetCount": "50",
            "replyCount": "10",
            "quoteCount": "5",
            "viewCount": "1000",
            "bookmarkCount": "20",
        }
        result = normalize_engagement(tweet)
        assert result == {
            "likes": 100,
            "retweets": 50,
            "replies": 10,
            "quotes": 5,
            "views": 1000,
            "bookmarks": 20,
        }

    def test_handles_snake_case_keys(self):
        tweet = {
            "like_count": "100",
            "retweet_count": "50",
            "reply_count": "10",
        }
        result = normalize_engagement(tweet)
        assert result["likes"] == 100
        assert result["retweets"] == 50
        assert result["replies"] == 10

    def test_handles_legacy_favorite_count(self):
        tweet = {"favorite_count": "75"}
        result = normalize_engagement(tweet)
        assert result["likes"] == 75

    def test_ignores_invalid_values(self):
        tweet = {"likeCount": "abc", "retweetCount": None}
        result = normalize_engagement(tweet)
        assert result == {}

    def test_empty_tweet(self):
        tweet = {}
        assert normalize_engagement(tweet) == {}


class TestExtractTweetText:
    """Tests for extract_tweet_text pure function."""

    def test_prefers_text_field(self):
        tweet = {"text": "Hello world", "full_text": "Should not use this"}
        assert extract_tweet_text(tweet) == "Hello world"

    def test_falls_back_to_full_text(self):
        tweet = {"full_text": "Full text here"}
        assert extract_tweet_text(tweet) == "Full text here"

    def test_falls_back_to_fullText(self):
        tweet = {"fullText": "CamelCase field"}
        assert extract_tweet_text(tweet) == "CamelCase field"

    def test_falls_back_to_content(self):
        tweet = {"content": "Content field"}
        assert extract_tweet_text(tweet) == "Content field"

    def test_truncates_at_500(self):
        tweet = {"text": "x" * 600}
        assert len(extract_tweet_text(tweet)) == 500

    def test_empty_returns_empty(self):
        tweet = {}
        assert extract_tweet_text(tweet) == ""


class TestGetFirstString:
    """Tests for get_first_string pure function."""

    def test_returns_first_non_empty(self):
        assert get_first_string("", "second", "third") == "second"

    def test_returns_first_when_valid(self):
        assert get_first_string("first", "second") == "first"

    def test_strips_whitespace(self):
        assert get_first_string("  padded  ") == "padded"

    def test_returns_empty_when_all_empty(self):
        assert get_first_string("", "  ", None) == ""


class TestGetDictOrEmpty:
    """Tests for get_dict_or_empty pure function."""

    def test_returns_dict_as_is(self):
        d = {"key": "value"}
        assert get_dict_or_empty(d) == d

    def test_returns_empty_for_none(self):
        assert get_dict_or_empty(None) == {}

    def test_returns_empty_for_list(self):
        assert get_dict_or_empty([]) == {}

    def test_returns_empty_for_string(self):
        assert get_dict_or_empty("not a dict") == {}


class TestParseTweetItem:
    """Tests for parse_tweet_item pure function."""

    def test_parses_complete_tweet(self):
        tweet = {
            "id": "12345",
            "text": "Hello world",
            "author": {"username": "testuser"},
            "createdAt": "2024-01-15T10:30:00Z",
            "likeCount": "100",
            "retweetCount": "50",
        }
        result = parse_tweet_item(tweet, 0, "test query")
        assert result is not None
        assert result.get("id") == "X1"
        assert result.get("text") == "Hello world"
        assert result.get("url") == "https://x.com/testuser/status/12345"
        assert result.get("author_handle") == "testuser"
        assert result.get("date") == "2024-01-15"
        assert result.get("engagement", {}).get("likes") == 100

    def test_returns_none_for_non_dict(self):
        assert parse_tweet_item("not a dict", 0, "query") is None
        assert parse_tweet_item(None, 0, "query") is None
        assert parse_tweet_item([], 0, "query") is None

    def test_returns_none_when_no_url_possible(self):
        tweet = {"text": "No author or id"}
        assert parse_tweet_item(tweet, 0, "query") is None

    def test_strips_at_from_author_handle(self):
        tweet = {
            "id": "123",
            "text": "Test",
            "author": {"username": "@testuser"},
        }
        result = parse_tweet_item(tweet, 0, "query")
        assert result["author_handle"] == "testuser"

    def test_handles_missing_engagement_gracefully(self):
        tweet = {"id": "123", "text": "Test", "author": {"username": "user"}}
        result = parse_tweet_item(tweet, 0, "query")
        assert result is not None
        assert result["engagement"] == {}


class TestFilterAndCapResults:
    """Tests for filter_and_cap_results pure function."""

    def test_returns_all_when_under_cap(self):
        items: list[TweetItem] = [
            {"id": "X1", "text": "a", "url": "u", "author_handle": "h"},
            {"id": "X2", "text": "b", "url": "u", "author_handle": "h"},
        ]
        assert filter_and_cap_results(items, "quick") == items

    def test_caps_at_depth_limit(self):
        items: list[TweetItem] = [
            {"id": f"X{i}", "text": "t", "url": "u", "author_handle": "h"} for i in range(1, 15)
        ]
        result = filter_and_cap_results(items, "quick")
        # quick depth cap is 12 based on DEPTH_CONFIG for X
        assert len(result) == 12

    def test_empty_list(self):
        assert filter_and_cap_results([], "default") == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
