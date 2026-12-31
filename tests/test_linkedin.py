"""Regression tests for LinkedIn page parsing.

These guard the fix for a bug where Jina Reader markdown (which uses real
newlines) was parsed with ``\\n`` inside raw-string regexes, so patterns
matched the literal two-character sequence ``\n`` instead of a line break.
That caused name/headline/location/about extraction to capture an entire
document instead of the intended field.
"""

from __future__ import annotations

from web_search_mcp.social.linkedin import client

JINA_PROFILE = """# Jane Doe

Headline: Staff ML Engineer at Acme

Location: San Francisco, CA

About: Jane builds recommendation systems and has led the infra team since 2021.

Summary: Former researcher focused on NLP.
"""


def test_parse_linkedin_page_extracts_name_only() -> None:
    result = client._parse_linkedin_page("Title: Jane Doe", "https://www.linkedin.com/in/janedoe")
    assert result.get("name") == "Jane Doe"


def test_parse_linkedin_page_extracts_all_fields() -> None:
    result = client._parse_linkedin_page(JINA_PROFILE, "https://www.linkedin.com/in/janedoe")

    # Name must not swallow the rest of the document.
    assert result.get("name") == "Jane Doe"
    assert "\n" not in result.get("name", "")
    # Headline/location are real single-line fields.
    assert result.get("headline") == "Staff ML Engineer at Acme"
    assert result.get("location") == "San Francisco, CA"
    # About grabs the first paragraph only (stops at the blank line).
    assert result.get("about") == (
        "Jane builds recommendation systems and has led the infra team since 2021."
    )
    assert "Former researcher" not in result.get("about", "")


def test_parse_linkedin_page_empty_returns_empty_dict() -> None:
    assert client._parse_linkedin_page("", "https://www.linkedin.com/in/janedoe") == {}


def test_parse_linkedin_page_posts_preview_splits_on_real_newlines() -> None:
    url = "https://www.linkedin.com/posts/janedoe_123"
    content = (
        "Title: A post\n\nWe launched a new model today.\nIt is fast and small."
        "\n\nRead more at our blog."
    )
    result = client._parse_linkedin_page(content, url)
    preview = result.get("content_preview", "")
    # Newlines must split into discrete lines, not one blob with literal \n.
    assert "\n" in content  # sanity: source uses real newlines
    assert "launched a new model today." in preview
    assert "It is fast and small." in preview


# ── Client function tests ───────────────────────────────────────────────────


def test_build_ddg_query_known_content_types() -> None:
    assert (
        client._build_ddg_query("data engineer", "people") == "site:linkedin.com/in/ data engineer"
    )
    assert client._build_ddg_query("acme", "companies") == "site:linkedin.com/company/ acme"
    assert client._build_ddg_query("python", "posts") == "site:linkedin.com/posts/ python"
    assert client._build_ddg_query("ml", "articles") == "site:linkedin.com/pulse/ ml"
    assert client._build_ddg_query("jobs", "jobs") == "site:linkedin.com/jobs/ jobs"


def test_parse_search_result_company_pattern() -> None:
    item = client._parse_search_result(
        title="Acme Corp - LinkedIn",
        url="https://www.linkedin.com/company/acme",
        body="Acme Corp is a tech company.",
        query="acme",
        index=0,
    )
    assert item["name"] == "Acme Corp"
    assert item["content_type"] == "companies"


def test_parse_search_result_job_pattern() -> None:
    item = client._parse_search_result(
        title="Software Engineer at Google - LinkedIn",
        url="https://www.linkedin.com/jobs/software-engineer-google",
        body="Join Google as a software engineer.",
        query="software engineer",
        index=1,
    )
    assert item["content_type"] == "jobs"
    assert (
        "Software Engineer at Google" in item["name"]
        or item["name"] == "Software Engineer at Google"
    )


def test_parse_linkedin_page_posts_content_preview_branch() -> None:
    url = "https://www.linkedin.com/posts/janedoe_abc123"
    content = (
        "Title: Great post\n\n"
        "We just launched our new product.\n"
        "It is amazing and fast.\n"
        "Read more on our blog."
    )
    result = client._parse_linkedin_page(content, url)
    assert result.get("content_type") == "posts"
    assert "content_preview" in result
    preview = result["content_preview"]
    assert "launched our new product" in preview
    assert "It is amazing and fast." in preview


def test_search_via_ddg_retries_after_bad_urls(monkeypatch) -> None:
    calls: list[str] = []
    replies = [
        [{"title": "X", "href": "/go/v1/abc", "body": ""}],
        [
            {
                "title": "Jane Doe - LinkedIn",
                "href": "https://www.linkedin.com/in/janedoe",
                "body": "Engineer",
            }
        ],
    ]

    class FakeDDGS:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def text(self, query: str, max_results: int):
            calls.append(query)
            return replies[len(calls) - 1]

    monkeypatch.setattr(client, "DDGS", FakeDDGS)
    monkeypatch.setattr(client, "_DDG_RETRY_DELAY", 0)

    items = client._search_via_ddg("network automation", "people", 5)

    assert len(calls) == 2
    assert len(items) == 1
    assert items[0]["url"] == "https://www.linkedin.com/in/janedoe"


def test_search_via_ddg_raises_when_ddg_always_errors(monkeypatch) -> None:
    class FailingDDGS:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def text(self, query: str, max_results: int):
            raise RuntimeError("DDG blocked")

    monkeypatch.setattr(client, "DDGS", FailingDDGS)
    monkeypatch.setattr(client, "_DDG_RETRY_DELAY", 0)

    try:
        client._search_via_ddg("network automation", "posts", 5)
    except RuntimeError as exc:
        assert "DDG blocked" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_search_via_exa_keeps_linkedin_urls_only(monkeypatch) -> None:
    from web_search_mcp._models import SearchResult, build_search_response
    from web_search_mcp.search import exa

    def fake_exa_search(**kwargs):
        assert kwargs["domain"] == "linkedin.com"
        return build_search_response(
            [
                SearchResult(
                    title="Jane Doe - LinkedIn",
                    href="https://www.linkedin.com/in/janedoe",
                    url="https://www.linkedin.com/in/janedoe",
                ),
                SearchResult(
                    title="Not LinkedIn",
                    href="https://example.com/jane",
                    url="https://example.com/jane",
                ),
            ],
            kwargs["query"],
        )

    monkeypatch.setattr(exa, "exa_search", fake_exa_search)

    items = client._search_via_exa("network automation", "all", 5)

    assert len(items) == 1
    assert items[0]["url"] == "https://www.linkedin.com/in/janedoe"
    assert items[0]["content_type"] == "people"


def test_search_via_exa_returns_empty_on_error(monkeypatch) -> None:
    from web_search_mcp.search import exa

    def failing_exa_search(**_kwargs):
        raise RuntimeError("Exa down")

    monkeypatch.setattr(exa, "exa_search", failing_exa_search)

    assert client._search_via_exa("network automation", "all", 5) == []


def test_search_linkedin_falls_back_to_exa_when_ddg_errors(monkeypatch) -> None:
    def failing_ddg(*_args, **_kwargs):
        raise RuntimeError("DDG blocked")

    exa_items = [
        {
            "id": "LI1",
            "name": "Jane Doe",
            "headline": "Engineer",
            "snippet": "",
            "url": "https://www.linkedin.com/in/janedoe",
            "content_type": "people",
            "relevance": 1.0,
            "why_relevant": "LinkedIn people: Jane Doe",
            "engagement": {},
        }
    ]
    monkeypatch.setattr(client, "_search_via_ddg", failing_ddg)
    monkeypatch.setattr(client, "_search_via_exa", lambda *_a, **_k: exa_items)
    monkeypatch.setattr(client, "enrich_linkedin_results", lambda results, depth: results)

    items = client.search_linkedin("network automation", "people", 5)

    assert len(items) == 1
    assert items[0]["url"] == "https://www.linkedin.com/in/janedoe"


def test_search_linkedin_falls_back_to_exa_on_empty_ddg(monkeypatch) -> None:
    monkeypatch.setattr(client, "_search_via_ddg", lambda *_a, **_k: [])
    monkeypatch.setattr(
        client,
        "_search_via_exa",
        lambda *_a, **_k: [
            {
                "id": "LI1",
                "name": "Jane Doe",
                "headline": "Engineer",
                "snippet": "",
                "url": "https://www.linkedin.com/in/janedoe",
                "content_type": "people",
                "relevance": 1.0,
                "why_relevant": "LinkedIn people: Jane Doe",
                "engagement": {},
            }
        ],
    )
    monkeypatch.setattr(client, "enrich_linkedin_results", lambda results, depth: results)

    items = client.search_linkedin("network automation", "people", 5)

    assert len(items) == 1


def test_search_linkedin_reraises_when_exa_also_empty(monkeypatch) -> None:
    def failing_ddg(*_args, **_kwargs):
        raise RuntimeError("DDG blocked")

    monkeypatch.setattr(client, "_search_via_ddg", failing_ddg)
    monkeypatch.setattr(client, "_search_via_exa", lambda *_a, **_k: [])

    try:
        client.search_linkedin("network automation", "people", 5)
    except RuntimeError as exc:
        assert "DDG blocked" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_parse_linkedin_page_articles_content_preview_branch() -> None:
    url = "https://www.linkedin.com/pulse/hello-world"
    content = (
        "Title: An Article\n\n"
        "This is a great article about ML.\n"
        "It covers everything you need to know."
    )
    result = client._parse_linkedin_page(content, url)
    assert result.get("content_type") == "articles"
    assert "content_preview" in result
    assert "great article about ML" in result["content_preview"]
