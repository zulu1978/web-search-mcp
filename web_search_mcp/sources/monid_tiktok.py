"""Monid Free TikTok API — search, profiles, videos, comments and transcripts.

Calls Monid's ``POST /v1/run`` (provider ``sft``) through the shared
``monid_base`` transport for the free TikTok endpoints: ``/free/tiktok/search``,
``/free/tiktok/profile``, ``/free/tiktok/videos``, ``/free/tiktok/video``,
``/free/tiktok/comments`` and ``/free/tiktok/transcript``. Free tier: 50
calls/hour, 200/day shared across the sft social tools (resets 00:00 UTC);
every list call is bounded by ``limit``. Requires ``MONID_API_KEY`` (free at
app.monid.ai — new accounts get $1 credit, no card).

User input is sent only inside the JSON body to the fixed Monid base URL —
this server never fetches a user-supplied URL, so there is no SSRF surface.

Monid is an external per-call API (not MIT-ported code); see THIRD_PARTY_LICENSES.md.
"""

from __future__ import annotations

from typing import Any

from .._config.limits import DEPTH_LIMITS
from .._models.responses import ErrorResponse, SearchResponse, SearchResult
from .._utils.formatting import format_search_response_markdown
from . import base
from .monid_base import post_run

SEARCH_ENDPOINT = "/free/tiktok/search"
PROFILE_ENDPOINT = "/free/tiktok/profile"
VIDEOS_ENDPOINT = "/free/tiktok/videos"
VIDEO_ENDPOINT = "/free/tiktok/video"
COMMENTS_ENDPOINT = "/free/tiktok/comments"
TRANSCRIPT_ENDPOINT = "/free/tiktok/transcript"

# Endpoint caps on a single call (the free tier also caps calls/hour/day).
SEARCH_MAX = 20
VIDEOS_MAX = 10
COMMENTS_MAX = 20

SORT_BY = frozenset({"relevance", "most-liked", "date-posted"})
POSTED_WITHIN = frozenset(
    {"yesterday", "this-week", "this-month", "last-3-months", "last-6-months"}
)


# ─────────────────────────────────────────────────────────────
# Item converters (pure logic)
# ─────────────────────────────────────────────────────────────


def _snippet(text: str | None, limit: int = 80) -> str | None:
    """Collapse whitespace and truncate *text* to *limit* chars with an ellipsis."""
    if not text:
        return None
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _video_item(video: dict[str, Any]) -> SearchResult:
    """Convert one Monid TikTok video dict into a :class:`SearchResult`."""
    parts: list[str] = []
    author = video.get("author")
    if isinstance(author, dict):
        handle = author.get("handle")
    elif isinstance(author, str):
        handle = author.strip() or None
    else:
        handle = None
    if handle:
        parts.append(f"@{handle}")
    if video.get("views") is not None:
        parts.append(f"{video['views']:,} views")
    if video.get("likes") is not None:
        parts.append(f"{video['likes']:,} likes")
    if video.get("comments") is not None:
        parts.append(f"{video['comments']:,} comments")
    if video.get("shares") is not None:
        parts.append(f"{video['shares']:,} shares")
    if video.get("durationSeconds") is not None:
        parts.append(f"{video['durationSeconds']}s")
    if video.get("postedAt"):
        parts.append(str(video["postedAt"])[:10])
    meta = " · ".join(parts)
    text = video.get("text")
    body = f"{meta}\n\n{text}" if (meta and text) else (text or meta or None)
    url = video.get("url")
    title = _snippet(text) or handle
    return SearchResult(title=title, href=url, url=url, body=body)


def _profile_item(profile: dict[str, Any]) -> SearchResult:
    """Convert one Monid TikTok profile dict into a :class:`SearchResult`."""
    handle = profile.get("handle")
    name = profile.get("displayName") or handle
    meta: list[str] = []
    if profile.get("followers") is not None:
        meta.append(f"{profile['followers']:,} followers")
    if profile.get("following") is not None:
        meta.append(f"{profile['following']:,} following")
    if profile.get("posts") is not None:
        meta.append(f"{profile['posts']:,} videos")
    if profile.get("likes") is not None:
        meta.append(f"{profile['likes']:,} likes")
    if profile.get("verified"):
        meta.append("verified")
    if profile.get("private"):
        meta.append("private")
    bio = profile.get("bio")
    meta_str = " · ".join(meta)
    body = f"{bio}\n\n{meta_str}" if (bio and meta_str) else (bio or meta_str or None)
    url = profile.get("url")
    return SearchResult(title=name, href=url, url=url, body=body)


def _comment_item(comment: dict[str, Any]) -> SearchResult:
    """Convert one Monid TikTok comment dict into a :class:`SearchResult`."""
    author = comment.get("author")
    if not isinstance(author, str) or not author.strip():
        author = None
    text = comment.get("text")
    text = text.strip() if isinstance(text, str) and text.strip() else None
    parts: list[str] = []
    if author:
        parts.append(f"@{author}")
    if comment.get("likes") is not None:
        parts.append(f"{comment['likes']:,} likes")
    if comment.get("replies") is not None:
        parts.append(f"{comment['replies']:,} replies")
    if comment.get("postedAt"):
        parts.append(str(comment["postedAt"])[:10])
    meta = " · ".join(parts)
    body = f"{meta}\n\n{text}" if (meta and text) else (text or meta or None)
    return SearchResult(title=author, href=None, url=None, body=body)


def _transcript_item(transcript: dict[str, Any]) -> SearchResult:
    """Convert one Monid TikTok transcript dict into a :class:`SearchResult`."""
    text = transcript.get("text") or transcript.get("fullText") or transcript.get("content")
    segments = transcript.get("segments") or transcript.get("timedSegments")
    if not text and isinstance(segments, list):
        text = "\n".join(
            str(s.get("text", "")) for s in segments if isinstance(s, dict) and s.get("text")
        )
    video_id = transcript.get("videoId")
    title = f"Transcript{video_id and f' ({video_id})' or ''}"
    return SearchResult(title=title, href=None, url=None, body=text or None)


# ─────────────────────────────────────────────────────────────
# Tool functions
# ─────────────────────────────────────────────────────────────


def _list_response(items: list[dict[str, Any]], query: str, converter: Any) -> SearchResponse:
    results = [converter(i) for i in items if isinstance(i, dict)]
    return SearchResponse(
        query=query, search_type="text", total_results=len(results), results=results
    )


def search_tiktok(
    query: str,
    sort_by: str = "relevance",
    posted_within: str | None = None,
    depth: str = "default",
) -> SearchResponse | ErrorResponse:
    """Search TikTok videos by keyword (Monid free API).

    Args:
        query: What to search TikTok videos for (a few keywords work best).
        sort_by: ``relevance`` (default), ``most-liked`` or ``date-posted``.
        posted_within: A rolling window — ``yesterday``, ``this-week``,
            ``this-month``, ``last-3-months`` or ``last-6-months``; None for any time.
        depth: How many videos to return (quick/default/deep; capped at 20).

    Returns:
        A SearchResponse with the matching videos, or an ErrorResponse.
    """
    query = (query or "").strip()
    if not query:
        return base.to_error_response(
            base.SourceError("usage", "Expected a non-empty search query")
        )
    if sort_by not in SORT_BY:
        return base.to_error_response(
            base.SourceError("usage", "sort_by must be one of relevance, most-liked, date-posted")
        )
    if posted_within is not None and posted_within not in POSTED_WITHIN:
        return base.to_error_response(
            base.SourceError(
                "usage",
                "posted_within must be one of yesterday, this-week, this-month, "
                "last-3-months, last-6-months",
            )
        )
    cap = DEPTH_LIMITS["monid_tiktok_search"].get(
        depth, DEPTH_LIMITS["monid_tiktok_search"]["default"]
    )
    input_: dict[str, Any] = {"query": query, "limit": max(1, min(cap, SEARCH_MAX))}
    if posted_within:
        input_["postedWithin"] = posted_within
    if sort_by != "relevance":
        input_["sortBy"] = sort_by
    try:
        out = post_run(SEARCH_ENDPOINT, input_)
        videos = out.get("videos", []) if isinstance(out, dict) else []
        return _list_response(videos, query, _video_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_tiktok_profile(handle: str) -> SearchResponse | ErrorResponse:
    """Read a public TikTok account's profile (Monid free API).

    Args:
        handle: A username, ``@username`` or a TikTok profile URL.

    Returns:
        A SearchResponse with one result (the profile), or an ErrorResponse.
    """
    handle = (handle or "").strip()
    if not handle:
        return base.to_error_response(
            base.SourceError("usage", "Expected a username, @username or profile URL")
        )
    try:
        out = post_run(PROFILE_ENDPOINT, {"handle": handle})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("upstream_error", "Monid returned no TikTok profile")
            )
        return SearchResponse(
            query=handle, search_type="text", total_results=1, results=[_profile_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_tiktok_videos(handle: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Read a TikTok account's latest videos (Monid free API).

    Args:
        handle: A username, ``@username`` or a TikTok profile URL.
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        A SearchResponse with the account's videos, or an ErrorResponse.
    """
    handle = (handle or "").strip()
    if not handle:
        return base.to_error_response(
            base.SourceError("usage", "Expected a username, @username or profile URL")
        )
    cap = DEPTH_LIMITS["monid_tiktok_videos"].get(
        depth, DEPTH_LIMITS["monid_tiktok_videos"]["default"]
    )
    try:
        out = post_run(VIDEOS_ENDPOINT, {"handle": handle, "limit": max(1, min(cap, VIDEOS_MAX))})
        videos = out.get("videos", []) if isinstance(out, dict) else []
        return _list_response(videos, handle, _video_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_tiktok_video(video: str) -> SearchResponse | ErrorResponse:
    """Read one TikTok video's details (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.

    Returns:
        A SearchResponse with one result (the video), or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a TikTok video URL or id")
        )
    try:
        out = post_run(VIDEO_ENDPOINT, {"video": video})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("not_found", f"Monid has no TikTok video for {video}")
            )
        return SearchResponse(
            query=video, search_type="text", total_results=1, results=[_video_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_tiktok_comments(video: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Read the top-level comments on a TikTok video (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.
        depth: How many comments to return (quick/default/deep; capped at 20).

    Returns:
        A SearchResponse with the video's comments, or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a TikTok video URL or id")
        )
    cap = DEPTH_LIMITS["monid_tiktok_comments"].get(
        depth, DEPTH_LIMITS["monid_tiktok_comments"]["default"]
    )
    try:
        out = post_run(COMMENTS_ENDPOINT, {"video": video, "limit": max(1, min(cap, COMMENTS_MAX))})
        comments = out.get("comments", []) if isinstance(out, dict) else []
        return _list_response(comments, video, _comment_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_tiktok_transcript(video: str) -> SearchResponse | ErrorResponse:
    """Read a TikTok video's transcript (captions) (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.

    Returns:
        A SearchResponse with one result (the transcript), or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a TikTok video URL or id")
        )
    try:
        out = post_run(TRANSCRIPT_ENDPOINT, {"video": video})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("not_found", f"Monid has no transcript for {video}")
            )
        return SearchResponse(
            query=video, search_type="text", total_results=1, results=[_transcript_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


# ─────────────────────────────────────────────────────────────
# Markdown formatters
# ─────────────────────────────────────────────────────────────


def format_tiktok_search_markdown(result: SearchResponse) -> str:
    """Render TikTok search results (``search_tiktok``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "videos")


def format_tiktok_profile_markdown(result: SearchResponse) -> str:
    """Render a TikTok profile (``read_tiktok_profile``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "profiles")


def format_tiktok_videos_markdown(result: SearchResponse) -> str:
    """Render a TikTok account's videos (``read_tiktok_videos``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "videos")


def format_tiktok_video_markdown(result: SearchResponse) -> str:
    """Render a TikTok video (``read_tiktok_video``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "videos")


def format_tiktok_comments_markdown(result: SearchResponse) -> str:
    """Render TikTok comments (``read_tiktok_comments``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "comments")


def format_tiktok_transcript_markdown(result: SearchResponse) -> str:
    """Render a TikTok transcript (``read_tiktok_transcript``) as markdown."""
    return format_search_response_markdown(result, "TikTok", "transcripts")
