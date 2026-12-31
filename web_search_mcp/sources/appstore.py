"""Apple App Store apps and customer reviews (iTunes search/lookup + RSS feed).

Adapted from research-sources (MIT) ``rsrc.channels.appstore`` — the pure
parsing (catalog rows → apps, RSS entries → reviews) is reused, but I/O is
rewired through :func:`web_search_mcp.sources.base.fetch_json` and results are
returned as typed ``SearchResponse`` models via ``base.items_response``.

An app ID/storefront that does not match the request is an error
(``url_mismatch``), never a fabricated result; a non-unique name read is a
clear usage error.

Derived from research-sources (MIT License) — https://github.com/SamuelZ12/research-sources
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlencode, urlsplit

from .._config.limits import DEPTH_LIMITS
from .._http.client import validate_url
from .._models.responses import ErrorResponse, SearchResponse
from .._utils.formatting import format_search_response_markdown
from .._utils.rate_limiter import RateLimiter
from . import base

_limiter = RateLimiter(requests_per_minute=30)

ROOT = "https://itunes.apple.com"
# The storefront web app reads reviews from this endpoint. Apple's public RSS
# customerreviews feed now answers 200 with no entries, so it is the fallback.
APPS_API = "https://apps.apple.com/api/apps/v1"
WEB_REVIEWS_PAGE = 20
WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "application/json",
    "Origin": "https://apps.apple.com",
    "Referer": "https://apps.apple.com/",
}
# A listing path is /{cc}/app/{slug}/id{ident}; a badge link may omit the slug.
APP_PATH = re.compile(r"/([a-z]{2})/app/(?:[^/]+/)?id([0-9]+)/?")
LINK_PATH = re.compile(r"(?:/([a-z]{2}))?/app/(?:[^/]+/)?id([0-9]+)/?")
DISPLAY_KIND = {"software": 11, "mac-software": 30}
SORTS = ("recent", "helpful")
COUNTRY = re.compile(r"[a-z]{2}")
ID = re.compile(r"[0-9]+")
# Bounded request budget per read (lookup + RSS pages), like rsrc's --max-requests.
MAX_REQUESTS = 8


class _Mismatch(base.SourceError):
    def __init__(self, message: str) -> None:
        super().__init__("url_mismatch", message)


class _Ambiguous(base.SourceError):
    def __init__(self, message: str) -> None:
        super().__init__("usage", message)


def _string(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    return value


def _number(value):
    if type(value) not in (int, str) or not re.fullmatch(r"[0-9]+", str(value)):
        raise ValueError
    return int(value)


def _utc(value):
    parsed = datetime.fromisoformat(_string(value))
    if parsed.tzinfo is None:
        raise ValueError
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _listing_text(row: dict) -> str | None:
    """Facts + description + what's-new, mirroring the rsrc listing renderer."""
    version = row.get("version")
    released = (row.get("releaseDate") or "").split("T", 1)[0]
    minimum_os = row.get("minimumOsVersion")
    facts = " · ".join(
        filter(
            None,
            (
                row.get("formattedPrice"),
                row.get("primaryGenreName"),
                version and f"Version {version}",
                released and f"Released {released}",
                minimum_os and f"Requires OS {minimum_os}",
            ),
        )
    )
    parts = [facts, row.get("description")]
    if notes := row.get("releaseNotes"):
        heading = f"What's new in {version}" if version else "What's new"
        parts.append(f"{heading}\n{notes}")
    return "\n\n".join(filter(None, parts)) or None


def _app_item(row: dict, country: str) -> dict:
    ident = str(_number(row["trackId"]))
    return {
        "id": ident,
        "url": row["trackViewUrl"],
        "title": _string(row["trackName"]),
        "author": _string(row["artistName"]),
        "source": "appstore",
        "engagement": {
            "rating": row.get("averageUserRating"),
            "ratings": row.get("userRatingCount"),
        },
        "raw": {"kind": "app", "country": country, "version": row.get("version")},
    }


def catalog(country: str, *, term: str | None = None, app_id: str | None = None, limit: int = 25):
    """Search (term) or lookup (app_id) the iTunes catalog; return (apps, rows_by_id)."""
    params: dict = {"entity": "software", "country": country}
    if app_id:
        path, params["id"] = "lookup", app_id
    else:
        path = "search"
        params.update(term=term, limit=limit)
    data = base.fetch_json(f"{ROOT}/{path}?{urlencode(params)}", limiter=_limiter)
    rows = data["results"]
    count = data["resultCount"]
    if not isinstance(rows, list) or type(count) is not int or count != len(rows):
        raise ValueError
    apps, listings = [], {}
    for row in rows:
        ident = str(_number(row["trackId"]))
        listings[ident] = row
        url = urlsplit(row["trackViewUrl"])
        match = APP_PATH.fullmatch(url.path)
        if (
            url.scheme != "https"
            or url.netloc != "apps.apple.com"
            or not match
            or match.groups() != (country, ident)
            or (app_id and ident != app_id)
        ):
            raise _Mismatch("App Store listing has a different ID or storefront")
        if row["kind"] not in DISPLAY_KIND:
            raise ValueError
        apps.append(_app_item(row, country))
    return apps, listings


def _review_item(app: dict, entry: dict) -> dict:
    ident = app["id"]
    country = app["raw"]["country"]
    link = urlsplit(entry["link"]["attributes"]["href"])
    if (
        link.netloc != "itunes.apple.com"
        or link.path != f"/{country}/review"
        or parse_qs(link.query).get("id") != [ident]
    ):
        raise _Mismatch("Review links to a different app or storefront")
    stars = _number(entry["im:rating"]["label"])
    if not 1 <= stars <= 5:
        raise ValueError
    version = entry.get("im:version", {}).get("label")
    if version is not None and not isinstance(version, str):
        raise ValueError
    return {
        "id": str(_number(entry["id"]["label"])),
        "title": _string(entry["title"]["label"]),
        "author": _string(entry["author"]["name"]["label"]),
        "published_at": _utc(entry["updated"]["label"]),
        "text": _string(entry["content"]["label"]),
        "url": f"{app['url'].split('?')[0]}?see-all=reviews",
        "source": "appstore",
        "engagement": {
            "rating": stars,
            "helpful_votes": _number(entry["im:voteSum"]["label"]),
            "total_votes": _number(entry["im:voteCount"]["label"]),
        },
        "raw": {
            "kind": "review",
            "app_id": ident,
            "country": country,
            "version": (version or "").strip() or None,
        },
    }


def _review_body(item: dict) -> str:
    """Body surfacing the review id, star rating and helpful votes, then the text."""
    engagement = item["engagement"]
    head = f"Review {item['id']} · rated {engagement['rating']}/5"
    if engagement.get("total_votes"):
        head += f" · {engagement['helpful_votes']:,} found this helpful"
    if item["raw"]["version"]:
        head += f" · version {item['raw']['version']}"
    return f"{head}\n\n{item['text']}"


def _feed_pattern(country: str, page: int, ident: str) -> str:
    """Regex the RSS feed's self-id must match (app, storefront, page; sort is Apple's)."""
    base_path = rf"{re.escape(ROOT)}/{country}/rss/customerreviews"
    return rf"{base_path}/page={page}/id={ident}/sortby=most[a-z]+/json"


def reviews(app: dict, sort: str, limit: int):
    """Read up to *limit* reviews for *app* from the RSS customer-review feed."""
    country, ident = app["raw"]["country"], app["id"]
    seen: set[str] = set()
    items: list[dict] = []
    for page in range(1, 11):
        if len(items) >= limit:
            break
        url = f"{ROOT}/{country}/rss/customerreviews/page={page}/id={ident}/sortby=most{sort}/json"
        feed = base.fetch_json(url, limiter=_limiter)["feed"]
        # Apple echoes its canonical (mostrecent) sort in the feed id; verify the
        # app, storefront and page are the ones we asked for, not the sort token.
        feed_id = feed["id"]["label"]
        if not re.fullmatch(_feed_pattern(country, page, ident), feed_id):
            raise _Mismatch("Apple RSS feed identifies a different app, country or page")
        links = {link["attributes"]["rel"]: link["attributes"]["href"] for link in feed["link"]}
        if not re.fullmatch(_feed_pattern(country, page, ident), links.get("self") or ""):
            raise _Mismatch("Review feed self link identifies a different app, country or page")
        if "entry" not in feed and (links.get("first") or links.get("last") or links.get("next")):
            last = re.fullmatch(
                rf"{re.escape(ROOT)}/{country}/rss/customerreviews/page=([1-9][0-9]*)/id={ident}/sortby=most{sort}/xml",
                (links.get("last") or "").split("?", 1)[0],
            )
            if not last or int(last[1]) >= page:
                raise ValueError
        rows = feed.get("entry", [])
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            raise ValueError
        added = 0
        for r in rows:
            item = _review_item(app, r)
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            items.append(item)
            added += 1
            if len(items) >= limit:
                return items
        if added == 0:
            break  # a page with no new reviews: end of feed
    return items


def _web_review_item(app: dict, row: dict) -> dict:
    """Map one apps.apple.com review row to the canonical review item."""
    attrs = row["attributes"]
    if not isinstance(attrs, dict):
        raise ValueError
    ident = app["id"]
    country = app["raw"]["country"]
    stars = _number(attrs["rating"])
    if not 1 <= stars <= 5:
        raise ValueError
    return {
        "id": str(_number(row["id"])),
        "title": _string(attrs["title"]),
        "author": _string(attrs["userName"]),
        "published_at": _utc(attrs["date"]),
        "text": _string(attrs["review"]),
        "url": f"https://apps.apple.com/{country}/app/id{ident}?see-all=reviews",
        "source": "appstore",
        "engagement": {"rating": stars, "helpful_votes": 0, "total_votes": 0},
        "raw": {"kind": "review", "app_id": ident, "country": country, "version": None},
    }


def web_reviews(app: dict, sort: str, limit: int) -> list[dict]:
    """Read reviews from the storefront web API when the RSS feed is empty."""
    country, ident = app["raw"]["country"], app["id"]
    items: list[dict] = []
    seen: set[str] = set()
    offset = 0
    for _page in range(MAX_REQUESTS):
        if len(items) >= limit:
            break
        url = (
            f"{APPS_API}/catalog/{country}/apps/{ident}/reviews"
            f"?platform=web&limit={WEB_REVIEWS_PAGE}&sort={sort}&offset={offset}"
        )
        for attempt in range(2):
            try:
                payload = base.fetch_json(url, limiter=_limiter, headers=WEB_HEADERS)
                break
            except base.SourceError as exc:
                # Apple throttles this endpoint with HTTP 429; one short retry helps.
                if exc.code != "rate_limited" or attempt == 1:
                    raise
                time.sleep(1.0)
        rows = payload.get("data")
        if not isinstance(rows, list):
            raise ValueError
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            item = _web_review_item(app, row)
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            items.append(item)
            if len(items) >= limit:
                return items
        if not rows or not payload.get("next"):
            break
        offset += len(rows)
    return items


def _resolve_read(target: str, country: str) -> tuple[str | None, str]:
    """Resolve a read target to (app_id, country); app_id None ⇒ a name (ambiguous)."""
    target = target.strip()
    if ID.fullmatch(target):
        return target, country
    if "://" in target or target.startswith("apps.apple.com/"):
        candidate = target if "://" in target else f"https://{target}"
        try:
            validate_url(candidate)
        except ValueError:
            raise base.SourceError("usage", "Expected a public apps.apple.com app URL") from None
        url = urlsplit(candidate)
        match = LINK_PATH.fullmatch(url.path)
        if not match or (url.scheme, url.netloc) != ("https", "apps.apple.com"):
            raise base.SourceError("usage", "Expected an apps.apple.com app URL")
        resolved = match[1] or country
        return match[2], resolved
    return None, country


def search_appstore(
    name: str, country: str = "us", max_results: int = 10
) -> SearchResponse | ErrorResponse:
    """Find App Store apps by name; returns apps with title, id, url and rating."""
    country = (country or "").lower()
    cap = DEPTH_LIMITS["appstore"]["default"]
    valid = (
        bool(name and name.strip())
        and bool(COUNTRY.fullmatch(country))
        and isinstance(max_results, int)
        and max_results >= 1
    )
    if not valid:
        return ErrorResponse(
            error="usage",
            details="Expected a name, a two-letter country and a positive max_results",
        )
    try:
        apps, _ = catalog(country, term=name.strip(), limit=min(max_results, cap))
    except base.SourceError as exc:
        return base.to_error_response(exc)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return ErrorResponse(
            error="upstream_error", details="Apple returned an unexpected listing format"
        )
    items = []
    for app in apps[: min(max_results, cap)]:
        rating = app["engagement"]["rating"]
        ratings = app["engagement"]["ratings"]
        head = f"App id {app['id']} · by {app['author']} · rated {rating}/5 by {ratings:,} users"
        items.append({**app, "text": head})
    return base.items_response(items, name.strip())


def _recent_key(item: dict) -> datetime:
    """Sort key ordering reviews newest-first by their UTC instant."""
    return datetime.fromisoformat(item["published_at"])


def read_appstore(
    url_or_id: str,
    country: str = "us",
    sort: str = "recent",
    max_reviews: int = 15,
) -> SearchResponse | ErrorResponse:
    """Read an app listing plus its customer reviews by numeric id or apps.apple.com URL."""
    country = (country or "").lower()
    cap = DEPTH_LIMITS["appstore"]["default"]
    if not COUNTRY.fullmatch(country):
        return ErrorResponse(error="usage", details="Expected a two-letter storefront country")
    if sort not in SORTS:
        return ErrorResponse(error="usage", details=f"Expected sort to be one of {SORTS}")
    if not isinstance(max_reviews, int) or max_reviews < 1:
        return ErrorResponse(error="usage", details="Expected a positive max_reviews")
    if not isinstance(url_or_id, str) or not url_or_id.strip():
        return ErrorResponse(
            error="usage", details="Expected a numeric app id or an apps.apple.com URL"
        )
    try:
        ident, resolved = _resolve_read(url_or_id, country)
        if ident is None:
            raise _Ambiguous(
                "Expected a numeric app id or an apps.apple.com URL for read; "
                "name reads are ambiguous"
            )
        limit = min(max_reviews, cap)
        apps, rows = catalog(resolved, app_id=ident)
        if not apps:
            reference = "gb" if resolved == "us" else "us"
            other, _ = catalog(reference, app_id=ident)
            if other:
                raise base.SourceError(
                    "not_found",
                    f"{other[0]['title']} ({ident}) is sold in {reference.upper()} "
                    f"but unavailable in {resolved.upper()}",
                )
            raise base.SourceError(
                "not_found",
                f"App {ident} not found in {resolved.upper()} or {reference.upper()}; "
                "worldwide availability unknown",
            )
        if len(apps) != 1:
            raise _Mismatch("Lookup returned multiple apps for one ID")
        app = apps[0]
        row = rows[app["id"]]
        app["text"] = _listing_text(row)
        listing_head = f"App id {app['id']} · {app['title']}"
        listing_body = f"{listing_head}\n\n{app['text']}" if app["text"] else listing_head
        items = [{**app, "text": listing_body}]
        found = reviews(app, sort, limit)
        if not found:
            # Apple's RSS customerreviews feed answers 200 with no entries; the
            # storefront web API still serves the app's reviews.
            found = web_reviews(app, sort, limit)
        if sort == "recent":
            found.sort(key=_recent_key, reverse=True)
        else:
            found.sort(key=lambda r: r["engagement"]["helpful_votes"], reverse=True)
        items.extend([{**r, "text": _review_body(r)} for r in found])
    except base.SourceError as exc:
        return base.to_error_response(exc)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return ErrorResponse(
            error="upstream_error",
            details="Apple returned an unexpected listing or review format",
        )
    query = f"{app['title']} ({app['id']}) reviews"
    return base.items_response(items, query)


def format_appstore_search_markdown(result: SearchResponse) -> str:
    """Render App Store search results (``search_appstore``) as markdown."""
    return format_search_response_markdown(result, "App Store", "apps")


def format_appstore_read_markdown(result: SearchResponse) -> str:
    """Render an App Store listing + reviews (``read_appstore``) as markdown."""
    return format_search_response_markdown(result, "App Store", "results")
