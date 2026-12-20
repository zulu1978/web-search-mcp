"""Monid Free YouTube API — search, videos, transcripts, comments and channels.

Calls Monid's ``POST /v1/run`` (provider ``sft``) through the shared
``monid_base`` transport for the free YouTube endpoints:
``/free/youtube/search``, ``/free/youtube/video``, ``/free/youtube/transcript``,
``/free/youtube/comments``, ``/free/youtube/channel`` and
``/free/youtube/channel-videos``. Free tier: 50 calls/hour, 200/day shared
across the sft social tools (resets 00:00 UTC); every list call is bounded by
``limit``. Requires ``MONID_API_KEY`` (free at app.monid.ai — new accounts get
$1 credit, no card).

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

SEARCH_ENDPOINT = "/free/youtube/search"
VIDEO_ENDPOINT = "/free/youtube/video"
TRANSCRIPT_ENDPOINT = "/free/youtube/transcript"
COMMENTS_ENDPOINT = "/free/youtube/comments"
CHANNEL_ENDPOINT = "/free/youtube/channel"
CHANNEL_VIDEOS_ENDPOINT = "/free/youtube/channel-videos"

# Endpoint caps on a single call (the free tier also caps calls/hour/day).
SEARCH_MAX = 10
COMMENTS_MAX = 20
CHANNEL_VIDEOS_MAX = 10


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


def _channel_name(channel: Any) -> str | None:
    """A channel's display name from its dict form (id/name/handle) or a plain string."""
    if isinstance(channel, dict):
        return channel.get("name") or channel.get("handle")
    return str(channel) if channel else None


def _video_item(video: dict[str, Any]) -> SearchResult:
    """Convert one Monid YouTube video dict into a :class:`SearchResult`."""
    parts: list[str] = []
    ch_name = _channel_name(video.get("channel"))
    if ch_name:
        parts.append(ch_name)
    if video.get("views") is not None:
        parts.append(f"{video['views']:,} views")
    if video.get("likes") is not None:
        parts.append(f"{video['likes']:,} likes")
    if video.get("comments") is not None:
        parts.append(f"{video['comments']:,} comments")
    if video.get("durationSeconds") is not None:
        parts.append(f"{video['durationSeconds']}s")
    if video.get("postedAt"):
        parts.append(str(video["postedAt"])[:10])
    meta = " · ".join(parts)
    text = video.get("text") or video.get("description")
    body = f"{meta}\n\n{text}" if (meta and text) else (text or meta or None)
    url = video.get("url")
    title = _snippet(video.get("title") or text) or ch_name
    return SearchResult(title=title, href=url, url=url, body=body)


def _channel_item(channel: dict[str, Any]) -> SearchResult:
    """Convert one Monid YouTube channel dict into a :class:`SearchResult`."""
    handle = channel.get("handle")
    name = channel.get("displayName") or handle
    meta: list[str] = []
    if channel.get("followers") is not None:
        meta.append(f"{channel['followers']:,} subscribers")
    if channel.get("posts") is not None:
        meta.append(f"{channel['posts']:,} videos")
    if channel.get("verified"):
        meta.append("verified")
    bio = channel.get("bio")
    meta_str = " · ".join(meta)
    body = f"{bio}\n\n{meta_str}" if (bio and meta_str) else (bio or meta_str or None)
    url = channel.get("url")
    return SearchResult(title=name, href=url, url=url, body=body)


def _comment_item(comment: dict[str, Any]) -> SearchResult:
    """Convert one Monid YouTube comment dict into a :class:`SearchResult`."""
    author = comment.get("author")
    if not isinstance(author, str) or not author.strip():
        author = None
    text = comment.get("text")
    text = text.strip() if isinstance(text, str) and text.strip() else None
    parts: list[str] = []
    if author:
        parts.append(author)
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
    """Convert one Monid YouTube transcript dict into a :class:`SearchResult`."""
    text = transcript.get("text") or transcript.get("fullText") or transcript.get("content")
    segments = transcript.get("segments") or transcript.get("timedSegments")
    if not text and isinstance(segments, list):
        text = "\n".join(
            str(s.get("text", "")) for s in segments if isinstance(s, dict) and s.get("text")
        )
    video_id = transcript.get("videoId")
    language = transcript.get("language")
    title = f"Transcript{video_id and f' ({video_id})' or ''}{language and f' [{language}]' or ''}"
    return SearchResult(title=title, href=None, url=None, body=text or None)


# ─────────────────────────────────────────────────────────────
# Tool functions
# ─────────────────────────────────────────────────────────────


def _list_response(items: list[dict[str, Any]], query: str, converter: Any) -> SearchResponse:
    results = [converter(i) for i in items if isinstance(i, dict)]
    return SearchResponse(
        query=query, search_type="text", total_results=len(results), results=results
    )


def search_youtube(query: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Search YouTube videos by keyword (Monid free API).

    Args:
        query: What to search YouTube videos for (a few keywords work best).
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        A SearchResponse with the matching videos, or an ErrorResponse.
    """
    query = (query or "").strip()
    if not query:
        return base.to_error_response(
            base.SourceError("usage", "Expected a non-empty search query")
        )
    cap = DEPTH_LIMITS["monid_youtube_search"].get(
        depth, DEPTH_LIMITS["monid_youtube_search"]["default"]
    )
    try:
        out = post_run(SEARCH_ENDPOINT, {"query": query, "limit": max(1, min(cap, SEARCH_MAX))})
        videos = out.get("videos", []) if isinstance(out, dict) else []
        return _list_response(videos, query, _video_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_youtube_video(video: str) -> SearchResponse | ErrorResponse:
    """Read one YouTube video's details (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.

    Returns:
        A SearchResponse with one result (the video), or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a YouTube video URL or id")
        )
    try:
        out = post_run(VIDEO_ENDPOINT, {"video": video})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("not_found", f"Monid has no YouTube video for {video}")
            )
        return SearchResponse(
            query=video, search_type="text", total_results=1, results=[_video_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_youtube_transcript(
    video: str, language: str | None = None
) -> SearchResponse | ErrorResponse:
    """Read a YouTube video's transcript (captions) (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.
        language: A two-letter caption language code (e.g. ``en``); None for the
            video's own language.

    Returns:
        A SearchResponse with one result (the transcript), or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a YouTube video URL or id")
        )
    input_: dict[str, Any] = {"video": video}
    if language:
        language = language.strip().lower()
        if len(language) != 2 or not language.isalpha():
            return base.to_error_response(
                base.SourceError("usage", "language must be a two-letter code, e.g. 'en'")
            )
        input_["language"] = language
    try:
        out = post_run(TRANSCRIPT_ENDPOINT, input_)
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("not_found", f"Monid has no transcript for {video}")
            )
        return SearchResponse(
            query=video, search_type="text", total_results=1, results=[_transcript_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_youtube_comments(video: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Read the top-level comments on a YouTube video (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.
        depth: How many comments to return (quick/default/deep; capped at 20).

    Returns:
        A SearchResponse with the video's comments, or an ErrorResponse.
    """
    video = (video or "").strip()
    if not video:
        return base.to_error_response(
            base.SourceError("usage", "Expected a YouTube video URL or id")
        )
    cap = DEPTH_LIMITS["monid_youtube_comments"].get(
        depth, DEPTH_LIMITS["monid_youtube_comments"]["default"]
    )
    try:
        out = post_run(COMMENTS_ENDPOINT, {"video": video, "limit": max(1, min(cap, COMMENTS_MAX))})
        comments = out.get("comments", []) if isinstance(out, dict) else []
        return _list_response(comments, video, _comment_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_youtube_channel(channel: str) -> SearchResponse | ErrorResponse:
    """Read a YouTube channel's profile (Monid free API).

    Args:
        channel: A handle (``@name``), a channel URL or a channel id (``UC...``).

    Returns:
        A SearchResponse with one result (the channel), or an ErrorResponse.
    """
    channel = (channel or "").strip()
    if not channel:
        return base.to_error_response(
            base.SourceError("usage", "Expected a channel handle, URL or id")
        )
    try:
        out = post_run(CHANNEL_ENDPOINT, {"channel": channel})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("upstream_error", "Monid returned no YouTube channel")
            )
        return SearchResponse(
            query=channel, search_type="text", total_results=1, results=[_channel_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_youtube_channel_videos(
    channel: str, depth: str = "default"
) -> SearchResponse | ErrorResponse:
    """Read a YouTube channel's latest videos (Monid free API).

    Args:
        channel: A handle (``@name``), a channel URL or a channel id (``UC...``).
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        A SearchResponse with the channel's videos, or an ErrorResponse.
    """
    channel = (channel or "").strip()
    if not channel:
        return base.to_error_response(
            base.SourceError("usage", "Expected a channel handle, URL or id")
        )
    cap = DEPTH_LIMITS["monid_youtube_channel_videos"].get(
        depth, DEPTH_LIMITS["monid_youtube_channel_videos"]["default"]
    )
    try:
        out = post_run(
            CHANNEL_VIDEOS_ENDPOINT,
            {"channel": channel, "limit": max(1, min(cap, CHANNEL_VIDEOS_MAX))},
        )
        videos = out.get("videos", []) if isinstance(out, dict) else []
        return _list_response(videos, channel, _video_item)
    except base.SourceError as exc:
        return base.to_error_response(exc)


# ─────────────────────────────────────────────────────────────
# Markdown formatters
# ─────────────────────────────────────────────────────────────


def format_youtube_search_markdown(result: SearchResponse) -> str:
    """Render YouTube search results (``search_youtube``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "videos")


def format_youtube_video_markdown(result: SearchResponse) -> str:
    """Render a YouTube video (``read_youtube_video``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "videos")


def format_youtube_transcript_markdown(result: SearchResponse) -> str:
    """Render a YouTube transcript (``read_youtube_transcript``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "transcripts")


def format_youtube_comments_markdown(result: SearchResponse) -> str:
    """Render YouTube comments (``read_youtube_comments``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "comments")


def format_youtube_channel_markdown(result: SearchResponse) -> str:
    """Render a YouTube channel (``read_youtube_channel``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "channels")


def format_youtube_channel_videos_markdown(result: SearchResponse) -> str:
    """Render a YouTube channel's videos (``read_youtube_channel_videos``) as markdown."""
    return format_search_response_markdown(result, "YouTube", "videos")
