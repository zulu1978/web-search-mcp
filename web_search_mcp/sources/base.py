"""Shared I/O for companion read tools.

Provides a rate-limited HTTP fetch that routes through the server's own httpx
client (``_http.client.get_json_client``) and the shared ``RateLimiter``, plus
an honest error taxonomy and item/response conversion.

Error taxonomy and HTTP-status semantics are adapted from research-sources
(MIT) — a block, a login wall, a CAPTCHA page, or a wrong post is an *error*
(a :class:`SourceError`), never a fabricated result.

Derived from research-sources (MIT License) — https://github.com/SamuelZ12/research-sources
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

from .._http.client import get_json_client
from .._models.responses import ErrorResponse, SearchResponse, SearchResult

# Honest-error taxonomy (the rsrc set). A source refusing to answer is an error
# with one of these codes; callers never infer a failure from message text.
ERROR_CODES = (
    "usage",
    "config",
    "auth_failed",
    "rate_limited",
    "blocked",
    "url_mismatch",
    "not_found",
    "upstream_error",
    "network_error",
    "timeout",
)


class SourceError(Exception):
    """A source failed with a stable error *code* and a human *message*."""

    def __init__(self, code: str, message: str) -> None:
        if code not in ERROR_CODES:
            msg = f"unknown error code: {code!r}"
            raise ValueError(msg)
        super().__init__(message)
        self.code = code
        self.message = message


def to_error_response(exc: Exception) -> ErrorResponse:
    """Convert a caught exception into the server's ``ErrorResponse``."""
    if isinstance(exc, SourceError):
        return ErrorResponse(error=exc.code, details=exc.message)
    return ErrorResponse(error="upstream_error", details=str(exc))


def _raise_refusal(status: int, body: bytes, source: str, *, html_is_block: bool) -> None:
    """Map a refusal status to its taxonomy code.

    ``html_is_block``: for JSON APIs an HTML body in place of data means a block
    page (login wall / CAPTCHA). For HTML sources it is the payload itself.
    """
    if status == 429:
        raise SourceError(
            "rate_limited", f"{source} rate limit (HTTP 429); stopped without retrying"
        )
    if status == 401:
        raise SourceError("auth_failed", f"{source} requires authentication (HTTP 401)")
    if status == 403:
        raise SourceError("blocked", f"{source} refused access (HTTP 403)")
    if html_is_block and body.lstrip()[:1] == b"<":
        raise SourceError("blocked", f"{source} returned a page instead of data (HTTP {status})")


def _get(
    url: str,
    *,
    limiter: Any,
    timeout: float,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """One rate-limited GET through the server's httpx client.

    Raises :class:`SourceError` (``network_error``) when no response arrives.
    """
    if limiter is not None:
        limiter.acquire()
    client = get_json_client(timeout=timeout)
    try:
        if headers:
            return client.get(url, headers=headers)
        return client.get(url)
    except httpx.TransportError as exc:
        raise SourceError(
            "network_error", f"{urlsplit(url).netloc}: network error: {exc}"
        ) from None


def fetch_json(
    url: str,
    *,
    limiter: Any = None,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
) -> Any:
    """GET *url* and return the decoded JSON, or raise :class:`SourceError`.

    Status mapping: 429 → ``rate_limited``, 401 → ``auth_failed``, 403 →
    ``blocked``, an HTML body in place of data → ``blocked``, 404 →
    ``not_found``, anything else non-200 → ``upstream_error``.
    """
    response = _get(url, limiter=limiter, timeout=timeout, headers=headers)
    body = response.content
    _raise_refusal(response.status_code, body, "source", html_is_block=True)
    if response.status_code == 404:
        raise SourceError("not_found", "source answered HTTP 404")
    if response.status_code != 200:
        raise SourceError("upstream_error", f"source answered HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise SourceError("upstream_error", "source returned invalid JSON") from None


def fetch_text(
    url: str,
    *,
    limiter: Any = None,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> str:
    """GET *url* and return its decoded text, or raise :class:`SourceError`.

    For HTML sources (LinkedIn): no HTML-is-a-block heuristic — the caller's
    parser decides what a login wall looks like.
    """
    response = _get(url, limiter=limiter, timeout=timeout, headers=headers)
    _raise_refusal(response.status_code, response.content, "source", html_is_block=False)
    if response.status_code == 404:
        raise SourceError("not_found", "source answered HTTP 404")
    if response.status_code != 200:
        raise SourceError("upstream_error", f"source answered HTTP {response.status_code}")
    return response.text


def item_to_result(item: dict[str, Any]) -> SearchResult:
    """Map a canonical item dict (id, url, title, author, text, ...) to a ``SearchResult``."""
    url = item.get("url")
    return SearchResult(
        title=item.get("title") or item.get("author"),
        href=url,
        url=url,
        body=item.get("text"),
        date=item.get("published_at") or item.get("date"),
        engagement=item.get("engagement"),
    )


def items_response(items: list[dict[str, Any]], query: str) -> SearchResponse:
    """Build a ``SearchResponse`` from canonical item dicts (keeps items with url or text)."""
    results = [item_to_result(i) for i in items if i.get("url") or i.get("text")]
    return SearchResponse(
        query=query, search_type="text", total_results=len(results), results=results
    )
