"""Tests for web_search_mcp.sources.appstore — Apple App Store search + review reader.

The iTunes search/lookup API and the RSS customer-review feed are stubbed via
``base.fetch_json`` (no real network); the fixtures are the oracle.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from web_search_mcp._models.responses import ErrorResponse, SearchResponse
from web_search_mcp.sources import appstore, base

FIXTURES = Path(__file__).parent / "fixtures/appstore"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def stub_fetch(monkeypatch, *pairs, record=None):
    """Map (url_substring, payload) pairs onto base.fetch_json.

    A payload that is a base.SourceError instance is raised instead of returned.
    """

    def fake(url, *, limiter=None, timeout=15.0, headers=None):
        if record is not None:
            record.append(url)
        for needle, payload in pairs:
            if needle in url:
                if isinstance(payload, base.SourceError):
                    raise payload
                return payload
        raise AssertionError(f"unexpected URL requested: {url}")

    monkeypatch.setattr(appstore.base, "fetch_json", fake)


def empty_rss_for_app():
    """An RSS review feed with no entries, matching the app fixture's id."""
    feed = load("rss")
    del feed["feed"]["entry"]
    for link in feed["feed"]["link"]:
        if link["attributes"]["rel"] not in ("self", "alternate", "id"):
            link["attributes"]["href"] = ""
    return feed


def no_dns(monkeypatch):
    """Skip real DNS resolution in validate_url for happy-path URL reads."""
    monkeypatch.setattr(appstore, "validate_url", lambda url, **_: url)


# --- search ---------------------------------------------------------------


def test_search_returns_apps_with_id_and_rating(monkeypatch):
    stub_fetch(monkeypatch, ("itunes.apple.com/search", load("app")))
    resp = appstore.search_appstore("Signal")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    (app,) = resp.results
    assert app.title == "Signal - Private Messenger"
    assert app.url == "https://apps.apple.com/us/app/signal-private-messenger/id874139669?uo=4"
    # id + rating are surfaced in the body
    assert "874139669" in app.body
    assert "4.72825" in app.body
    assert "1,117,753" in app.body


def test_search_builds_correct_query_url(monkeypatch):
    record = []
    stub_fetch(monkeypatch, ("itunes.apple.com/search", load("app")), record=record)
    appstore.search_appstore("Signal", country="gb", max_results=5)
    assert len(record) == 1
    url = record[0]
    assert url.startswith("https://itunes.apple.com/search?")
    assert "entity=software" in url and "country=gb" in url
    assert "term=Signal" in url and "limit=5" in url


def test_search_no_results_is_empty_response(monkeypatch):
    stub_fetch(monkeypatch, ("itunes.apple.com/search", load("missing")))
    resp = appstore.search_appstore("zzzz")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 0 and resp.results == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": ""},  # empty query
        {"name": "   "},  # blank query
        {"name": "Signal", "country": "usa"},  # not two letters
        {"name": "Signal", "country": ""},  # empty country
        {"name": "Signal", "max_results": 0},  # below 1
        {"name": "Signal", "max_results": -3},
    ],
)
def test_search_bad_inputs_return_usage_error(monkeypatch, kwargs):
    stub_fetch(monkeypatch)  # no network expected
    resp = appstore.search_appstore(**kwargs)
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_search_caps_max_results_to_depth_limit(monkeypatch):
    record = []
    stub_fetch(monkeypatch, ("itunes.apple.com/search", load("app")), record=record)
    appstore.search_appstore("Signal", max_results=999)
    assert "limit=" in record[0]
    limit = int(record[0].split("limit=")[1].split("&")[0])
    assert limit <= 15  # DEPTH_LIMITS['appstore']['default']


def test_search_maps_http_refusal_to_error_response(monkeypatch):
    stub_fetch(monkeypatch, ("itunes.apple.com/search", base.SourceError("rate_limited", "429")))
    resp = appstore.search_appstore("Signal")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"


def test_search_malformed_catalog_is_upstream_error(monkeypatch):
    stub_fetch(monkeypatch, ("itunes.apple.com/search", {"unexpected": True}))
    resp = appstore.search_appstore("Signal")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"


# --- read -----------------------------------------------------------------


def test_read_by_id_returns_listing_then_reviews(monkeypatch):
    record = []
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", load("rss")),
        record=record,
    )
    resp = appstore.read_appstore("874139669", max_reviews=2)
    assert isinstance(resp, SearchResponse)
    listing, first, second = resp.results
    assert listing.title == "Signal - Private Messenger"
    assert "874139669" in listing.body
    # review ids appear, stars + helpful votes surfaced
    assert "14813499075" in first.body and "14813319268" in second.body
    assert "5/5" in first.body
    # the lookup (not search) endpoint is used
    assert any("/lookup?" in u for u in record)
    assert not any("/search?" in u for u in record)


def test_read_sorts_recent_reviews_by_instant_with_fractional_seconds(monkeypatch):
    page = load("rss")
    for row, seconds in zip(page["feed"]["entry"], ("52.900", "52"), strict=False):
        row["updated"]["label"] = f"2026-11-20T10:25:{seconds}-07:00"
    stub_fetch(monkeypatch, ("/lookup?", load("app")), ("/rss/customerreviews", page))
    resp = appstore.read_appstore("874139669", max_reviews=2)
    assert [r.body.split()[1] for r in resp.results[1:]]  # sanity: bodies present
    assert "14813499075" in resp.results[1].body
    assert "14813319268" in resp.results[2].body


@pytest.mark.parametrize(
    "target",
    [
        "https://apps.apple.com/us/app/id874139669",
        "https://apps.apple.com/app/signal-private-messenger/id874139669",
        "https://apps.apple.com/us/app/signal-private-messenger/id874139669?uo=4",
    ],
)
def test_read_accepts_apps_apple_com_urls(monkeypatch, target):
    no_dns(monkeypatch)
    record = []
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", load("rss")),
        record=record,
    )
    resp = appstore.read_appstore(target, max_reviews=2)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3
    assert any("id=874139669" in u and "/lookup?" in u for u in record)


def test_read_by_name_is_usage_error(monkeypatch):
    stub_fetch(monkeypatch)  # no network: name lookups are not supported for read
    resp = appstore.read_appstore("Signal")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_private_or_unsupported_url_is_usage_error(monkeypatch):
    # validate_url runs for real: a literal loopback IP is rejected offline.
    resp = appstore.read_appstore("http://127.0.0.1/us/app/id874139669")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "usage"


def test_read_empty_feed_and_empty_web_api_returns_listing_without_reviews(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("wiki")),
        ("/rss/customerreviews", load("empty_feed")),
        ("apps.apple.com/api/apps", load("web_reviews_empty")),
    )
    resp = appstore.read_appstore("324715238")
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 1
    assert resp.results[0].title == "Wikipedia"
    assert "324715238" in resp.results[0].body


def test_read_xcode_mac_listing_and_review(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("xcode")),
        ("/rss/customerreviews", load("xcode_rss")),
    )
    resp = appstore.read_appstore("497799835", max_reviews=1)
    listing, review = resp.results
    assert listing.title == "Xcode" and "497799835" in listing.body
    assert "14827314337" in review.body and "5/5" in review.body


def test_read_review_with_empty_version_does_not_sink_page(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("mapstr")),
        ("/rss/customerreviews", load("mapstr_rss")),
    )
    resp = appstore.read_appstore("917288465", max_reviews=2)
    assert isinstance(resp, SearchResponse)
    assert "14776919824" in resp.results[1].body
    assert "14351344893" in resp.results[2].body


def test_read_caps_reviews_to_requested_max(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", load("rss")),
    )
    resp = appstore.read_appstore("874139669", max_reviews=1)
    assert resp.total_results == 2  # listing + 1 review
    assert "14813499075" in resp.results[1].body


@pytest.mark.parametrize(
    "stage,expected",
    [
        ("catalog", "url_mismatch"),  # lookup returned a different app id
        ("feed", "url_mismatch"),  # feed id disagrees with the requested url
        ("review", "url_mismatch"),  # review links to a different app
        ("shape", "upstream_error"),  # no entry list at all
    ],
)
def test_read_identity_and_format_drift_fail_closed(monkeypatch, stage, expected):
    app = load("app")
    feed = load("rss")
    if stage == "catalog":
        pairs = [("/lookup?", load("wiki")), ("/rss/customerreviews", feed)]
    else:
        pairs = [("/lookup?", app), ("/rss/customerreviews", feed)]
        if stage == "feed":
            feed["feed"]["id"]["label"] += "x"
        elif stage == "review":
            feed["feed"]["entry"][1]["link"]["attributes"]["href"] += "&id=1"
        else:
            feed["feed"]["entry"] = "not-a-list"
    stub_fetch(monkeypatch, *pairs)
    resp = appstore.read_appstore("874139669")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == expected


def test_read_unknown_app_is_not_found(monkeypatch):
    stub_fetch(monkeypatch, ("/lookup?", load("missing")))
    resp = appstore.read_appstore("874139669")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "not_found"


def test_read_falls_back_to_web_reviews_when_rss_feed_is_empty(monkeypatch):
    record = []
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", empty_rss_for_app()),
        ("apps.apple.com/api/apps", load("web_reviews")),
        record=record,
    )
    resp = appstore.read_appstore("874139669", max_reviews=2)
    assert isinstance(resp, SearchResponse)
    listing, first, second = resp.results
    assert listing.title == "Signal - Private Messenger"
    assert first.title == "😊❤️"
    assert "5/5" in first.body
    assert second.title != first.title
    web_urls = [u for u in record if "apps.apple.com/api/apps" in u]
    assert len(web_urls) == 1
    assert "sort=recent" in web_urls[0] and "limit=20" in web_urls[0]


def test_read_web_reviews_follows_next_page_and_sorts(monkeypatch):
    page1 = load("web_reviews")
    page2 = {"data": [page1["data"][0]]}  # duplicate id is skipped
    calls = {"n": 0}

    def fake(url, *, limiter=None, timeout=15.0, headers=None):
        if "/lookup?" in url:
            return load("app")
        if "/rss/customerreviews" in url:
            return empty_rss_for_app()
        calls["n"] += 1
        return page1 if calls["n"] == 1 else page2

    monkeypatch.setattr(appstore.base, "fetch_json", fake)
    resp = appstore.read_appstore("874139669", sort="helpful", max_reviews=5)
    assert isinstance(resp, SearchResponse)
    # listing + 3 unique reviews; the duplicate on page 2 is dropped
    assert resp.total_results == 4


def test_read_web_reviews_retries_rate_limit_once(monkeypatch):
    monkeypatch.setattr(appstore.time, "sleep", lambda _s: None)
    calls = {"n": 0}

    def fake(url, *, limiter=None, timeout=15.0, headers=None):
        if "/lookup?" in url:
            return load("app")
        if "/rss/customerreviews" in url:
            return empty_rss_for_app()
        calls["n"] += 1
        if calls["n"] == 1:
            raise base.SourceError("rate_limited", "429")
        return load("web_reviews")

    monkeypatch.setattr(appstore.base, "fetch_json", fake)
    resp = appstore.read_appstore("874139669", max_reviews=2)
    assert isinstance(resp, SearchResponse)
    assert resp.total_results == 3
    assert calls["n"] == 2


def test_read_web_reviews_bad_payload_is_upstream_error(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", empty_rss_for_app()),
        ("apps.apple.com/api/apps", {"unexpected": True}),
    )
    resp = appstore.read_appstore("874139669")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "upstream_error"


def test_read_feed_refusal_maps_to_error_response(monkeypatch):
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", base.SourceError("rate_limited", "429")),
    )
    resp = appstore.read_appstore("874139669")
    assert isinstance(resp, ErrorResponse)
    assert resp.error == "rate_limited"


@pytest.mark.parametrize("sort", ["recent", "helpful"])
def test_read_accepts_both_sorts(monkeypatch, sort):
    record = []
    stub_fetch(
        monkeypatch,
        ("/lookup?", load("app")),
        ("/rss/customerreviews", load("rss")),
        record=record,
    )
    resp = appstore.read_appstore("874139669", sort=sort, max_reviews=2)
    assert isinstance(resp, SearchResponse)
    assert f"sortby=most{sort}" in record[-1]


def test_read_bad_sort_and_country_are_usage_errors(monkeypatch):
    stub_fetch(monkeypatch)
    for kwargs in ({"sort": "bogus"}, {"country": "usa"}):
        resp = appstore.read_appstore("874139669", **kwargs)
        assert isinstance(resp, ErrorResponse)
        assert resp.error == "usage"
