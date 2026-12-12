"""Read the structured data on one public LinkedIn post or profile page.

Adapted from research-sources (MIT). The pure HTML parsing (the JSON-LD record
embedded in a logged-out page) is reused; I/O is rewired through
:func:`web_search_mcp.sources.base.fetch_text` — one HTTPS request, no cookies —
and the result is a typed :class:`PageResponse`. A login wall, a missing page,
a challenge, or a wrong post is an :class:`ErrorResponse`, never a fabricated
result.

Derived from research-sources (MIT License) — https://github.com/SamuelZ12/research-sources
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlsplit

from .._http.client import validate_url
from .._models.responses import ErrorResponse, PageResponse
from .._utils.rate_limiter import RateLimiter
from . import base

_limiter = RateLimiter(requests_per_minute=20)

BACKEND = "linkedin-public"
# Measured Dec 2026: about 1 logged-out post request in 13 gets a script-built
# page (page key d_public_post_jsbeacon) with the same post record but no card.
POST_PAGES = ("d_public_post", "d_public_post_jsbeacon")
PROFILE_PAGE = "public_profile_v3_desktop"
THREAD = re.compile(
    r'"threadUrn":\{"threadUrnActivityThreadUrn":\{"activityUrn":\{"activityId":"([0-9]{19})"\}\}\},'
    r'"rootUrn":"(urn:li:(?:ugcPost|share):[0-9]{19})"'
)
_LOGIN = re.compile(r"log in|sign in|/login|authwall|sign up|/signup|cold-join", re.I)
_CHALLENGE = re.compile(r"checkpoint|challenge|security verification|captcha", re.I)
_ABSENT = re.compile(r"page not found|not available", re.I)


# ── URL identification (LinkedIn-specific, on top of the SSRF guard) ─────────


def _target(value: str) -> tuple[str, str, str]:
    """Return ``(identity, canonical_url, kind)`` for a LinkedIn post URL."""
    try:
        u = urlsplit(value)
        path = unquote(u.path).rstrip("/")
        host_ok = re.fullmatch(r"(?:(?:www|[a-z]{2})\.)?linkedin\.com", u.netloc, re.I | re.ASCII)
        # A slug keeps the post's own letters (ş, é, हिंदी), percent-encoded in the address.
        m = re.fullmatch(
            r"/posts/[^/\\\s]*?(activity|ugcPost|share)-([0-9]{19})(?:-[\w-]+)?", path, re.ASCII
        )
        m = m or re.fullmatch(r"/feed/update/urn:li:(activity|ugcPost|share):([0-9]{19})", path)
        if u.scheme == "https" and host_ok and m:
            return m[2], "https://www.linkedin.com" + quote(path, safe="/:") + "/", m[1]
    except ValueError:
        pass
    raise base.SourceError(
        "usage", "This reader reads posts. Supply a LinkedIn post or feed update URL."
    )


def _profile_target(value: str) -> str:
    """Return the profile slug for a LinkedIn profile URL."""
    try:
        u = urlsplit(value)
        host_ok = re.fullmatch(r"(?:(?:www|[a-z]{2})\.)?linkedin\.com", u.netloc, re.I | re.ASCII)
        m = re.fullmatch(r"/in/([^/?#]{3,100})", unquote(u.path).rstrip("/"))
        if u.scheme == "https" and host_ok and m:
            return m[1]
    except ValueError:
        pass
    raise base.SourceError(
        "usage",
        "This reader reads profiles. Supply a LinkedIn profile URL (https://www.linkedin.com/in/NAME).",
    )


# ── Pure HTML parsing (the JSON-LD / embedded record) ────────────────────────


class PostPage(HTMLParser):
    """Collect the JSON-LD records, page key, canonical link and meta of a page."""

    def __init__(self) -> None:
        super().__init__()
        self.posts: list[dict] = []
        self.people: list[dict] = []
        self.meta: dict[str, str] = {}
        self.cards: list[dict] = []
        self.page_key = self.title = self.canonical = ""
        self.capture: str | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.capture = "json"
        elif tag == "title":
            self.capture = "title"
        elif tag == "link" and attrs.get("rel") == "canonical":
            self.canonical = _string(attrs.get("href"))
        elif tag == "meta" and attrs.get("name") in ("pageKey", "como-pk"):
            self.page_key = self.page_key or attrs.get("content") or ""
        elif tag == "meta" and (attrs.get("property") or attrs.get("name")):
            self.meta[attrs.get("property") or attrs.get("name")] = _string(attrs.get("content"))
        elif tag == "article" and "main-feed-activity-card" in _string(attrs.get("class")).split():
            self.cards.append(attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "title"):
            self.capture = None

    def handle_data(self, data):
        if self.capture == "title":
            self.title += data
        if self.capture == "json":
            try:
                post = json.loads(data)
            except ValueError:
                return
            graph = post.get("@graph") if isinstance(post, dict) else None
            # A profile's Person record sits in the @graph list or, on some pages,
            # under a ProfilePage's mainEntity.
            for record in [post, *(graph if isinstance(graph, list) else [])]:
                if not isinstance(record, dict):
                    continue
                main = record.get("mainEntity")
                for person in (record, main if record.get("@type") == "ProfilePage" else None):
                    if (
                        isinstance(person, dict)
                        and person.get("@type") == "Person"
                        and not any(
                            person == seen
                            or (person.get("url") and person.get("url") == seen.get("url"))
                            for seen in self.people
                        )
                    ):
                        self.people.append(person)
            # LinkedIn labels posts with several schema types (SocialMediaPosting,
            # VideoObject, DiscussionForumPosting). The record naming a post address is the post.
            if isinstance(post, dict) and isinstance(post.get("@type"), str):
                try:
                    _target(_string(post.get("@id")))
                except base.SourceError:
                    return
                self.posts.append(post)


def _string(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _listed(value):
    """JSON-LD gives a lone record as an object and several as a list."""
    return value if isinstance(value, list) else [value] if value else []


def _as_dict(value) -> dict:
    """`value` if it is a dict, else `{}` — a clean `dict` for mypy to narrow through."""
    return value if isinstance(value, dict) else {}


def _timestamp(record) -> str | None:
    value = _string(record.get("datePublished"))
    try:
        if datetime.fromisoformat(value).utcoffset() is not None:
            return value
    except ValueError:
        pass
    return None


def _author(record) -> str | None:
    person = record.get("author") or record.get("creator")
    return _string(person.get("name")) if isinstance(person, dict) else None


def _counts(record) -> dict[str, int]:
    fields = {"LikeAction": "reactions", "CommentAction": "comments", "ShareAction": "reposts"}
    stats = record.get("interactionStatistic")
    result: dict[str, int] = {}
    for stat in stats if isinstance(stats, list) else [stats]:
        if isinstance(stat, dict):
            field = fields.get(_string(stat.get("interactionType")).rsplit("/", 1)[-1])
            count = stat.get("userInteractionCount")
            if field and type(count) is int and count >= 0:
                result[field] = count
    total = record.get("commentCount")
    if type(total) is int and total >= 0:
        result["comments"] = total
    return result


def summary_fields(description: str) -> dict[str, str]:
    """Split LinkedIn's profile summary: "About… · Experience: X · Education: Y · Location: Z ·
    500+ connections on LinkedIn. View NAME's profile on LinkedIn, …".
    The last segment is LinkedIn's own."""
    parts = [part.strip() for part in description.split(" · ")]
    tail = re.match(
        r"([\d,]+\+?) connections? on LinkedIn\.(?: View (.+?)['’]s profile on LinkedIn)?",
        parts[-1],
    )
    if not tail:
        return {}
    fields = {"connections": tail[1]}
    if tail[2]:
        fields["name"] = tail[2].strip()
    labeled = [
        i
        for i, part in enumerate(parts[:-1])
        if re.match(r"(Experience|Education|Location): ", part)
    ]
    for index in labeled:
        key, _, value = parts[index].partition(": ")
        if value.strip(" ·-"):
            fields[key.lower()] = value.strip()
    about = " · ".join(parts[: labeled[0] if labeled else -1]).strip()
    if about:
        fields["about"] = about
    return fields


# ── Honest-error classification of an unusable page ──────────────────────────


def _walls(page: PostPage) -> None:
    """Raise for the sign-in walls and challenges LinkedIn answers logged-out readers with."""
    wall_title = page.title if page.page_key not in (*POST_PAGES, PROFILE_PAGE) else ""
    marker = (page.page_key + " " + wall_title).lower()
    if any(word in page.page_key.lower() for word in ("authwall", "login", "signup")) or re.match(
        r"(linkedin (?:login|sign in)|sign in|log in)", wall_title.strip(), re.I
    ):
        raise base.SourceError("auth_failed", "LinkedIn returned a sign-in wall.")
    if any(
        word in marker for word in ("checkpoint", "challenge", "security verification", "captcha")
    ):
        raise base.SourceError("blocked", "LinkedIn returned a challenge.")


def _refuse_page(text: str, page: PostPage, what: str) -> None:
    """Classify a page that carries no readable post/profile. Never fabricates a result."""
    combined = (page.title + "\n" + text).lower()
    if _LOGIN.search(combined):
        raise base.SourceError("auth_failed", f"LinkedIn returned a sign-in wall for this {what}.")
    if _CHALLENGE.search(combined):
        raise base.SourceError("blocked", f"LinkedIn returned a challenge for this {what}.")
    if _ABSENT.search(combined):
        raise base.SourceError("not_found", f"LinkedIn has no public {what} at this address.")
    raise base.SourceError("blocked", f"LinkedIn returned a page without a readable public {what}.")


def _parse(text: str) -> PostPage:
    page = PostPage()
    page.feed(text)
    page.close()
    return page


# ── Public post reader ───────────────────────────────────────────────────────


def read_linkedin_post(url: str) -> PageResponse | ErrorResponse:
    """Read one public LinkedIn post and return its rendered text and parsed facts."""
    try:
        try:
            validate_url(url)
        except ValueError as exc:
            raise base.SourceError("usage", f"URL rejected: {exc}") from None
        identity, _, kind = _target(url)
        text = base.fetch_text(
            f"https://www.linkedin.com/feed/update/urn:li:{kind}:{identity}/", limiter=_limiter
        )
        page = _parse(text)
        _walls(page)
        if page.page_key not in POST_PAGES or len(page.posts) != 1:
            # A genuine post page this reader could not parse is an upstream fault; any
            # other page is classified (sign-in wall / challenge / missing / blocked).
            if page.page_key in POST_PAGES:
                raise base.SourceError(
                    "upstream_error", "LinkedIn returned a post page this reader could not parse."
                )
            _refuse_page(text, page, "post")
        return _post_response(page, text, identity)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def _post_response(page: PostPage, text: str, identity: str) -> PageResponse:
    post = page.posts[0]
    try:
        canonical_id, url, _ = _target(page.canonical)
        record_id = _target(_string(post.get("@id")))[0]
    except base.SourceError:
        raise base.SourceError("upstream_error", "Post has no identifiable permalink.") from None
    if record_id != canonical_id:
        raise base.SourceError(
            "url_mismatch", "The post data identifies a different post from the page permalink."
        )
    featured = f"urn:li:activity:{canonical_id}"
    if page.page_key == "d_public_post_jsbeacon":
        page.cards = [
            {
                "data-featured-activity-urn": f"urn:li:activity:{activity}",
                "data-activity-urn": f"urn:li:activity:{activity}",
                "data-attributed-urn": root,
            }
            for activity, root in set(THREAD.findall(text))
        ]
    cards = [
        card
        for card in page.cards
        if card.get("data-featured-activity-urn") == featured
        and card.get("data-activity-urn") == featured
    ]
    if len(cards) != 1:
        raise base.SourceError("upstream_error", "The page lacks a matching featured post card.")
    if canonical_id != identity and cards[0].get("data-attributed-urn") not in (
        f"urn:li:ugcPost:{identity}",
        f"urn:li:share:{identity}",
    ):
        raise base.SourceError("url_mismatch", "The public page identifies a different post.")
    body = _string(post.get("articleBody")) or _string(post.get("description"))
    if not body or not _author(post):
        raise base.SourceError("upstream_error", "The public page lacks the post body or author.")
    comments = [
        row
        for row in _listed(post.get("comment"))
        if isinstance(row, dict) and _string(row.get("text"))
    ]
    content = body
    if comments:
        rendered = "\n".join(
            f"- {_author(row) or 'Unknown'}: {_string(row['text'])}" for row in comments
        )
        content = f"{body}\n\nComments:\n{rendered}"
    engagement = _counts(post)
    metadata: dict[str, str | None] = {
        "kind": "post",
        "post_type": _string(post.get("@type")) or None,
        "author": _author(post),
        "title": _string(post.get("headline")) or None,
        "published_at": _timestamp(post),
    }
    for key in ("reactions", "comments", "reposts"):
        if key in engagement:
            metadata[key] = str(engagement[key])
    warning = None
    total = engagement.get("comments")
    if total is not None and len(comments) < total:
        warning = f"The public page supplied {len(comments)} of {total} comments."
    return PageResponse(
        url=url, length=len(content), content=content, metadata=metadata, warning=warning
    )


# ── Public profile reader ────────────────────────────────────────────────────


def read_linkedin_profile(url: str) -> PageResponse | ErrorResponse:
    """Read one public LinkedIn profile and return its rendered text and parsed facts."""
    try:
        try:
            validate_url(url)
        except ValueError as exc:
            raise base.SourceError("usage", f"URL rejected: {exc}") from None
        slug = _profile_target(url)
        text = base.fetch_text(
            f"https://www.linkedin.com/in/{quote(slug, safe='')}", limiter=_limiter
        )
        page = _parse(text)
        _walls(page)
        person = page.people[0] if page.people else {}
        summary = summary_fields(page.meta.get("description", ""))
        name = _string(person.get("name")) or summary.get("name")
        if (
            page.page_key != PROFILE_PAGE
            or len(page.people) > 1
            or not name
            or not (person or summary)
        ):
            _refuse_page(text, page, "profile")
        assert name  # the guard above refused an empty name
        return _profile_response(page, person, summary, name, slug)
    except base.SourceError as exc:
        return base.to_error_response(exc)


def _profile_response(
    page: PostPage, person: dict, summary: dict, name: str, slug: str
) -> PageResponse:
    address = _as_dict(person.get("address"))
    jobs = [
        {
            "name": _string(org.get("name")) or None,
            "url": _string(org.get("url")) or None,
            "location": _string(org.get("location")) or None,
        }
        for org in _listed(person.get("worksFor"))
        if isinstance(org, dict)
    ]
    jobs = [job for job in jobs if (job["name"] or "").strip("-") or job["url"]]
    if not jobs and summary.get("experience"):
        jobs = [{"name": summary["experience"], "url": None, "location": None}]
    schools = []
    for org in _listed(person.get("alumniOf")):
        if isinstance(org, dict):
            role = _as_dict(org.get("member"))
            schools.append(
                {
                    "name": _string(org.get("name")) or None,
                    "url": _string(org.get("url")) or None,
                    "start": role.get("startDate"),
                    "end": role.get("endDate"),
                }
            )
    schools = [school for school in schools if any(school.values())]
    if not schools and summary.get("education"):
        schools = [{"name": summary["education"], "url": None, "start": None, "end": None}]
    image = _as_dict(person.get("image"))
    followers = None
    for stat in _listed(person.get("interactionStatistic")):
        count = stat.get("userInteractionCount") if isinstance(stat, dict) else None
        if (
            _string(stat.get("interactionType") if isinstance(stat, dict) else "").endswith(
                "/FollowAction"
            )
            and type(count) is int
            and count >= 0
        ):
            followers = count
    content = _string(person.get("description")) or summary.get("about") or ""
    metadata: dict[str, str | None] = {
        "kind": "profile",
        "name": name,
        "title": _string(page.meta.get("og:title")) or None,
        "company": "; ".join(job["name"] for job in jobs if job["name"]) or None,
        "location": _string(address.get("addressLocality")) or summary.get("location"),
        "school": "; ".join(school["name"] for school in schools if school["name"]) or None,
        "followers": str(followers) if followers is not None else None,
        "connections": summary.get("connections"),
        "image": _string(image.get("contentUrl")) or page.meta.get("og:image") or None,
    }
    warning = (
        "A logged-out profile page shows no headline, and names only the first school; "
        "other education entries carry years only."
    )
    if not person:
        warning = (
            "This page has no structured profile record: company, school and location "
            "come from its one-line summary, without dates, and the follower count is missing."
        )
    url = f"https://www.linkedin.com/in/{quote(slug, safe='')}"
    return PageResponse(
        url=url, length=len(content), content=content, metadata=metadata, warning=warning
    )


__all__ = ["read_linkedin_post", "read_linkedin_profile", "summary_fields", "BACKEND"]
