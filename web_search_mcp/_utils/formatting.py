"""Error and markdown formatting helpers."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .._models.responses import ErrorResponse, SearchResponse


def format_error(message: str, details: str | None = None) -> ErrorResponse:
    """Creates a unified error response.

    Args:
        message: A concise summary of the error with suggested next step.
        details: Additional details or exception messages. Defaults to None.

    Returns:
        An ErrorResponse containing the error message and details.

    """
    return ErrorResponse(
        error=message,
        details=details or "No additional details provided.",
    )


def truncate_content(text: str, env_var: str, default: int = 30000) -> str:
    """Truncate text to a length specified by an environment variable.

    Reads *env_var* for a max length. Falls back to *default* if the
    variable is missing or unparseable. Appends *Truncated.* when cut.
    Returns the original text unchanged if it is short enough.
    """
    raw = os.environ.get(env_var, str(default))
    try:
        max_chars = int(raw)
    except (TypeError, ValueError):
        max_chars = default
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip() + "\n\n_Truncated._\n"
    return text


def format_results_markdown(
    items: list[dict[str, Any]],
    query: str,
    platform: str,
    item_label: str = "results",
    format_item: Callable[[dict[str, Any], int], list[str]] | None = None,
) -> str:
    """Build a markdown results list shared across platform tools.

    Produces:
        # {Platform} Results for '{query}'
        Found {N} {item_label}.

        1. **[Title](url)**
           ...metadata lines from format_item...

        2. **[Title](url)**
           ...
    """
    if not items:
        return f"No {platform} results found for '{query}'."
    lines: list[str] = [
        f"# {platform} Results for '{query}'",
        f"Found {len(items)} {item_label}.",
        "",
    ]
    if format_item:
        for i, item in enumerate(items, 1):
            lines.extend(format_item(item, i))
            lines.append("")
    return "\n".join(lines)


def format_search_response_markdown(
    response: SearchResponse,
    platform: str,
    item_label: str = "results",
    body_limit: int = 200,
) -> str:
    """Render a ``SearchResponse`` from the ``sources`` read tools as markdown.

    Mirrors :func:`format_results_markdown` (same header and empty-result
    wording) but consumes the typed ``SearchResponse`` that the ``sources``
    read/fetch tools return, so every companion tool shares one rendering
    contract. ``body`` text is truncated to *body_limit* characters with an
    ellipsis, matching the sibling formatters.
    """

    def _item_lines(item: dict[str, Any], i: int) -> list[str]:
        title = item.get("title") or item.get("url") or "Untitled"
        url = item.get("url")
        lines = [f"{i}. **[{title}]({url})**" if url else f"{i}. **{title}**"]
        body = (item.get("body") or "").strip()
        if body:
            lines.append(f"   {body[:body_limit]}{'...' if len(body) > body_limit else ''}")
        if item.get("date"):
            lines.append(f"   {item['date']}")
        return lines

    items = [
        {"title": r.title, "url": r.href or r.url, "body": r.body, "date": r.date}
        for r in response.results
    ]
    return format_results_markdown(items, response.query, platform, item_label, _item_lines)


def iso_to_date(value: str | None) -> str | None:
    """Parse an ISO-8601 timestamp to YYYY-MM-DD."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
        return dt.date().isoformat()
    except (ValueError, TypeError):
        return None


def date_to_unix(date_str: str) -> int:
    """Convert YYYY-MM-DD to a Unix timestamp (start of day, UTC)."""
    dt = datetime.fromisoformat(date_str).replace(tzinfo=UTC)
    return int(dt.timestamp())


def unix_to_date(ts: int) -> str:
    """Convert a Unix timestamp to YYYY-MM-DD (UTC)."""
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")
