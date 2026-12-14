"""Hacker News thread reader via the Algolia HN API (no key).

Adapted from research-sources (MIT) ``rsrc.channels.hn`` — the pure parsing
(thread-tree walk, HTML plain-texting) is ported; I/O is rewired onto this
server's ``_http`` client through ``web_search_mcp.sources.base``.

``read_hackernews_thread`` returns one story (or poll/comment) and the comments
below it as a :class:`~web_search_mcp._models.responses.SearchResponse`, using
the shared rate-limited :func:`web_search_mcp.sources.base.fetch_json`.

Pure parsing (ID extraction, comment-tree walk, HTML → plain text) is adapted
from research-sources (MIT) — https://github.com/SamuelZ12/research-sources —
with I/O rewired through the server's own HTTP client and error taxonomy.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .._config.limits import DEPTH_LIMITS
from .._models.responses import ErrorResponse, SearchResponse
from .._utils.formatting import format_search_response_markdown
from .._utils.rate_limiter import RateLimiter
from . import base

API = "https://hn.algolia.com/api/v1"
DISCUSSION = "https://news.ycombinator.com/item?id="

# A default read is the "hn_read" depth preset; never exceed the deepest cap.
_MAX_COMMENTS_CAP = DEPTH_LIMITS["hn_read"]["deep"]

_ID = re.compile(r"[0-9]{1,15}")
_BLANK = re.compile(r"[\x00-\x20\x7f]")  # urlsplit silently drops tabs/newlines inside a URL

_limiter = RateLimiter(requests_per_minute=30)


def read_hackernews_thread(item: str, max_comments: int = 50) -> SearchResponse | ErrorResponse:
    """One Hacker News item, then up to *max_comments* of the comments below it.

    *item* is a ``news.ycombinator.com/item?id=N`` URL or a numeric ID. The first
    result is the story; the rest are comments, depth-first in posting order. A
    bad *item* is a ``usage`` error; a missing one is ``not_found``.
    """
    item_id = _parse_item(item)
    if item_id is None:
        msg = f"expected a news.ycombinator.com item URL or a numeric ID, got {item!r}"
        return base.to_error_response(base.SourceError("usage", msg))
    limit = max(0, min(max_comments, _MAX_COMMENTS_CAP))
    try:
        root = base.fetch_json(f"{API}/items/{item_id}", limiter=_limiter)
    except Exception as exc:  # noqa: BLE001 - mapped to the shared error taxonomy
        return base.to_error_response(exc)
    if not isinstance(root, dict) or "id" not in root:
        return base.to_error_response(
            base.SourceError("upstream_error", "Hacker News API returned no item tree")
        )
    items = _thread(root, limit)
    return base.items_response(items, DISCUSSION + item_id)


def _parse_item(value: str) -> str | None:
    """The item ID from a bare number or an ``.../item?id=N`` URL; None otherwise."""
    value = value.strip()
    if not _ID.fullmatch(value):
        if _BLANK.search(value):
            return None
        try:
            parts = urlsplit(value)
        except ValueError:
            return None
        ids = parse_qs(parts.query, keep_blank_values=True).get("id", [])
        host_ok = (parts.scheme, parts.netloc.lower(), parts.path) == (
            "https",
            "news.ycombinator.com",
            "/item",
        )
        if not host_ok or len(ids) != 1 or not _ID.fullmatch(ids[0]):
            return None
        value = ids[0]
    return str(int(value))


def _thread(root: dict, limit: int) -> list[dict[str, Any]]:
    """The story, then up to *limit* comments below it, depth-first in posting order.

    A comment without text (deleted or dead) is skipped; its replies are not.
    """
    items = [_node_item(root, plain_text(root.get("text")))]
    total = 0
    stack = [(child, 1) for child in reversed(root.get("children", []))]
    while stack:
        node, _depth = stack.pop()
        stack.extend((child, _depth + 1) for child in reversed(node.get("children", [])))
        text = plain_text(node.get("text"))
        if text is None:
            continue
        total += 1
        if total <= limit:
            items.append(_node_item(node, text))
    return items


def _node_item(node: dict, text: str | None) -> dict[str, Any]:
    """A canonical item dict for one node (story or comment)."""
    node_id = str(node["id"])
    return {
        "id": node_id,
        "url": DISCUSSION + node_id,
        "title": node.get("title"),
        "author": node.get("author"),
        "text": text,
    }


class _PlainText(HTMLParser):
    """HN comment HTML as paragraphs: ``<p>`` starts one, a link is its href,
    any other tag is dropped and its content kept. Entities arrive decoded."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs = [""]
        self._in_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p":
            self.paragraphs.append("")
            self._in_link = False  # an unclosed link ends with its paragraph
        elif tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.paragraphs[-1] += href
                self._in_link = True  # the visible text repeats the URL, shortened

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._in_link = False

    def handle_data(self, data: str) -> None:
        if not self._in_link:
            self.paragraphs[-1] += data


def plain_text(html: str | None) -> str | None:
    """Hacker News HTML as plain text, paragraphs separated by a blank line; None if empty."""
    if not html:
        return None
    parser = _PlainText()
    parser.feed(html)
    parser.close()
    # Newlines and trailing spaces go; leading spaces stay (they indent a code block).
    paragraphs = [p.strip("\n").rstrip() for p in parser.paragraphs]
    return "\n\n".join(p for p in paragraphs if p.strip()) or None


def format_hackernews_thread_markdown(result: SearchResponse) -> str:
    """Render an HN thread (``read_hackernews_thread``) as markdown."""
    return format_search_response_markdown(result, "Hacker News", "comments")
