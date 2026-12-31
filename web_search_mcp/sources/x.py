"""FxTwitter companion read tools: threads, replies and timelines without login.

Adapts the pure parsing of research-sources' FxTwitter reader onto the
shared rate-limited I/O in ``.base``. FxTwitter (``https://api.fxtwitter.com``)
is a public service: no session or credential is needed, so every request
goes through ``base.fetch_json`` with the shared rate limiter.

Every function returns a typed model — ``SearchResponse`` on success,
``ErrorResponse`` on an invalid argument (``error == "usage"``) or an
upstream refusal (never fabricated data).

Derived from research-sources (MIT License) — https://github.com/SamuelZ12/research-sources
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode

from .._http.client import validate_url
from .._models.responses import ErrorResponse, SearchResponse
from .._utils.circuit_breaker import CircuitOpenError, get_breaker
from .._utils.formatting import format_search_response_markdown
from .._utils.rate_limiter import RateLimiter
from . import base

FX_API = "https://api.fxtwitter.com/2"
TIMELINE_PAGE_MAX = 100  # FxTwitter's `count` limit for /profile/{handle}/statuses
# FxTwitter answers slowly under load (docs report 7-16s); 15s cut valid reads.
FX_TIMEOUT = 20.0
SCREEN_NAME = r"[A-Za-z0-9_]{1,15}"
NOT_ACCOUNTS = frozenset(
    {
        "i",
        "home",
        "explore",
        "search",
        "settings",
        "notifications",
        "messages",
        "hashtag",
        "intent",
        "share",
        "compose",
        "login",
        "signup",
        "tos",
        "privacy",
    }
)
POST_URL_RE = re.compile(
    r"(?<![\w-])(?i:(?:x|twitter)\.com)/(?:[^/?#]+/status(?:es)?|i/web/status)"
    r"/(?P<id>\d{2,20})(?=[/?#]|$)",
    re.ASCII,
)
BARE_ID_RE = re.compile(r"^\d{2,20}$", re.ASCII)
ACCOUNT_RE = re.compile(
    rf"^(?:(?:https?://)?(?:www\.|mobile\.)?(?:x|twitter)\.com/)?@?({SCREEN_NAME})"
    r"(?:/(?:with_replies|media|highlights|articles|about))?/?(?:[?#].*)?$",
    re.IGNORECASE,
)

_limiter = RateLimiter(requests_per_minute=30)

FX_TRIES = 3  # FxTwitter intermittently 404s valid posts (mirrors rsrc FX_TRIES)

# FxTwitter trips the breaker after 3 failing reads and fails fast for 60s.
_fxtwitter_breaker = get_breaker("fxtwitter", failure_threshold=3, cooldown_seconds=60.0)

_RETRY_CODES = frozenset(
    {"not_found", "upstream_error", "network_error", "timeout"}
)  # transient: worth a retry


def _fx_json(url: str) -> Any:
    """FxTwitter GET with up to FX_TRIES attempts, guarded by a circuit breaker.

    FxTwitter intermittently answers HTTP 404 for a valid post (documented in
    research-sources: ``FX_TRIES = 3``). Retry ``not_found``/``upstream_error``
    and network errors/timeouts (transient) but fail fast on
    rate_limited/blocked/usage. Mirrors rsrc's rule:
    \"404 is retried like a 5xx ... a lasting 404 is an outage, not an empty result.\"

    When the breaker is open the call does not reach FxTwitter at all: it raises
    ``upstream_error`` at once, and the next call after the cooldown probes again.
    """
    try:
        _fxtwitter_breaker.acquire()
    except CircuitOpenError as exc:
        raise base.SourceError("upstream_error", f"FxTwitter is failing fast ({exc})") from None

    last: base.SourceError | None = None
    for attempt in range(FX_TRIES):
        try:
            data = base.fetch_json(url, limiter=_limiter, timeout=FX_TIMEOUT)
        except base.SourceError as exc:
            if exc.code not in _RETRY_CODES:
                # rate_limited / blocked / usage / auth: not a health signal.
                raise  # fail fast
            last = exc
            if attempt < FX_TRIES - 1:
                time.sleep(0.25 * (attempt + 1))
            continue
        _fxtwitter_breaker.record_success()
        return data

    # The whole retry sequence failed: one logical failure for the breaker.
    _fxtwitter_breaker.record_failure()
    assert last is not None
    raise last


def parse_id(arg: str) -> str | None:
    """The post ID in an x.com status URL (or a bare ID), else ``None``."""
    match = POST_URL_RE.search(arg)
    if match:
        return match.group("id")
    return arg if BARE_ID_RE.match(arg) else None


def parse_handle(arg: str) -> str | None:
    """The handle (without ``@``) in ``handle``, ``@handle`` or an account URL."""
    match = ACCOUNT_RE.match(arg.strip())
    if not match or match.group(1).lower() in NOT_ACCOUNTS:
        return None
    return match.group(1)


def to_int(value: Any) -> int | None:
    """``value`` as an int, or ``None`` when it is not a whole number."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _iso_from_timestamp(timestamp: Any) -> str | None:
    """FxTwitter's epoch-seconds ``created_timestamp`` as ``YYYY-MM-DDTHH:MM:SSZ``."""
    try:
        return datetime.fromtimestamp(int(timestamp), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _engagement(status: dict[str, Any]) -> dict[str, int | None]:
    """The post's engagement counts, ``None`` for anything unreadable."""
    return {
        "likes": to_int(status.get("likes")),
        "reposts": to_int(status.get("reposts")),
        "replies": to_int(status.get("replies")),
        "quotes": to_int(status.get("quotes")),
        "views": to_int(status.get("views")),
    }


def _status_item(status: dict[str, Any]) -> dict[str, Any]:
    """Map an FxTwitter status object to a canonical item dict."""
    author = status.get("author")
    return {
        "id": str(status["id"]) if status.get("id") is not None else None,
        "url": status.get("url") if isinstance(status.get("url"), str) else None,
        "author": author.get("screen_name") if isinstance(author, dict) else None,
        "text": status.get("text") if isinstance(status.get("text"), str) else None,
        "published_at": _iso_from_timestamp(status.get("created_timestamp")),
        "engagement": _engagement(status),
        "source": "fxtwitter",
    }


def _status_post_id(url: str) -> str:
    """Validate an x.com status URL (SSRF-safe) and return its post ID.

    Raises ``ValueError`` for an unsupported/blocked URL or a non-status URL.
    """
    validate_url(url)
    post_id = parse_id(url)
    if not post_id:
        raise ValueError("not an x.com status URL")
    return post_id


def _check_code(data: Any, what: str) -> None:
    """Reject a response whose FxTwitter ``code`` is not success."""
    if not isinstance(data, dict):
        raise base.SourceError("upstream_error", f"FxTwitter returned an unrecognized {what}")
    code = data.get("code", 200)
    if code not in (None, 200):
        raise base.SourceError(
            "not_found" if code == 404 else "upstream_error",
            f"FxTwitter answered code {code} for {what}",
        )


def _own_thread(items: list[dict[str, Any]], post_id: str) -> list[dict[str, Any]]:
    """The requested author's posts in a thread, after the last post by anyone else."""
    ids = [item["id"] for item in items]
    if post_id not in ids:
        raise base.SourceError(
            "upstream_error", "FxTwitter's thread does not contain the requested post"
        )
    author = items[ids.index(post_id)]["author"]
    author = author.casefold() if isinstance(author, str) else ""
    if not author:
        return items
    start = max(
        (i + 1 for i, item in enumerate(items) if (item.get("author") or "").casefold() != author),
        default=0,
    )
    return items[start:]


def read_x_thread(url: str, max_items: int = 30) -> SearchResponse | ErrorResponse:
    """Read the thread containing the x.com post at ``url`` (the author's own posts)."""
    try:
        post_id = _status_post_id(url)
        data = _fx_json(f"{FX_API}/thread/{post_id}")
        _check_code(data, "thread")
        statuses = data.get("thread")
        if not isinstance(statuses, list):
            raise base.SourceError("upstream_error", "FxTwitter returned an unrecognized thread")
        items = [_status_item(status) for status in statuses if isinstance(status, dict)]
        return base.items_response(_own_thread(items, post_id)[:max_items], url)
    except ValueError as exc:
        return base.to_error_response(base.SourceError("usage", str(exc)))
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_x_replies(url: str, max_items: int = 30) -> SearchResponse | ErrorResponse:
    """Read replies to the x.com post at ``url``, in FxTwitter's conversation order."""
    try:
        post_id = _status_post_id(url)
        data = _fx_json(f"{FX_API}/conversation/{post_id}")
        _check_code(data, "conversation")
        replies = data.get("replies")
        if not isinstance(replies, list):
            raise base.SourceError(
                "upstream_error", "FxTwitter returned an unrecognized conversation"
            )
        items = [_status_item(status) for status in replies if isinstance(status, dict)]
        return base.items_response(items[:max_items], url)
    except ValueError as exc:
        return base.to_error_response(base.SourceError("usage", str(exc)))
    except base.SourceError as exc:
        return base.to_error_response(exc)


def _looks_like_url(value: str) -> bool:
    lowered = value.lower()
    return "://" in lowered or lowered.startswith(
        ("x.com/", "twitter.com/", "www.x.com/", "www.twitter.com/")
    )


def _timeline_owner(status: dict[str, Any]) -> str | None:
    """The account a timeline post is attributed to: the reposter, or its author."""
    reposted = status.get("reposted_by")
    if isinstance(reposted, dict) and isinstance(reposted.get("screen_name"), str):
        return reposted["screen_name"]
    author = status.get("author")
    return author.get("screen_name") if isinstance(author, dict) else None


def read_x_timeline(handle: str, max_items: int = 30) -> SearchResponse | ErrorResponse:
    """Read an account's newest posts for ``handle`` (bare handle or profile URL)."""
    try:
        name = parse_handle(handle)
        if not name:
            raise ValueError("not an x.com handle or profile URL")
        if _looks_like_url(handle):
            validate_url(handle)
        params = {"count": min(max_items, TIMELINE_PAGE_MAX)}
        url = f"{FX_API}/profile/{quote(name, safe='')}/statuses?{urlencode(params)}"
        data = _fx_json(url)
        _check_code(data, "timeline")
        results = data.get("results")
        if not isinstance(results, list):
            raise base.SourceError("upstream_error", "FxTwitter returned an unrecognized timeline")
        kept = []
        for status in results:
            if not isinstance(status, dict):
                continue
            owner = _timeline_owner(status)
            if (owner or "").casefold() == name.casefold():
                kept.append(_status_item(status))
        return base.items_response(kept[:max_items], handle)
    except ValueError as exc:
        return base.to_error_response(base.SourceError("usage", str(exc)))
    except base.SourceError as exc:
        return base.to_error_response(exc)


def format_x_thread_markdown(result: SearchResponse) -> str:
    """Render an X thread (``read_x_thread``) as markdown."""
    return format_search_response_markdown(result, "X", "posts")


def format_x_replies_markdown(result: SearchResponse) -> str:
    """Render X replies (``read_x_replies``) as markdown."""
    return format_search_response_markdown(result, "X", "replies")


def format_x_timeline_markdown(result: SearchResponse) -> str:
    """Render an X account timeline (``read_x_timeline``) as markdown."""
    return format_search_response_markdown(result, "X", "posts")


def read_x_post(url: str) -> SearchResponse | ErrorResponse:
    """Read a single x.com post at ``url`` via FxTwitter ``GET /2/status/{id}``."""
    try:
        post_id = _status_post_id(url)
        data = _fx_json(f"{FX_API}/status/{post_id}")
        _check_code(data, "post")
        status = data.get("status")
        if not isinstance(status, dict):
            raise base.SourceError("upstream_error", "FxTwitter returned an unrecognized post")
        return base.items_response([_status_item(status)], url)
    except ValueError as exc:
        return base.to_error_response(base.SourceError("usage", str(exc)))
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_x_media(handle: str, max_items: int = 30) -> SearchResponse | ErrorResponse:
    """Read an account's posts with media for ``handle`` via ``GET /2/profile/{handle}/media``."""
    try:
        name = parse_handle(handle)
        if not name:
            raise ValueError("not an x.com handle or profile URL")
        if _looks_like_url(handle):
            validate_url(handle)
        params = {"count": min(max_items, TIMELINE_PAGE_MAX)}
        url = f"{FX_API}/profile/{quote(name, safe='')}/media?{urlencode(params)}"
        data = _fx_json(url)
        _check_code(data, "media")
        results = data.get("results")
        if not isinstance(results, list):
            raise base.SourceError(
                "upstream_error", "FxTwitter returned an unrecognized media timeline"
            )
        kept = []
        for status in results:
            if not isinstance(status, dict):
                continue
            owner = _timeline_owner(status)
            if (owner or "").casefold() == name.casefold():
                kept.append(_status_item(status))
        return base.items_response(kept[:max_items], handle)
    except ValueError as exc:
        return base.to_error_response(base.SourceError("usage", str(exc)))
    except base.SourceError as exc:
        return base.to_error_response(exc)


def read_x_trends(count: int = 20) -> SearchResponse | ErrorResponse:
    """Read trending topics via FxTwitter ``GET /2/trends?count=N`` (count clamped 1..50).

    FxTwitter sometimes answers 200 with an empty ``trends`` array while its
    trending feed is warming up; retry that empty answer up to ``FX_TRIES``
    times, then report the empty list honestly.
    """
    try:
        n = int(count)
    except (TypeError, ValueError):
        n = 20
    n = min(50, max(1, n))
    url = f"{FX_API}/trends?count={n}"
    try:
        trends: list[Any] = []
        for attempt in range(FX_TRIES):
            data = _fx_json(url)
            _check_code(data, "trends")
            trends = data.get("trends")
            if not isinstance(trends, list):
                raise base.SourceError(
                    "upstream_error", "FxTwitter returned an unrecognized trends payload"
                )
            if trends or attempt == FX_TRIES - 1:
                break
            time.sleep(0.25 * (attempt + 1))
    except base.SourceError as exc:
        return base.to_error_response(exc)
    items = []
    for trend in trends:
        if not isinstance(trend, dict):
            continue
        name = trend.get("name")
        if not name:
            continue
        items.append(
            {
                "title": name,
                "url": None,
                "text": trend.get("context") or name,
                "engagement": {"rank": trend.get("rank")},
            }
        )
    return base.items_response(items, f"trends?count={n}")


def format_x_post_markdown(result: SearchResponse) -> str:
    """Render an X post (``read_x_post``) as markdown."""
    return format_search_response_markdown(result, "X", "posts")


def format_x_trends_markdown(result: SearchResponse) -> str:
    """Render X trending topics (``read_x_trends``) as markdown."""
    if not result.results:
        return f"No X trends found for '{result.query}'."
    lines = [
        f"# X Trends for '{result.query}'",
        f"Found {len(result.results)} trending topics.",
        "",
    ]
    for i, r in enumerate(result.results, 1):
        rank = (r.engagement or {}).get("rank") if isinstance(r.engagement, dict) else None
        name = r.title or "Untitled"
        context = (r.body or "").strip()
        lines.append(f"{i}. **{name}**")
        if rank is not None:
            lines.append(f"   Rank: {rank}")
        if context:
            lines.append(f"   {context}")
        lines.append("")
    return "\n".join(lines)


def format_x_media_markdown(result: SearchResponse) -> str:
    """Render an X account's media posts (``read_x_media``) as markdown."""
    return format_search_response_markdown(result, "X", "posts")
