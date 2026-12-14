"""Reddit thread reader via Arctic Shift's public archive (no reddit.com request).

Adapted from research-sources (MIT) ``rsrc.channels.reddit_archive`` — the pure
parsing (post/comment snapshot, snapshot notes, placeholder handling) is ported;
I/O is rewired onto this server's ``_http`` client through
``web_search_mcp.sources.base``.

``read_reddit`` returns the original post and up to *max_items* comments as a
:class:`~web_search_mcp._models.responses.SearchResponse`, reading a thread
snapshot from ``https://arctic-shift.photon-reddit.com/api`` through the shared
rate-limited :func:`web_search_mcp.sources.base.fetch_json`.

Pure parsing (post-id extraction, comment-tree walk) is adapted from
research-sources (MIT) — https://github.com/SamuelZ12/research-sources — with
I/O rewired through the server's own HTTP client and error taxonomy.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode, urlsplit

from .._config.limits import DEPTH_LIMITS
from .._http.client import validate_url
from .._models.responses import ErrorResponse, SearchResponse
from .._utils.formatting import format_search_response_markdown
from .._utils.rate_limiter import RateLimiter
from . import base

API = "https://arctic-shift.photon-reddit.com/api"
REDDIT = "https://www.reddit.com"
TREE_LIMIT = 200

# A default read is the "arctic_shift" depth preset; never exceed the deepest cap.
_MAX_ITEMS_CAP = DEPTH_LIMITS["arctic_shift"]["deep"]

_ID = re.compile(r"[a-z0-9]+")
_COMMENT_PATH = re.compile(r"/comments/([a-z0-9]+)/")

_limiter = RateLimiter(requests_per_minute=30)


def read_reddit(url: str, max_items: int = 50) -> SearchResponse | ErrorResponse:
    """A Reddit thread snapshot from the Arctic Shift archive: OP, then comments.

    *url* is a ``reddit.com`` post URL. The first result is the original post;
    the rest are comments, best-first (descending archived score, oldest first
    for ties). A non-post or non-reddit *url* is a ``usage`` error; a URL that
    fails SSRF validation is also ``usage``; a thread the archive lacks is
    ``not_found``; an archive rate limit is ``rate_limited``.
    """
    try:
        validate_url(url)
    except ValueError as exc:
        return base.to_error_response(
            base.SourceError("usage", f"blocked or unsupported URL: {exc}")
        )
    post_id = _post_id(url)
    if post_id is None:
        return base.to_error_response(
            base.SourceError("usage", f"expected a reddit.com post URL, got {url!r}")
        )
    limit = max(0, min(max_items, _MAX_ITEMS_CAP))
    try:
        post_rows = base.fetch_json(
            f"{API}/posts/ids?{urlencode({'ids': post_id})}", limiter=_limiter
        )
        post = _single_post(post_rows, post_id)
        permalink = _permalink(post, post_id)
        tree_rows = base.fetch_json(
            f"{API}/comments/tree?{urlencode({'link_id': post_id, 'limit': TREE_LIMIT})}",
            limiter=_limiter,
        )
    except Exception as exc:  # noqa: BLE001 - mapped to the shared error taxonomy
        return base.to_error_response(exc)
    items = [
        _item(post, permalink, is_post=True),
        *_comments(tree_rows, post_id, permalink)[:limit],
    ]
    return base.items_response(items, url)


def _post_id(url: str) -> str | None:
    """The post id from a ``reddit.com/.../comments/<id>/`` URL; None otherwise."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = parts.netloc.lower().removeprefix("www.")
    if parts.scheme not in ("http", "https") or host != "reddit.com":
        return None
    match = _COMMENT_PATH.search(parts.path)
    return match.group(1) if match and _ID.fullmatch(match.group(1)) else None


def _single_post(rows: Any, post_id: str) -> dict[str, Any]:
    """The one archived post row for *post_id*, or raise the matching SourceError."""
    if not isinstance(rows, dict) or not isinstance(rows.get("data"), list):
        raise base.SourceError(
            "upstream_error", "Arctic Shift returned an unexpected post response"
        )
    data = rows["data"]
    if not data:
        raise base.SourceError("not_found", f"Arctic Shift has no post for t3_{post_id}")
    post = data[0]
    if not isinstance(post, dict) or post.get("id") != post_id:
        raise base.SourceError(
            "upstream_error", f"Arctic Shift did not return the requested post t3_{post_id}"
        )
    return post


def _permalink(post: dict[str, Any], post_id: str) -> str:
    """The canonical reddit.com thread path, subreddit included when known."""
    subreddit = post.get("subreddit")
    prefix = f"/r/{subreddit}/" if isinstance(subreddit, str) and subreddit else "/r/reddit.com/"
    return f"{prefix}comments/{post_id}/"


def _string(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _body(value: Any) -> str | None:
    """Archived markdown as content: newlines on the first line belong to it."""
    return value.strip("\n").rstrip() if isinstance(value, str) and value.strip() else None


def _placeholder(text: str | None, row: dict[str, Any]) -> str | None:
    """``[removed]``/``[deleted]`` for content the archive marks or stores as such."""
    marker = text.strip().lower() if text else None
    if marker in ("[deleted]", "[removed]"):
        return marker
    reason = _string(row.get("removed_by_category")) or _string(row.get("removal_reason"))
    if reason and reason.lower() in ("deleted", "author"):
        return "[deleted]"
    if reason:
        return "[removed]"
    return None


def _item(
    row: dict[str, Any], permalink: str, *, is_post: bool, comment_id: str | None = None
) -> dict[str, Any]:
    """A canonical item dict for the post or one comment."""
    text = _body(row.get("selftext" if is_post else "body"))
    placeholder = _placeholder(text, row)
    author = _string(row.get("author"))
    if placeholder or author == "[deleted]":
        author = None
    shown = placeholder or text
    if is_post:
        return {
            "id": f"t3_{row['id']}",
            "url": f"{REDDIT}{permalink}",
            "title": _string(row.get("title")),
            "author": author,
            "text": shown,
        }
    url = f"{REDDIT}{permalink}_/{comment_id}/"
    return {
        "id": f"t1_{comment_id}",
        "url": url,
        "title": None,
        "author": author,
        "text": shown,
    }


def _comments(rows: Any, post_id: str, permalink: str) -> list[dict[str, Any]]:
    """Flatten the archived comment tree into item dicts, depth-first in thread order."""
    comments: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            raise base.SourceError("upstream_error", "Arctic Shift returned a malformed tree node")
        if node.get("kind") == "more":
            return  # replies were left out of the bounded fetch; not an error
        row = node.get("data")
        if not isinstance(row, dict):
            raise base.SourceError("upstream_error", "Arctic Shift returned a malformed tree node")
        comment_id = row.get("id")
        if (
            node.get("kind") != "t1"
            or not isinstance(comment_id, str)
            or not _ID.fullmatch(comment_id)
            or row.get("link_id") != f"t3_{post_id}"
        ):
            raise base.SourceError(
                "upstream_error", "Arctic Shift returned an invalid or unrelated comment"
            )
        comments.append(_item(row, permalink, is_post=False, comment_id=comment_id))
        replies = row.get("replies")
        listing = (
            replies.get("data")
            if isinstance(replies, dict) and replies.get("kind") == "Listing"
            else None
        )
        if isinstance(listing, dict) and isinstance(listing.get("children"), list):
            for child in listing["children"]:
                walk(child)

    for node in _children(rows):
        walk(node)
    return comments


def _children(rows: Any) -> list[Any]:
    """The top-level tree children (empty when the archive has no comments)."""
    if not isinstance(rows, dict) or not isinstance(rows.get("data"), list):
        raise base.SourceError(
            "upstream_error", "Arctic Shift returned an unexpected comment-tree response"
        )
    return rows["data"]


def format_reddit_thread_markdown(result: SearchResponse) -> str:
    """Render a Reddit thread (``read_reddit``) as markdown."""
    return format_search_response_markdown(result, "Reddit", "comments")
