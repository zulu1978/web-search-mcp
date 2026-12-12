"""Tests for web_search_mcp.sources.linkedin — the public post/profile reader.

Adapted from research-sources (MIT). ``base.fetch_text`` is stubbed to return
canned fixtures (no network) and ``validate_url`` is stubbed for happy paths so
DNS is never consulted. A login wall, a missing page, or a wrong post is an
``ErrorResponse`` — never a fabricated result.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from web_search_mcp._models.responses import ErrorResponse, PageResponse
from web_search_mcp.sources import base, linkedin

FIX = Path(__file__).parent / "fixtures"

POST_URL = "https://www.linkedin.com/posts/pika-labs_pika-blog-activity-7204256477832753153-1shK"
FORUM_URL = (
    "https://www.linkedin.com/posts/author-1_inexact-title-activity-7508928597705904128-zzzz/"
)
SCRIPT_ACTIVITY_URL = "https://www.linkedin.com/posts/pika-raises-80m-so-anyone-can-make-video-activity-7204256477832753153-doEs"
SCRIPT_SHARE_URL = "https://www.linkedin.com/feed/update/urn:li:share:7204256477245489152/"
VIDEO_ALIAS_URL = (
    "https://ca.linkedin.com/posts/our-recent-segment-on-cnbc-covers-all-things-ugcPost-7442323735535202304-YPvZ/"
    "?trk=example"
)
PROFILE_URL = "https://www.linkedin.com/in/alex-example-12345/?trk=example"


def _html(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def _install(
    monkeypatch, body: str = "", exc: Exception | None = None, *, patch_validate: bool = True
):
    """Stub ``base.fetch_text`` (records the requested URL) and, by default, ``validate_url``."""
    calls: list[str] = []

    def fake_fetch(url, *, limiter=None, timeout=20.0):
        calls.append(url)
        if exc is not None:
            raise exc
        return body

    monkeypatch.setattr(base, "fetch_text", fake_fetch)
    if patch_validate:
        monkeypatch.setattr(linkedin, "validate_url", lambda url, **_: url)
    return calls


# ── Posts ────────────────────────────────────────────────────────────────────


def test_read_post_parses_public_post(monkeypatch):
    calls = _install(monkeypatch, _html("linkedin_post.html"))
    result = linkedin.read_linkedin_post(POST_URL)
    assert isinstance(result, PageResponse)
    assert len(calls) == 1  # one request, no cookies
    assert calls[0] == "https://www.linkedin.com/feed/update/urn:li:activity:7204256477832753153/"
    assert (
        result.url
        == "https://www.linkedin.com/posts/pika-labs_pika-blog-activity-7204256477832753153-1shK/"
    )
    assert result.metadata["author"] == "Pika"
    assert result.metadata["kind"] == "post"
    assert result.metadata["post_type"] == "SocialMediaPosting"
    assert result.metadata["published_at"] == "2024-06-05T23:03:12.908Z"
    assert result.metadata["reactions"] == "396"
    assert result.metadata["comments"] == "23"
    assert "Read more here: https://pika.art/blog" in result.content
    assert result.length == len(result.content)


def test_read_post_renders_comments_and_partial_note(monkeypatch):
    _install(monkeypatch, _html("linkedin_forum_post.html"))
    result = linkedin.read_linkedin_post(FORUM_URL)
    assert isinstance(result, PageResponse)
    assert result.metadata["author"] == "Author 1"
    assert result.metadata["post_type"] == "DiscussionForumPosting"
    assert result.metadata["comments"] == "45"
    assert result.metadata["reactions"] == "357"
    assert "Simulation has the potential to be transformative" in result.content
    assert "Rendered comment 1." in result.content
    assert result.warning is not None and "1 of 45" in result.warning


def test_read_post_script_built_page_by_activity_and_share(monkeypatch):
    _install(monkeypatch, _html("linkedin_post_script_page.html"))
    by_activity = linkedin.read_linkedin_post(SCRIPT_ACTIVITY_URL)
    assert isinstance(by_activity, PageResponse)
    assert by_activity.metadata["author"] == "Pika"
    assert "Read more here: https://pika.art/blog" in by_activity.content
    assert by_activity.metadata["comments"] == "23"

    by_share = linkedin.read_linkedin_post(SCRIPT_SHARE_URL)
    assert isinstance(by_share, PageResponse)
    assert by_share.metadata["author"] == "Pika"


def test_read_post_video_read_by_ugcpost_alias(monkeypatch):
    _install(monkeypatch, _html("linkedin_video.html"))
    result = linkedin.read_linkedin_post(VIDEO_ALIAS_URL)
    assert isinstance(result, PageResponse)
    assert result.metadata["author"] == "Aaru"
    assert result.metadata["post_type"] == "VideoObject"
    assert result.metadata["published_at"] == "2026-03-24T21:43:57.172Z"
    assert result.metadata["reactions"] == "450"
    assert result.metadata["comments"] == "29"
    assert result.content.startswith("Our recent segment on CNBC")
    assert "Squawk Box team." in result.content
    assert "Reader 1" in result.content  # rendered comment


def test_read_post_login_wall_returns_error(monkeypatch):
    _install(monkeypatch, _html("login_wall.html"))
    result = linkedin.read_linkedin_post(POST_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "auth_failed"


def test_read_post_missing_page_returns_error(monkeypatch):
    _install(monkeypatch, _html("linkedin_missing.html"))
    result = linkedin.read_linkedin_post(POST_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "not_found"


def test_read_post_wrong_post_returns_url_mismatch(monkeypatch):
    _install(monkeypatch, _html("linkedin_post.html"))
    other = POST_URL.replace("7204256477832753153", "7204256477832753999")
    result = linkedin.read_linkedin_post(other)
    assert isinstance(result, ErrorResponse)
    assert result.error == "url_mismatch"


def test_read_post_unreadable_page_returns_error(monkeypatch):
    _install(
        monkeypatch,
        '<meta name="pageKey" content="d_public_post"><p>layout this reader does not know</p>',
    )
    result = linkedin.read_linkedin_post(POST_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "upstream_error"


def test_read_post_rate_limited_passthrough(monkeypatch):
    _install(monkeypatch, exc=base.SourceError("rate_limited", "LinkedIn rate limit (HTTP 429)"))
    result = linkedin.read_linkedin_post(POST_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "rate_limited"


@pytest.mark.parametrize(
    "url",
    [
        "https://linkedin.com/in/alex",
        "https://linkedin.com/company/x",
        "https://linkedin.com/feed/",
        "https://linkedin.com.evil.test/posts/x-activity-7204256477832753153-1shK",
    ],
)
def test_read_post_non_post_url_returns_error(monkeypatch, url):
    calls = _install(monkeypatch, _html("linkedin_post.html"))
    result = linkedin.read_linkedin_post(url)
    assert isinstance(result, ErrorResponse)
    assert result.error == "usage"
    assert calls == []  # rejected before any request


def test_read_post_ssrf_url_returns_error(monkeypatch):
    # Real validate_url: loopback literal IP is rejected with no DNS lookup.
    calls = _install(monkeypatch, _html("linkedin_post.html"), patch_validate=False)
    result = linkedin.read_linkedin_post("https://127.0.0.1/in/alex")
    assert isinstance(result, ErrorResponse)
    assert calls == []


# ── Profiles ─────────────────────────────────────────────────────────────────


def test_read_profile_parses_public_profile(monkeypatch):
    calls = _install(monkeypatch, _html("linkedin_profile.html"))
    result = linkedin.read_linkedin_profile(PROFILE_URL)
    assert isinstance(result, PageResponse)
    assert len(calls) == 1
    assert calls[0] == "https://www.linkedin.com/in/alex-example-12345"
    assert result.metadata["kind"] == "profile"
    assert result.metadata["name"] == "Alex Example"
    assert result.metadata["company"] == "Example Labs"
    assert result.metadata["location"] == "San Francisco, California, United States"
    assert "Example University" in result.metadata["school"]
    assert result.metadata["followers"] == "2607"
    assert result.metadata["connections"] == "500+"
    assert result.content == "Building agents for everyone."
    assert result.length == len(result.content)


def test_read_profile_missing_returns_error(monkeypatch):
    _install(monkeypatch, _html("linkedin_profile_missing.html"))
    result = linkedin.read_linkedin_profile(PROFILE_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "not_found"


def test_read_profile_login_wall_returns_error(monkeypatch):
    _install(monkeypatch, _html("login_wall.html"))
    result = linkedin.read_linkedin_profile(PROFILE_URL)
    assert isinstance(result, ErrorResponse)
    assert result.error == "auth_failed"


@pytest.mark.parametrize(
    "url",
    [
        "https://linkedin.com/posts/x-activity-7204256477832753153-1shK",
        "https://linkedin.com/in/",
        "https://linkedin.com/in/alex/details/experience",
        "http://linkedin.com/in/alex",
        "https://linkedin.com.evil.test/in/alex",
    ],
)
def test_read_profile_non_profile_url_returns_error(monkeypatch, url):
    calls = _install(monkeypatch, _html("linkedin_profile.html"))
    result = linkedin.read_linkedin_profile(url)
    assert isinstance(result, ErrorResponse)
    assert result.error == "usage"
    assert calls == []


def test_read_profile_ssrf_url_returns_error(monkeypatch):
    calls = _install(monkeypatch, _html("linkedin_profile.html"), patch_validate=False)
    result = linkedin.read_linkedin_profile("https://127.0.0.1/in/alex")
    assert isinstance(result, ErrorResponse)
    assert calls == []
