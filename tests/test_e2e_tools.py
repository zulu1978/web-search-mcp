"""End-to-end tests for all MCP tool implementations.

Calls each tool's underlying implementation function directly (bypassing
the MCP stdio transport layer) to verify they return correct response
types and non-empty results under real network conditions.
"""

from __future__ import annotations

import sys
import time

from web_search_mcp._models import PageResponse, SearchResponse

# ── results tracking ───────────────────────────────────────────────────────

results: list[dict] = []


def _record(name: str, status: str, detail: str) -> None:
    results.append({"tool": name, "status": status, "detail": detail[:300] if detail else ""})


def _check(name: str, ok: bool, detail: str, warn_if_fail: bool = False) -> None:
    if ok:
        _record(name, "PASS", detail)
    elif warn_if_fail:
        _record(name, "WARN", detail)
    else:
        _record(name, "FAIL", detail)


# ═══════════════════════════════════════════════════════════════════════════
#  1. search_web
# ═══════════════════════════════════════════════════════════════════════════


def test_search_web() -> None:
    from web_search_mcp._models.requests import SearchRequest
    from web_search_mcp.search.ddg import ddg_search

    req = SearchRequest(query="Python programming", max_results=2)
    result = ddg_search(req)
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"results={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_web", ok, detail)


def test_search_web_exa() -> None:
    from web_search_mcp.search.exa import exa_search

    result = exa_search(query="Python programming", max_results=2)
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"results={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_web_exa", ok, detail, warn_if_fail=True)


def test_search_web_provider_ddg() -> None:
    from web_search_mcp._models.requests import SearchRequest
    from web_search_mcp.search.ddg import ddg_search

    req = SearchRequest(query="Python programming", max_results=2, provider="ddg")
    result = ddg_search(req)
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"results={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_web_ddg_provider", ok, detail)


def test_search_web_ddg_news() -> None:
    from web_search_mcp._models.requests import SearchRequest
    from web_search_mcp.search.ddg import ddg_search

    req = SearchRequest(query="Python 3.13 release", max_results=2, search_type="news")
    result = ddg_search(req)
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"results={result.total_results}, search_type={result.search_type}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_web_ddg_news", ok, detail)


# ═══════════════════════════════════════════════════════════════════════════
#  2. fetch_page
# ═══════════════════════════════════════════════════════════════════════════


def test_fetch_page() -> None:
    from web_search_mcp.search.ddg import fetch_page as _fetch_func

    result = _fetch_func("https://example.com", max_length=500)
    if isinstance(result, PageResponse):
        ok = len(result.content) > 0 and "example" in result.content.lower()
        _check("fetch_page", ok, f"len={result.length}")
    else:
        err = getattr(result, "error", str(result))
        _check("fetch_page", False, f"ErrorResponse: {err}")


# ═══════════════════════════════════════════════════════════════════════════
#  4. search_hackernews
# ═══════════════════════════════════════════════════════════════════════════


def test_search_hackernews() -> None:
    from web_search_mcp.social.hackernews import search_hackernews

    items = search_hackernews("MCP server", depth="quick")
    ok = len(items) > 0
    _check("search_hackernews", ok, f"stories={len(items)}", warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  5. search_github
# ═══════════════════════════════════════════════════════════════════════════


def test_search_github() -> None:
    from web_search_mcp.social.github import search_github

    items = search_github("uv package manager", depth="quick")
    ok = len(items) > 0
    _check("search_github", ok, f"items={len(items)}", warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  6. search_x
# ═══════════════════════════════════════════════════════════════════════════


def test_search_x() -> None:
    from web_search_mcp.social.x import search_x

    items = search_x("hello world", depth="quick")
    # X returns error items (XERR) when not authenticated — still means the code runs
    ok = isinstance(items, list)
    _check("search_x", ok, f"items={len(items)} (may need AUTH_TOKEN+CT0)", warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  7. fetch_github_thread / fetch_github_comments
# ═══════════════════════════════════════════════════════════════════════════


def test_fetch_github_thread() -> None:
    from web_search_mcp._models.responses import ErrorResponse
    from web_search_mcp.social.github import fetch_github_thread_impl

    # Test with valid URL - may return string or ErrorResponse depending on gh availability
    result = fetch_github_thread_impl("https://github.com/astral-sh/uv/issues/1")
    ok = isinstance(result, (str, ErrorResponse))
    _check("fetch_github_thread", ok, f"type={type(result).__name__}", warn_if_fail=True)

    # Test with nonexistent issue - should return ErrorResponse with error="not_found"
    result = fetch_github_thread_impl("https://github.com/owner/repo/issues/999999999")
    ok = isinstance(result, ErrorResponse) and result.error == "not_found"
    _check(
        "fetch_github_thread_not_found",
        ok,
        f"error={getattr(result, 'error', 'N/A')}",
        warn_if_fail=True,
    )


def test_fetch_github_comments() -> None:
    from web_search_mcp.social.github import fetch_github_comments_impl

    result = fetch_github_comments_impl("https://github.com/astral-sh/uv/issues/1")
    # REST-based, works unauthenticated; empty list on rate limit
    ok = isinstance(result, list)
    _check(
        "fetch_github_comments",
        ok,
        f"comments={len(result) if isinstance(result, list) else 'error'}",
        warn_if_fail=True,
    )


# ═══════════════════════════════════════════════════════════════════════════
#  8. search_arxiv
# ═══════════════════════════════════════════════════════════════════════════


def test_search_arxiv() -> None:
    from web_search_mcp.tools.arxiv import _search_arxiv

    items = _search_arxiv("transformer attention", max_results=3)
    ok = isinstance(items, list) and len(items) > 0
    _check("search_arxiv", ok, f"papers={len(items) if isinstance(items, list) else 'error'}")


# ═══════════════════════════════════════════════════════════════════════════
#  9. search_wikipedia
# ═══════════════════════════════════════════════════════════════════════════


def test_search_wikipedia() -> None:
    from web_search_mcp.tools.wikipedia import wikipedia_search_tool

    result = wikipedia_search_tool("Python programming language", max_results=3)
    ok = isinstance(result, str) and "Wikipedia" in result and "Python" in result
    _check("search_wikipedia", ok, f"len={len(result) if isinstance(result, str) else 'error'}")


def test_search_wikipedia_empty_query() -> None:
    from web_search_mcp._models.responses import ErrorResponse
    from web_search_mcp.tools.wikipedia import wikipedia_search_tool

    result = wikipedia_search_tool("", max_results=3)
    if isinstance(result, ErrorResponse):
        ok = result.error == "usage"
        detail = f"error={result.error}"
    else:
        ok = False
        detail = f"unexpected type: {type(result).__name__}"
    _check("search_wikipedia_empty_query", ok, detail)


# ═══════════════════════════════════════════════════════════════════════════
#  10. search_digg
# ═══════════════════════════════════════════════════════════════════════════


def test_search_digg() -> None:
    from web_search_mcp.tools.digg import digg_search_tool

    result = digg_search_tool(
        query="AI agents", max_results=3, depth="quick", response_format="json"
    )
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"clusters={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"{type(result).__name__} (needs digg-pp-cli)"
    )
    _check("search_digg", ok, detail, warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  11. search_techmeme
# ═══════════════════════════════════════════════════════════════════════════


def test_search_techmeme() -> None:
    from web_search_mcp.tools.techmeme import techmeme_search_tool

    result = techmeme_search_tool(
        query="Apple WWDC", max_results=3, depth="quick", response_format="json"
    )
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"records={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"{type(result).__name__} (needs techmeme-pp-cli)"
    )
    _check("search_techmeme", ok, detail, warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  12. search_polymarket
# ═══════════════════════════════════════════════════════════════════════════


def test_search_polymarket() -> None:
    from web_search_mcp.tools.polymarket import polymarket_search_tool

    result = polymarket_search_tool(
        query="US election", max_results=3, depth="quick", response_format="json"
    )
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"events={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_polymarket", ok, detail, warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  13. search_linkedin
# ═══════════════════════════════════════════════════════════════════════════


def test_search_linkedin() -> None:
    from web_search_mcp.social.linkedin import linkedin_search_tool

    result = linkedin_search_tool(
        query="machine learning engineer", max_results=3, depth="quick", response_format="json"
    )
    ok = isinstance(result, SearchResponse) and len(result.results) > 0
    detail = (
        f"results={result.total_results}"
        if isinstance(result, SearchResponse)
        else f"type={type(result).__name__}"
    )
    _check("search_linkedin", ok, detail, warn_if_fail=True)


# ═══════════════════════════════════════════════════════════════════════════
#  main
# ═══════════════════════════════════════════════════════════════════════════


def main() -> int:
    tests = [
        ("search_web", test_search_web),
        ("search_web_exa", test_search_web_exa),
        ("search_web_ddg_provider", test_search_web_provider_ddg),
        ("search_web_ddg_news", test_search_web_ddg_news),
        ("fetch_page", test_fetch_page),
        ("search_hackernews", test_search_hackernews),
        ("search_github", test_search_github),
        ("search_x", test_search_x),
        ("fetch_github_thread", test_fetch_github_thread),
        ("fetch_github_comments", test_fetch_github_comments),
        ("search_arxiv", test_search_arxiv),
        ("search_wikipedia", test_search_wikipedia),
        ("search_wikipedia_empty_query", test_search_wikipedia_empty_query),
        ("search_digg", test_search_digg),
        ("search_techmeme", test_search_techmeme),
        ("search_polymarket", test_search_polymarket),
        ("search_linkedin", test_search_linkedin),
    ]

    print("=" * 72)
    print("  OmniSearch — End-to-End Tool Tests")
    print(f"  Started: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 72)
    print()

    for name, fn in tests:
        try:
            fn()
        except Exception as e:
            results.append({"tool": name, "status": "ERROR", "detail": str(e)[:300]})

        # Show result inline
        r = results[-1]
        icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "ERROR": "💥"}.get(r["status"], "❓")
        print(f"  {icon}  {r['tool']:25s}  {r['status']:5s}  {r['detail'][:100]}")

    print()
    print("-" * 72)

    passed = sum(1 for r in results if r["status"] == "PASS")
    warned = sum(1 for r in results if r["status"] == "WARN")
    failed = sum(1 for r in results if r["status"] in ("FAIL", "ERROR"))
    total = passed + warned + failed
    print(f"  Total: {total}  |  ✅ Pass: {passed}  |  ⚠️ Warn: {warned}  |  ❌ Fail: {failed}")
    print("=" * 72)

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
