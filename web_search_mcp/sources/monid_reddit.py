"""Monid Free Reddit API — search, subreddit posts, and user profiles.

Calls Monid's ``POST /v1/run`` (provider ``sft``) for the free Reddit endpoints:
``/free/reddit/search``, ``/free/reddit/subreddit-posts`` and ``/free/reddit/user``.
Free tier: 50 calls/hour, 200/day (resets 00:00 UTC); every list call is bounded by
``limit``. Requires ``MONID_API_KEY`` (free at app.monid.ai — new accounts get $1
credit, no card; no Reddit app/OAuth/approval).

User input is sent only inside the JSON body to the fixed Monid base URL — this
server never fetches a user-supplied URL, so there is no SSRF surface here.

Monid is an external per-call API (not MIT-ported code); see THIRD_PARTY_LICENSES.md.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from .._config.limits import DEPTH_LIMITS
from .._http.client import get_json_client
from .._models.responses import ErrorResponse, SearchResponse, SearchResult
from .._utils.formatting import format_search_response_markdown
from .._utils.rate_limiter import RateLimiter
from . import base

MONID_BASE = "https://api.monid.ai/v1"
MONID_PROVIDER = "sft"
KEY_ENV = "MONID_API_KEY"

SEARCH_ENDPOINT = "/free/reddit/search"
SUBREDDIT_ENDPOINT = "/free/reddit/subreddit-posts"
USER_ENDPOINT = "/free/reddit/user"

SORTS = frozenset({"hot", "new", "top"})
# Endpoint caps on a single call (the free tier also caps calls/hour/day).
SEARCH_MAX = 10
SUBREDDIT_MAX = 25

_limiter = RateLimiter(requests_per_minute=50)  # free-tier ceiling (50/hour, 200/day)


# ─────────────────────────────────────────────────────────────
# Pure logic functions (extracted for testability)
# ─────────────────────────────────────────────────────────────


def classify_http_status(status: int) -> tuple[str, str] | None:
    """Classify HTTP status code to error code and message.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK (200).
    """
    if status == 401:
        return ("auth_failed", "Monid rejected the API key (HTTP 401)")
    if status == 402:
        return ("blocked", "Monid: insufficient balance (HTTP 402)")
    if status == 429:
        return ("rate_limited", "Monid rate limit (HTTP 429)")
    if status != 200:
        return ("upstream_error", f"Monid answered HTTP {status}")
    return None


def classify_run_status(run_status: str | None, data: dict[str, Any]) -> tuple[str, str] | None:
    """Classify Monid run lifecycle status.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK.
    """
    if run_status == "FAILED":
        return ("upstream_error", "Monid run failed (infrastructure error)")
    if run_status in ("BLOCKED", "STOPPED", "TIMED_OUT"):
        reason = data.get("reason") or "no output returned"
        return ("upstream_error", f"Monid run {run_status}: {reason}")
    if run_status not in (None, "COMPLETED"):
        return ("upstream_error", f"Monid run status {run_status!r}")
    return None


def classify_provider_status(provider: dict[str, Any]) -> tuple[str, str] | None:
    """Classify Monid provider response status.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK.
    """
    pstatus = provider.get("httpStatus")
    if pstatus == 404:
        return ("not_found", "Monid found no match (HTTP 404)")
    if pstatus == 429:
        return ("rate_limited", "Monid provider rate limit (HTTP 429)")
    if isinstance(pstatus, int) and pstatus >= 400:
        err = provider.get("error") or {}
        return (
            "upstream_error",
            f"Monid provider error HTTP {pstatus}: {err.get('message', '')}",
        )
    return None


def extract_output_payload(data: dict[str, Any]) -> Any:
    """Extract output from Monid response data.

    Pure function - no I/O, no side effects.
    """
    return data.get("output")


# ─────────────────────────────────────────────────────────────
# Effect functions (I/O operations)
# ─────────────────────────────────────────────────────────────


def _post_run(endpoint: str, input_: dict[str, Any]) -> Any:
    """POST ``/v1/run`` and return the provider ``output``, or raise :class:`SourceError`.

    Maps the Monid run contract onto the server's taxonomy: a missing/invalid key
    is ``auth_failed``/``config``; the run lifecycle (``status``) and the provider
    HTTP status (``providerResponse.httpStatus``) are both checked, so a 404 "no
    match" is ``not_found``, a 429 is ``rate_limited`` and anything else non-2xx is
    ``upstream_error``. Provider errors are not billed by Monid.
    """
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise base.SourceError("config", f"{KEY_ENV} is not set (free key at app.monid.ai)")
    _limiter.acquire()
    client = get_json_client(timeout=30.0)
    try:
        response = client.post(
            f"{MONID_BASE}/run",
            json={"provider": MONID_PROVIDER, "endpoint": endpoint, "input": input_},
            headers={"Authorization": f"Bearer {key}"},
        )
    except httpx.TransportError as exc:
        raise base.SourceError("network_error", f"api.monid.ai: network error: {exc}") from None

    # Classify HTTP status (pure)
    http_error = classify_http_status(response.status_code)
    if http_error:
        raise base.SourceError(*http_error)

    try:
        response_data = response.json()
    except ValueError:
        raise base.SourceError("upstream_error", "Monid returned invalid JSON") from None
    if not isinstance(response_data, dict):
        raise base.SourceError("upstream_error", "Monid returned an unexpected response")

    # Classify run status (pure)
    run_status = response_data.get("status")
    run_error = classify_run_status(run_status, response_data)
    if run_error:
        raise base.SourceError(*run_error)

    # Classify provider status (pure)
    provider = response_data.get("providerResponse") or {}
    provider_error = classify_provider_status(provider)
    if provider_error:
        raise base.SourceError(*provider_error)

    # Extract output (pure)
    return extract_output_payload(response_data)


def _post_item(post: dict[str, Any]) -> SearchResult:
    """Convert one Monid Reddit post dict into a :class:`SearchResult`."""
    parts: list[str] = []
    if post.get("subreddit"):
        parts.append(f"r/{post['subreddit']}")
    author = post.get("author")
    handle = author.get("handle") if isinstance(author, dict) else author
    if handle:
        parts.append(f"u/{handle}")
    if post.get("likes") is not None:
        parts.append(f"{post['likes']} upvotes")
    if post.get("comments") is not None:
        parts.append(f"{post['comments']} comments")
    if post.get("postedAt"):
        parts.append(post["postedAt"][:10])
    meta = " · ".join(parts)
    text = post.get("text")
    body = f"{meta}\n\n{text}" if (meta and text) else (text or meta or None)
    url = post.get("url")
    return SearchResult(title=post.get("title"), href=url, url=url, body=body)


def _user_item(user: dict[str, Any]) -> SearchResult:
    """Convert one Monid Reddit user dict into a :class:`SearchResult`."""
    name = user.get("displayName") or user.get("handle")
    meta: list[str] = []
    total_karma = user.get("followers")
    if total_karma is not None:
        meta.append(f"{total_karma:,} total karma")
    if user.get("posts") is not None:
        meta.append(f"{user['posts']} posts")
    post_karma, comment_karma = user.get("postKarma"), user.get("commentKarma")
    if post_karma is not None and comment_karma is not None:
        meta.append(f"{post_karma:,} post / {comment_karma:,} comment karma")
    if user.get("joinedAt"):
        meta.append(f"joined {user['joinedAt'][:10]}")
    if user.get("verified"):
        meta.append("verified")
    bio = user.get("bio")
    body = f"{bio}\n\n" + " · ".join(meta) if (bio and meta) else (bio or " · ".join(meta) or None)
    url = user.get("url")
    return SearchResult(title=name, href=url, url=url, body=body)


def search_reddit(query: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Search Reddit posts by keyword across every subreddit (Monid free API).

    Args:
        query: What to search Reddit posts for (a few keywords work best).
        depth: How many posts to return (quick/default/deep; capped at 10).

    Returns:
        A SearchResponse with the matching posts, or an ErrorResponse.
    """
    query = (query or "").strip()
    if not query:
        return base.to_error_response(
            base.SourceError("usage", "Expected a non-empty search query")
        )
    cap = DEPTH_LIMITS["monid_search"].get(depth, DEPTH_LIMITS["monid_search"]["default"])
    try:
        out = _post_run(SEARCH_ENDPOINT, {"query": query, "limit": max(1, min(cap, SEARCH_MAX))})
        posts = out.get("posts", []) if isinstance(out, dict) else []
        results = [_post_item(p) for p in posts if isinstance(p, dict)]
        return SearchResponse(
            query=query, search_type="text", total_results=len(results), results=results
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_subreddit_posts(
    subreddit: str, sort: str = "hot", depth: str = "default"
) -> SearchResponse | ErrorResponse:
    """Read a public subreddit's hot, new or top posts (Monid free API).

    Args:
        subreddit: A subreddit name, ``r/name`` or a reddit.com URL.
        sort: ``hot`` (default), ``new`` or ``top``.
        depth: How many posts to return (quick/default/deep; capped at 25).

    Returns:
        A SearchResponse with the subreddit's posts, or an ErrorResponse.
    """
    subreddit = (subreddit or "").strip()
    sort = (sort or "").strip().lower()
    if not subreddit:
        return base.to_error_response(base.SourceError("usage", "Expected a subreddit name or URL"))
    if sort not in SORTS:
        return base.to_error_response(
            base.SourceError("usage", "sort must be one of hot, new, top")
        )
    cap = DEPTH_LIMITS["monid_subreddit"].get(depth, DEPTH_LIMITS["monid_subreddit"]["default"])
    try:
        out = _post_run(
            SUBREDDIT_ENDPOINT,
            {"subreddit": subreddit, "sort": sort, "limit": max(1, min(cap, SUBREDDIT_MAX))},
        )
        posts = out.get("posts", []) if isinstance(out, dict) else []
        results = [_post_item(p) for p in posts if isinstance(p, dict)]
        return SearchResponse(
            query=subreddit, search_type="text", total_results=len(results), results=results
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_reddit_user(handle: str, depth: str = "default") -> SearchResponse | ErrorResponse:
    """Read a Reddit user's public profile (Monid free API).

    Args:
        handle: A username, ``u/name`` or a reddit.com/user/... profile URL.
        depth: Accepted for consistency; a user profile is a single item.

    Returns:
        A SearchResponse with one result (the user), or an ErrorResponse.
    """
    handle = (handle or "").strip()
    if not handle:
        return base.to_error_response(
            base.SourceError("usage", "Expected a username or profile URL")
        )
    try:
        out = _post_run(USER_ENDPOINT, {"handle": handle})
        if not isinstance(out, dict):
            return base.to_error_response(
                base.SourceError("upstream_error", "Monid returned no user profile")
            )
        return SearchResponse(
            query=handle, search_type="text", total_results=1, results=[_user_item(out)]
        )
    except base.SourceError as exc:
        return base.to_error_response(exc)


def format_reddit_search_markdown(result: SearchResponse) -> str:
    """Render Reddit search results (``search_reddit``) as markdown."""
    return format_search_response_markdown(result, "Reddit", "posts")


def format_subreddit_posts_markdown(result: SearchResponse) -> str:
    """Render a subreddit's posts (``read_subreddit_posts``) as markdown."""
    return format_search_response_markdown(result, "Reddit", "posts")


def format_reddit_user_markdown(result: SearchResponse) -> str:
    """Render a Reddit user profile (``read_reddit_user``) as markdown."""
    return format_search_response_markdown(result, "Reddit", "results")
