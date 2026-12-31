"""OmniSearch Server.

Provides comprehensive web search functionality through the Model Context Protocol.
Supports DuckDuckGo, Exa, arXiv, Wikipedia, GitHub, LinkedIn, X/Twitter,
Hacker News, Digg, Techmeme, and Polymarket search via the FastMCP framework.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any, Literal

from fastmcp import FastMCP
from fastmcp.server.middleware.caching import (
    CallToolSettings,
    ListToolsSettings,
    ResponseCachingMiddleware,
)
from fastmcp.server.middleware.error_handling import ErrorHandlingMiddleware
from fastmcp.server.middleware.logging import LoggingMiddleware
from fastmcp.server.middleware.rate_limiting import RateLimitingMiddleware
from fastmcp.server.middleware.timing import TimingMiddleware
from fastmcp.tools import ToolResult
from mcp.types import TextContent

# Optional: TasksExtension for background execution (requires fastmcp[tasks])
try:
    from fastmcp_tasks import TasksExtension  # type: ignore[import-not-found]

    TASKS_AVAILABLE = True
except ImportError:
    TASKS_AVAILABLE = False

from ._config.limits import DEPTH_LIMITS

# Lazy imports - heavy dependencies loaded on first use
from ._models import ErrorResponse, FetchOutputFormat, SearchRequest, SearchResponse
from ._models.types import Depth, ResponseFormat
from ._utils import format_error

# SortCriterion used in type hints - defined locally to avoid importing from tools.arxiv

SortCriterion = Literal["relevance", "submitted_date", "updated_date"]

# ─────────────────────────────────────────────────────────────
# Lazy import helper
# ─────────────────────────────────────────────────────────────


def _lazy_import(module_path: str, name: str) -> Any:
    """Lazily import *name* from *module_path* so the server stays importable
    even while a module is being added. The import resolves at call time."""
    module = importlib.import_module(module_path)
    return getattr(module, name)


def _structured_dict(value: Any) -> dict[str, Any] | None:
    """Normalize a tool's ``structured_content`` to a ``dict`` or ``None``.

    FastMCP 4.2.x requires ``structured_content`` to be ``dict | None``;
    several tools passed a raw list or a markdown string, which the output
    schema rejects at the MCP boundary (``structured_content must be a dict
    or None``). Wrap non-dict values so the data is still returned — lists as
    ``{"results": [...]}``, strings as ``{"content": "..."}`` — while dicts
    pass through unchanged.
    """
    if value is None or isinstance(value, dict):
        return value
    if isinstance(value, list):
        return {"results": value}
    if isinstance(value, str):
        return {"content": value}
    return {"data": value}


_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("%(levelname)-8s %(name)s %(message)s"))
_logger = logging.getLogger("web-search-mcp")
_logger.addHandler(_handler)
_logger.setLevel(logging.DEBUG)


def _error_tool_result(error_resp: ErrorResponse, meta: dict[str, Any]) -> ToolResult:
    """Build the standard ``is_error=True`` ``ToolResult`` from an ``ErrorResponse``.

    Every MCP tool returns the same shape on failure: a ``TextContent`` of
    ``f"Error: {error} - {details}"``, a ``structured_content`` error dict, and
    ``is_error=True``. Centralizing this keeps the per-tool error returns DRY.
    """
    return ToolResult(
        content=[
            TextContent(type="text", text=f"Error: {error_resp.error} - {error_resp.details}")
        ],
        structured_content={"error": error_resp.error, "details": error_resp.details},
        meta=meta | {"success": False},
        is_error=True,
    )


mcp = FastMCP("OmniSearch")

# ─────────────────────────────────────────────────────────────
# Middleware stack (order matters: inbound first)
# ─────────────────────────────────────────────────────────────
mcp.add_middleware(ErrorHandlingMiddleware(include_traceback=True, transform_errors=False))
mcp.add_middleware(RateLimitingMiddleware(max_requests_per_second=30))
mcp.add_middleware(TimingMiddleware())
mcp.add_middleware(LoggingMiddleware())
mcp.add_middleware(
    ResponseCachingMiddleware(
        call_tool_settings=CallToolSettings(
            ttl=300,  # 5 minutes for search tool results
            included_tools=[
                "search_web",
                "fetch_page",
                "search_hackernews",
                "search_github",
                "fetch_github_comments",
                "fetch_github_thread",
                "search_x",
                "search_linkedin",
                "search_arxiv",
                "search_wikipedia",
                "search_digg",
                "search_techmeme",
                "search_polymarket",
                "search_reddit",
                "search_tiktok",
                "search_youtube",
                "search_appstore",
            ],
        ),
        list_tools_settings=ListToolsSettings(ttl=60),
    )
)

# ─────────────────────────────────────────────────────────────
# Optional: Background tasks for long-running operations (requires async functions)
# ─────────────────────────────────────────────────────────────
if TASKS_AVAILABLE:
    mcp.add_extension(TasksExtension())
    _logger.info("TasksExtension registered - background tasks available for async tools")
else:
    _logger.debug("fastmcp[tasks] not installed - background tasks unavailable")

# ─────────────────────────────────────────────────────────────
# DuckDuckGo tools — fast, free, raw data
# Best for: quick lookups, high-volume searches, pagination
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_web",
    annotations={
        "title": "Search the web via DuckDuckGo or Exa",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_web(
    query: str,
    max_results: int = 5,
    search_type: Literal["text", "news"] = "text",
    time_range: str | None = None,
    region: str | None = None,
    domain: str | None = None,
    response_format: ResponseFormat = "markdown",
    provider: Literal["auto", "ddg", "exa"] = "auto",
) -> ToolResult:
    """Search the web via DuckDuckGo or Exa — fast, free, returns structured results.

    Role: Discovery. Use this as your first-pass search for broad coverage.
    Workflow: Feed results into fetch_page to get full page content.

    Args:
        query: Search query string
        max_results: Max number of results to return (default 5)
        search_type: Type of search ('text' or 'news').
        time_range: Time filter ('d', 'w', 'm', 'y') or None.
        region: Geographic region (e.g. 'us-en', 'uk-en'). DDG: passed directly.
            Exa: converts to two-letter ISO country code (user_location).
        domain: Optional domain to scope results (e.g. 'docs.python.org').
            DDG: adds a site: prefix. Exa: maps to include_domains.
        response_format: Output format - 'markdown' for human-readable, 'json' for structured data
        provider: Search provider ('auto', 'ddg', 'exa'). Default 'auto' tries
            DuckDuckGo first, falls back to Exa if DDG returns an error.

    Returns:
        ToolResult with:
        - content: Markdown-formatted search results (human-readable)
        - structured_content: SearchResponse model dump (structured data)
        - meta: Provider used, latency info

    Examples:
        - "Latest NVIDIA H200 benchmarks"
        - "How to install uv on macOS"
        - "asyncio event loop" with domain="docs.python.org"
        - "useEffect cleanup" with domain="react.dev"

    Error Handling:
        - 429 Too Many Requests: Try reducing max_results or wait 60s.
        - Empty Results: Try a more general query or change search_type.

    """
    try:
        effective_query = f"site:{domain} {query}" if domain else query

        req = SearchRequest(
            query=effective_query,
            search_type=search_type,
            max_results=max_results,
            time_range=time_range,
            region=region,
            provider=provider,
            response_format=response_format,
        )

        def _run_ddg() -> SearchResponse | ErrorResponse:
            return _lazy_import("web_search_mcp.search.ddg", "ddg_search")(req)

        def _run_exa() -> SearchResponse | ErrorResponse:
            return _lazy_import("web_search_mcp.search.exa", "exa_search")(
                query=query,
                max_results=max_results,
                search_type=search_type,
                time_range=time_range,
                region=region,
                domain=domain,
            )

        if provider == "ddg":
            result = _run_ddg()
        elif provider == "exa":
            result = _run_exa()
        else:  # "auto"
            result = _run_ddg()
            if isinstance(result, ErrorResponse) or (
                isinstance(result, SearchResponse) and result.total_results == 0
            ):
                _logger.info("DDG returned no results for %r; falling back to Exa", query)
                result = _run_exa()

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"provider": provider})

        markdown_content = _lazy_import(
            "web_search_mcp.search.ddg", "format_search_results_markdown"
        )(result)
        provider_used = (
            "ddg"
            if provider == "ddg" or (provider == "auto" and result.total_results > 0)
            else "exa"
        )

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={
                "provider": provider_used,
                "success": True,
                "total_results": result.total_results,
            },
        )
    except Exception as e:
        _logger.exception("Search failed")
        error_resp = format_error(
            "Search failed",
            f"{e}. Try reducing max_results, switching search_type, "
            "or using a more specific query.",
        )
        return _error_tool_result(error_resp, {"provider": provider})


@mcp.tool(
    name="fetch_page",
    annotations={
        "title": "Extract text content from a URL",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def fetch_page(
    url: str,
    output_format: FetchOutputFormat = "txt",
    include_metadata: bool = False,
    include_tables: bool = False,
    deduplicate: bool = True,
    max_length: int = 15000,
    timeout: int = 30,
) -> ToolResult:
    """Extract clean text content from a URL.

    Role: Content retrieval. Use this after search_web to read the full
    page content of a search result. Also works standalone for known URLs.
    Workflow: search_web → pick a URL → fetch_page to get the text.

    Args:
        url: The URL to fetch and extract content from
        output_format: Format for extracted content ('csv', 'html', 'json',
            'markdown', 'python', 'txt', 'xml', 'xmltei')
        include_metadata: Whether to include document metadata (title, author, date, etc.)
        include_tables: Whether to include table content in extraction
        deduplicate: Whether to remove duplicated content
        max_length: Maximum length of content to return (default 15000)
        timeout: Request timeout in seconds (default 30, httpx path only —
            Exa fallback uses the SDK's own timeout)

    Returns:
        ToolResult with:
        - content: Extracted text content
        - structured_content: PageResponse model dump
        - meta: URL, content length, format used

    Examples:
        - "https://docs.python.org/3/library/asyncio.html"
        - "https://docs.pydantic.dev/latest/concepts/serialization/" with output_format="markdown"

    Error Handling:
        - Unsupported URL scheme (ftp, file): Returns error
        - Private/internal IP address: Returns error (SSRF protection)
        - HTTP timeout or network error: Returns error with details
        - No readable text found: Returns error (e.g. image-only pages)

    """
    result = _lazy_import("web_search_mcp.search.ddg", "fetch_page")(
        url=url,
        output_format=output_format,
        include_metadata=include_metadata,
        include_tables=include_tables,
        deduplicate=deduplicate,
        max_length=max_length,
        timeout=timeout,
    )

    if isinstance(result, ErrorResponse):
        return _error_tool_result(result, {"url": url})

    content_text = result.content if result.content else ""
    return ToolResult(
        content=[TextContent(type="text", text=content_text)],
        structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
        meta={"url": url, "length": result.length, "format": output_format, "success": True},
    )


# ─────────────────────────────────────────────────────────────
# LinkedIn tools — search people, companies, jobs, posts via DDG + Jina
# Best for: professional profiles, company research, job search, thought leadership
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_linkedin",
    annotations={
        "title": "Search LinkedIn via DuckDuckGo + Jina Reader",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_linkedin(
    query: str,
    max_results: int = 25,
    content_type: Literal["all", "people", "companies", "posts", "articles", "jobs"] = "all",
    depth: Depth = "default",
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search LinkedIn via DuckDuckGo + Jina Reader — free, no API key needed.

    Role: Professional discovery. Use this to find people, companies, jobs,
    posts, and articles on LinkedIn. Strategy mirrors agent-reach reference:
    DDG site:linkedin.com search with Jina Reader (r.jina.ai) enrichment.
    DDG retries up to 3 times and falls back to Exa (needs EXA_API_KEY) when
    DDG fails or returns no results.

    Args:
        query: Search query string
        max_results: Max results (capped by depth: quick=10, default=25, deep=50)
        content_type: Filter by LinkedIn content type
        depth: Search depth — controls result limits and enrichment
        response_format: Output format ('json' or 'markdown')

    Returns:
        ToolResult with:
        - content: Markdown-formatted LinkedIn results
        - structured_content: SearchResponse model dump
        - meta: Content type, depth, result count

    Examples:
        - "software engineer machine learning" — find ML engineers
        - "site:linkedin.com/company/ google cloud" — find company pages
        - "kubernetes devops" content_type="jobs" — search job postings
        - "AI agents" content_type="posts" — find thought leadership posts

    Error Handling:
        - DDG rate limits: Retries, then falls back to Exa when EXA_API_KEY is set
        - DDG and Exa both fail: Returns an error
        - Jina fetch failures: Results returned with snippet only
        - Empty results: Broaden query or try different content_type

    """
    result = _lazy_import("web_search_mcp.social.linkedin", "linkedin_search_tool")(
        query=query,
        max_results=max_results,
        content_type=content_type,
        depth=depth,
        response_format=response_format,
    )

    if isinstance(result, ErrorResponse):
        return _error_tool_result(
            result, {"query": query, "content_type": content_type, "depth": depth}
        )

    if response_format == "markdown":
        markdown_content = result
        structured = None
    else:
        # result is SearchResponse; extract items for markdown formatting
        items = [
            {
                "name": r.title,
                "url": r.href or r.url,
                "headline": r.body or "",
                "snippet": "",
                "content_type": "other",
                "location": "",
                "about": "",
                "content_preview": "",
            }
            for r in result.results
        ]
        markdown_content = _lazy_import(
            "web_search_mcp.social.linkedin.client", "format_linkedin_markdown"
        )(items, query)
        structured = result.model_dump() if hasattr(result, "model_dump") else result

    return ToolResult(
        content=[TextContent(type="text", text=markdown_content)],
        structured_content=_structured_dict(structured),
        meta={"query": query, "content_type": content_type, "depth": depth, "success": True},
    )


# ─────────────────────────────────────────────────────────────
# Hacker News tools — free, tech discourse
# Best for: tech news, startup discussions, developer opinions
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_hackernews",
    annotations={
        "title": "Search Hacker News via Algolia API",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_hackernews(
    query: str,
    max_results: int = 30,
    depth: Depth = "default",
    from_date: str | None = None,
    to_date: str | None = None,
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search Hacker News via Algolia API — free, no API key needed.

    Role: Tech discourse. Use this for developer news, startup discussions,
    and technical opinions. Alternative: search_web for general results.

    Args:
        query: Search query string
        max_results: Max results (capped by depth: quick=15, default=30, deep=60)
        depth: Search depth — controls result limits and comment enrichment
        from_date: Optional start date (YYYY-MM-DD) to filter stories by
            creation time. Requires to_date to take effect.
        to_date: Optional end date (YYYY-MM-DD). Requires from_date to take effect.
        response_format: Output format ('json' or 'markdown')

    Returns:
        ToolResult with:
        - content: Markdown-formatted HN results
        - structured_content: List of enriched HN items
        - meta: Query, depth, date range, result count

    Examples:
        - "What are people saying about the new Claude models"
        - "Is Rust production-ready in 2026"
        - "Best practices for building MCP servers"

    Error Handling:
        - Empty results: Try a more general query or broaden the search terms.

    """
    if not query or not query.strip():
        error_resp = format_error("Query cannot be empty")
        return _error_tool_result(error_resp, {"query": query})

    # Validate date formats before calling search
    if from_date or to_date:
        if not from_date or not to_date:
            error_resp = format_error(
                "Both from_date and to_date are required",
                details="Provide both dates or neither (YYYY-MM-DD format).",
            )
            return _error_tool_result(error_resp, {"query": query})
        # Validate date format
        try:
            from web_search_mcp._utils.formatting import date_to_unix

            date_to_unix(from_date)
            date_to_unix(to_date)
        except (ValueError, TypeError) as e:
            error_resp = format_error("Invalid date format", details=f"Expected YYYY-MM-DD. {e}")
            return _error_tool_result(error_resp, {"query": query})

    try:
        hn_results = _lazy_import("web_search_mcp.social.hackernews", "search_hackernews")(
            query, depth=depth, from_date=from_date, to_date=to_date
        )[:max_results]
        items = _lazy_import("web_search_mcp.social.hackernews", "enrich_top_stories")(
            hn_results, depth=depth
        )

        markdown_content = _lazy_import(
            "web_search_mcp.social.hackernews", "format_hackernews_markdown"
        )(items, query)
        structured = None if response_format == "markdown" else items

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={
                "query": query,
                "depth": depth,
                "from_date": from_date,
                "to_date": to_date,
                "result_count": len(items),
                "success": True,
            },
        )
    except Exception as e:
        _logger.exception("Hacker News search failed")
        # Check if it's a validation error from the search function
        if "Invalid" in str(e) and ("from_date" in str(e) or "to_date" in str(e)):
            error_resp = format_error("Invalid date format", details=str(e))
        else:
            error_resp = format_error(f"Hacker News search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# arXiv tools — free, academic paper search
# Best for: research papers, citations, literature reviews
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_arxiv",
    annotations={
        "title": "Search arXiv for academic papers",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_arxiv(
    query: str,
    max_results: int = 10,
    sort_by: SortCriterion = "relevance",
) -> ToolResult:
    """Search arXiv for academic papers — free, no API key needed.

    Role: Academic research. Use this to find papers by keyword, author,
    or category. Supports Lucene field prefixes for targeted searches.
    Alternative: search_web for general results.

    Field prefixes:
    - ``all:`` — Search all fields (default)
    - ``ti:`` — Title only
    - ``au:`` — Author name
    - ``abs:`` — Abstract only
    - ``cat:`` — Category (e.g. cat:cs.AI, cat:hep-th, cat:math)

    Args:
        query: Search query with optional field prefixes
               (e.g. "transformer attention", "au:Goodfellow", "cat:cs.AI")
        max_results: Max results to return (default 10, max 50)
        sort_by: Sort criterion ('relevance', 'submitted_date', 'updated_date')

    Returns:
        ToolResult with:
        - content: Markdown-formatted paper list
        - structured_content: Raw search result
        - meta: Query, sort_by, result count

    Examples:
        - "quantum computing error correction"
        - "au:Yoshua+Bengio AND cat:cs.LG"
        - "cat:cs.AI reinforcement learning"

    Error Handling:
        - Empty query: Returns error message.
        - arXiv API down: arXiv periodically has maintenance. Try again later.

    """
    result = _lazy_import("web_search_mcp.tools.arxiv", "arxiv_search_tool")(
        query=query, max_results=max_results, sort_by=sort_by
    )

    if isinstance(result, ErrorResponse):
        return _error_tool_result(result, {"query": query, "sort_by": sort_by})

    return ToolResult(
        content=[TextContent(type="text", text=result)],
        structured_content=_structured_dict(result),
        meta={"query": query, "sort_by": sort_by, "max_results": max_results, "success": True},
    )


# ─────────────────────────────────────────────────────────────
# Wikipedia tools — free, open encyclopedia
# Best for: factual summaries, background research, citations
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_wikipedia",
    annotations={
        "title": "Search Wikipedia and read articles",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_wikipedia(
    query: str,
    max_results: int = 5,
) -> ToolResult:
    """Search Wikipedia and return the top article with full text + related results.

    Searches Wikipedia via the MediaWiki API, fetches the top article's full
    plain text content (with ``== Section ==`` markers), and lists related
    articles below. No API key required.

    Args:
        query: Search query (e.g. "Python programming language")
        max_results: Max results to show (default 5, max 20)

    Returns:
        ToolResult with:
        - content: Markdown-formatted article content
        - structured_content: Raw search result
        - meta: Query, max_results, success status

    Examples:
        - "Python programming language"
        - "Albert Einstein"
        - "Quantum computing"

    Error Handling:
        - Empty query: Returns error message
        - No results: Returns "No Wikipedia articles found"
        - Network error: Returns error message

    """
    try:
        result = _lazy_import("web_search_mcp.tools.wikipedia", "wikipedia_search_tool")(
            query, max_results=max_results
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"query": query, "max_results": max_results})

        return ToolResult(
            content=[TextContent(type="text", text=result)],
            structured_content=_structured_dict(result),
            meta={"query": query, "max_results": max_results, "success": True},
        )
    except Exception as e:
        _logger.exception("Wikipedia search failed")
        error_resp = format_error(f"Wikipedia search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# GitHub tools — issues/PRs search, auth via GITHUB_TOKEN or gh
# Best for: code discussions, bug reports, feature requests
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_github",
    annotations={
        "title": "Search GitHub Issues and PRs",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_github(
    query: str,
    max_results: int = 30,
    depth: Depth = "default",
    token: str | None = None,
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search GitHub Issues and PRs via the GitHub Search API.

    Role: Code & issues. Use this for bug discussions, feature requests,
    and community sentiment on GitHub projects. Alternative: search_web
    for general results, or search_web with domain="docs.python.org" for documentation.

    Note: Works without auth (lower rate limit: 10 req/min). Set GITHUB_TOKEN
    or install `gh` CLI for 30 req/min.

    Args:
        query: Search query (e.g. 'uv package manager', 'pydantic v2 migration')
        max_results: Max results (capped by depth: quick=15, default=30, deep=60)
        depth: Search depth — controls result limits and comment enrichment
        token: Optional GitHub token (falls back to GITHUB_TOKEN env or gh CLI)
        response_format: Output format ('json' or 'markdown')

    Returns:
        ToolResult with:
        - content: Markdown-formatted GitHub results
        - structured_content: List of enriched GitHub items
        - meta: Query, depth, token status, result count

    Examples:
        - "uv package manager" — find top-voted issues
        - "FastAPI websocket" — find discussions about websockets
        - "pydantic v2 migration" — find migration-related issues/PRs

    Error Handling:
        - No token: Runs unauthenticated at a lower rate limit (10 req/min);
          set GITHUB_TOKEN env var or install gh CLI for 30 req/min.
        - 403 rate limit: Wait or use a token with higher limits.
        - Empty results: Try a broader query or different keywords.

    """
    if not query or not query.strip():
        error_resp = format_error("Query cannot be empty")
        return _error_tool_result(error_resp, {"query": query})

    try:
        items = _lazy_import("web_search_mcp.social.github", "search_github")(
            query, depth=depth, token=token
        )[:max_results]
        items = _lazy_import("web_search_mcp.social.github", "enrich_with_comments")(
            items, depth=depth, token=token
        )

        markdown_content = _lazy_import("web_search_mcp.social.github", "format_github_markdown")(
            items, query
        )
        structured = None if response_format == "markdown" else items

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={
                "query": query,
                "depth": depth,
                "has_token": token is not None,
                "result_count": len(items),
                "success": True,
            },
        )
    except Exception as e:
        _logger.exception("GitHub search failed")
        error_resp = format_error(f"GitHub search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# GitHub Issue/PR thread rendering via gh CLI
# Best for: getting the full conversation context of a specific
# GitHub Issue or PR, with all comments sorted by reactions.
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="fetch_github_comments",
    annotations={
        "title": "Fetch comments on a GitHub Issue or PR",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def fetch_github_comments(
    url: str,
    max_comments: int = 30,
    token: str | None = None,
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Fetch comments on a GitHub Issue or Pull Request, ranked by reactions.

    Role: Code & issues. Use this to read the discussion on a specific issue/PR
    without the gh CLI — works over the REST API, unauthenticated (lower rate
    limit). For the issue/PR body + metadata, use fetch_github_thread (needs gh).

    Args:
        url: Full GitHub issue or PR URL
             (e.g. https://github.com/owner/repo/issues/123)
        max_comments: Max comments to return (fetched ranked by reaction count)
        token: Optional GitHub token (falls back to GITHUB_TOKEN env or gh CLI)
        response_format: Output format ('json' or 'markdown')

    Returns:
        ToolResult with:
        - content: Markdown-formatted comments
        - structured_content: List of comment dicts
        - meta: URL, max_comments, result count

    Examples:
        - https://github.com/astral-sh/uv/issues/1
        - https://github.com/python/cpython/pull/100000

    Error Handling:
        - Invalid URL: Returns error message
        - 403 rate limit: Wait or use a token with higher limits.

    """
    try:
        comments = _lazy_import("web_search_mcp.social.github", "fetch_github_comments_impl")(
            url, max_comments=max_comments, token=token
        )

        markdown_content = _lazy_import("web_search_mcp.social.github", "format_comments_markdown")(
            comments, url
        )
        structured = None if response_format == "markdown" else comments

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={
                "url": url,
                "max_comments": max_comments,
                "result_count": len(comments),
                "success": True,
            },
        )
    except Exception as e:
        _logger.exception("fetch_github_comments failed")
        error_resp = format_error(f"Failed to fetch comments: {e}")
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="fetch_github_thread",
    annotations={
        "title": "Fetch a GitHub Issue or PR body",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def fetch_github_thread(url: str) -> ToolResult:
    """Fetch a GitHub Issue or Pull Request body + metadata as Markdown.

    Parses the URL, fetches the issue/PR body, state, author, and reactions via
    the ``gh`` CLI, and renders a structured Markdown summary. Does NOT include
    comments — use fetch_github_comments for the discussion (no gh needed).

    Args:
        url: Full GitHub issue or PR URL
             (e.g. https://github.com/owner/repo/issues/123)

    Returns:
        ToolResult with:
        - content: Markdown-formatted issue/PR thread
        - structured_content: Raw thread data
        - meta: URL, success status

    Examples:
        - https://github.com/astral-sh/uv/issues/1
        - https://github.com/python/cpython/pull/100000

    Error Handling:
        - Invalid URL: Returns error message
        - gh CLI not installed or authenticated: Returns error with instructions
        - Timeout or API error: Returns error message

    """
    try:
        result = _lazy_import("web_search_mcp.social.github", "fetch_github_thread_impl")(url)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url})

        return ToolResult(
            content=[TextContent(type="text", text=result)],
            structured_content=_structured_dict(result),
            meta={"url": url, "success": True},
        )
    except Exception as e:
        _logger.exception("fetch_github_thread failed")
        error_resp = format_error(f"Failed to fetch thread: {e}")
        return _error_tool_result(error_resp, {"url": url})


# ─────────────────────────────────────────────────────────────
# X/Twitter tools — requires AUTH_TOKEN + CT0 cookies
# Best for: real-time discourse, breaking news, community signal
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_x",
    annotations={
        "title": "Search X/Twitter",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_x(
    query: str,
    from_date: str | None = None,
    max_results: int = 30,
    depth: Depth = "default",
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search X/Twitter via Xquik API or vendored Bird CLI.

    Role: Real-time discourse. Use this for breaking news, community
    reactions, and engagement signals from X/Twitter.

    Authentication: Set XQUIK_API_KEY for the Xquik backend. Otherwise
    set AUTH_TOKEN and CT0 environment variables (session cookies from a
    logged-in x.com browser session) for the vendored Bird CLI. If Xquik
    rejects the API key (HTTP 401/403), it falls back to Bird when available.

    Args:
        query: Search query string
        from_date: Start date (YYYY-MM-DD). Defaults to 30 days ago.
        max_results: Max results (capped by depth: quick=12, default=30, deep=60)
        depth: Search depth — 'quick', 'default', or 'deep'
        response_format: Output format ('json' or 'markdown')

    Returns:
        ToolResult with:
        - content: Markdown-formatted X results
        - structured_content: List of tweet dicts
        - meta: Query, from_date, depth, result count

    Examples:
        - "Claude Code" — find recent posts about Claude Code
        - "OpenAI news" — find breaking news about OpenAI
        - "from:sama" — search posts from a specific user

    Error Handling:
        - Missing credentials: Set XQUIK_API_KEY, or AUTH_TOKEN and CT0 env vars.
        - Node.js missing: Install Node.js 22+ for the vendored Bird CLI
          (not needed when XQUIK_API_KEY is set).

    """
    try:
        items = _lazy_import("web_search_mcp.social.x", "search_x")(
            query=query, from_date=from_date, depth=depth
        )[:max_results]

        markdown_content = _lazy_import("web_search_mcp.social.x", "format_x_markdown")(
            items, query
        )
        structured = None if response_format == "markdown" else items

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={
                "query": query,
                "from_date": from_date,
                "depth": depth,
                "result_count": len(items),
                "success": True,
            },
        )
    except Exception as e:
        _logger.exception("X search failed")
        error_resp = format_error(f"X search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# Digg AI 1000 tools — free, curated AI discourse clusters
# Best for: AI trends, curated high-signal X posts
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_digg",
    annotations={
        "title": "Search Digg AI 1000 clusters",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_digg(
    query: str,
    max_results: int = 20,
    time_range: str | None = None,
    depth: Depth = "default",
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search Digg AI 1000 — curated AI discourse clusters from ~1000 high-signal X accounts.

    Free, no API key needed. Requires digg-pp-cli on PATH (install via:
    npx -y @mvanhorn/printing-press-library install digg --cli-only)

    Returns:
        ToolResult with:
        - content: Markdown-formatted clusters
        - structured_content: SearchResponse model dump
        - meta: Query, time_range, depth, result count

    Args:
        query: Search query string
        max_results: Max results (capped by depth: quick=8, default=20, deep=40)
        time_range: Time filter ('d', 'w', 'm', 'y') — mapped to date range
        depth: Search depth — controls result limits and post enrichment
        response_format: Output format ('json' or 'markdown')


    Examples:
        - "AI agents" — find curated clusters about AI agents
        - "Claude Code" — find clusters mentioning Claude Code
        - "transformer architecture" depth="deep"

    Error Handling:
        - digg-pp-cli not on PATH: Returns error with install instructions
        - Empty results: Try a broader query

    """
    try:
        result = _lazy_import("web_search_mcp.tools.digg", "digg_search_tool")(
            query=query,
            max_results=max_results,
            time_range=time_range,
            depth=depth,
            response_format=response_format,
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(
                result, {"query": query, "time_range": time_range, "depth": depth}
            )

        if response_format == "markdown":
            markdown_content = result
            structured = None
        else:
            # result is SearchResponse; extract items for markdown formatting
            items = [
                {
                    "title": r.title,
                    "url": r.href or r.url,
                    "tldr": r.body,
                    "engagement": r.engagement or {},
                    "posts": [],
                }
                for r in result.results
            ]
            markdown_content = _lazy_import("web_search_mcp.tools.digg", "format_digg_markdown")(
                items, query
            )
            structured = result.model_dump() if hasattr(result, "model_dump") else result

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={"query": query, "time_range": time_range, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("Digg search failed")
        error_resp = format_error(f"Digg search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# Techmeme tools — free, editorial tech news
# Best for: tech industry news, major announcements, curated headlines
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_techmeme",
    annotations={
        "title": "Search Techmeme tech news",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_techmeme(
    query: str,
    max_results: int = 16,
    time_range: str | None = None,
    depth: Depth = "default",
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search Techmeme — editorial tech news from live archive (2005+).

    Free, no API key needed. Requires techmeme-pp-cli on PATH (install via:
    npx -y @mvanhorn/printing-press-library install techmeme --cli-only)

    Returns:
        ToolResult with:
        - content: Markdown-formatted headlines
        - structured_content: SearchResponse model dump
        - meta: Query, time_range, depth, result count

    Args:
        query: Search query string
        max_results: Max results (capped by depth: quick=8, default=16, deep=30)
        time_range: Time filter ('d', 'w', 'm', 'y') — mapped to date range
        depth: Search depth — controls result limits
        response_format: Output format ('json' or 'markdown')


    Examples:
        - "Apple WWDC" — find Techmeme coverage of Apple events
        - "AI funding" — find funding news in AI space
        - "open source security" depth="deep"

    Error Handling:
        - techmeme-pp-cli not on PATH: Returns error with install instructions
        - Empty results: Try a broader query

    """
    try:
        result = _lazy_import("web_search_mcp.tools.techmeme", "techmeme_search_tool")(
            query=query,
            max_results=max_results,
            time_range=time_range,
            depth=depth,
            response_format=response_format,
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(
                result, {"query": query, "time_range": time_range, "depth": depth}
            )

        if response_format == "markdown":
            markdown_content = result
            structured = None
        else:
            # result is SearchResponse; extract items for markdown formatting
            items = [
                {
                    "title": r.title,
                    "url": r.href or r.url,
                    "source_name": r.body or "",
                    "date": "",
                }
                for r in result.results
            ]
            markdown_content = _lazy_import(
                "web_search_mcp.tools.techmeme", "format_techmeme_markdown"
            )(items, query)
            structured = result.model_dump() if hasattr(result, "model_dump") else result

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={"query": query, "time_range": time_range, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("Techmeme search failed")
        error_resp = format_error(f"Techmeme search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ─────────────────────────────────────────────────────────────
# Polymarket tools — free, prediction markets
# Best for: forecasting, sentiment, real-money odds on events
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_polymarket",
    annotations={
        "title": "Search Polymarket prediction markets",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_polymarket(
    query: str,
    max_results: int = 15,
    time_range: str | None = None,
    depth: Depth = "default",
    response_format: ResponseFormat = "markdown",
) -> ToolResult:
    """Search Polymarket — prediction markets with real-money odds.

    Free, no API key needed. Uses public Gamma API (15K req/10s).

    Returns:
        ToolResult with:
        - content: Markdown-formatted markets
        - structured_content: SearchResponse model dump
        - meta: Query, time_range, depth, result count

    Args:
        query: Search query string
        max_results: Max results (capped by depth: quick=5, default=15, deep=25)
        time_range: Time filter ('d', 'w', 'm', 'y') — mapped to date range
        depth: Search depth — controls query expansion and result limits
        response_format: Output format ('json' or 'markdown')

    Examples:
        - "US election 2024" — find election markets with odds
        - "Fed rate cut" — find Fed policy markets
        - "AI breakthrough" depth="deep" — expanded query search

    Error Handling:
        - Empty results: Try a broader query
        - Network error: Returns error with details

    """
    try:
        result = _lazy_import("web_search_mcp.tools.polymarket", "polymarket_search_tool")(
            query=query,
            max_results=max_results,
            time_range=time_range,
            depth=depth,
            response_format=response_format,
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(
                result, {"query": query, "time_range": time_range, "depth": depth}
            )

        if response_format == "markdown":
            markdown_content = result
            structured = None
        else:
            # result is SearchResponse; extract items for markdown formatting
            items = [
                {
                    "title": r.title,
                    "url": r.href or r.url,
                    "engagement": r.engagement or {},
                    "body": r.body,
                }
                for r in result.results
            ]
            markdown_content = _lazy_import(
                "web_search_mcp.tools.polymarket", "format_polymarket_markdown"
            )(items, query)
            structured = result.model_dump() if hasattr(result, "model_dump") else result

        return ToolResult(
            content=[TextContent(type="text", text=markdown_content)],
            structured_content=_structured_dict(structured),
            meta={"query": query, "time_range": time_range, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("Polymarket search failed")
        error_resp = format_error(f"Polymarket search failed: {e}")
        return _error_tool_result(error_resp, {"query": query})


# ---------------------------------------------------------------------------
# Companion READ tools (deep research after search) — sources/*
# All read-only; return typed models or ErrorResponse (honest errors, never fabricated data).
# ---------------------------------------------------------------------------


@mcp.tool(
    name="read_hackernews_thread",
    annotations={
        "title": "Read HN thread",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_hackernews_thread(item: str, depth: Depth = "default") -> ToolResult:
    """Read a Hacker News thread: the story plus its comments (up to the depth cap), via Algolia.

    Args:
        item: A news.ycombinator.com item URL or a numeric ID.
        depth: How many comments to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted thread
        - structured_content: SearchResponse model dump
        - meta: Item, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.hackernews", "read_hackernews_thread")(
            item=item, max_comments=DEPTH_LIMITS["hn_read"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"item": item, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.hackernews", "format_hackernews_thread_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"item": item, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_hackernews_thread failed")
        error_resp = format_error("read_hackernews_thread failed", str(e))
        return _error_tool_result(error_resp, {"item": item})


@mcp.tool(
    name="read_reddit",
    annotations={
        "title": "Read Reddit thread",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_reddit(url: str, depth: Depth = "default") -> ToolResult:
    """Read a Reddit thread: the post and its comments via the Monid free API
    (no request goes to reddit.com).

    Args:
        url: A reddit.com post URL.
        depth: How many comments to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted thread
        - structured_content: SearchResponse model dump
        - meta: URL, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_reddit", "read_reddit")(
            url=url, max_items=DEPTH_LIMITS["monid_comments"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_reddit", "format_reddit_thread_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_reddit failed")
        error_resp = format_error("read_reddit failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_linkedin_post",
    annotations={
        "title": "Read LinkedIn post",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_linkedin_post(url: str) -> ToolResult:
    """Read a public LinkedIn post: its author, text, and comments. One HTTPS request, no cookies.

    Args:
        url: The public LinkedIn post URL.

    Returns:
        ToolResult with:
        - content: Markdown-formatted post
        - structured_content: PageResponse model dump
        - meta: URL, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.linkedin", "read_linkedin_post")(url=url)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url})

        return ToolResult(
            content=[
                TextContent(
                    type="text", text=result.content if hasattr(result, "content") else str(result)
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "success": True},
        )
    except Exception as e:
        _logger.exception("read_linkedin_post failed")
        error_resp = format_error("read_linkedin_post failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_linkedin_profile",
    annotations={
        "title": "Read LinkedIn profile",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_linkedin_profile(url: str) -> ToolResult:
    """Read a public LinkedIn profile: name, company, location, followers. One request, no cookies.

    Args:
        url: The public LinkedIn profile URL.

    Returns:
        ToolResult with:
        - content: Markdown-formatted profile
        - structured_content: PageResponse model dump
        - meta: URL, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.linkedin", "read_linkedin_profile")(url=url)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url})

        return ToolResult(
            content=[
                TextContent(
                    type="text", text=result.content if hasattr(result, "content") else str(result)
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "success": True},
        )
    except Exception as e:
        _logger.exception("read_linkedin_profile failed")
        error_resp = format_error("read_linkedin_profile failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_x_thread",
    annotations={
        "title": "Read X thread",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_thread(url: str, depth: Depth = "default") -> ToolResult:
    """Read an X (Twitter) self-thread via FxTwitter (no login).

    Args:
        url: An x.com (twitter.com) status URL.
        depth: How many posts to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted thread
        - structured_content: SearchResponse model dump
        - meta: URL, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_thread")(
            url=url, max_items=DEPTH_LIMITS["fxtwitter_read"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_thread_markdown")(
                        result
                    ),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_thread failed")
        error_resp = format_error("read_x_thread failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_x_replies",
    annotations={
        "title": "Read X replies",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_replies(url: str, depth: Depth = "default") -> ToolResult:
    """Read the replies to an X post via FxTwitter (no login).

    Args:
        url: An x.com (twitter.com) status URL.
        depth: How many replies to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted replies
        - structured_content: SearchResponse model dump
        - meta: URL, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_replies")(
            url=url, max_items=DEPTH_LIMITS["fxtwitter_read"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_replies_markdown")(
                        result
                    ),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_replies failed")
        error_resp = format_error("read_x_replies failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_x_timeline",
    annotations={
        "title": "Read X timeline",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_timeline(handle: str, depth: Depth = "default") -> ToolResult:
    """Read an X account's recent posts via FxTwitter (no login).

    Args:
        handle: An x.com handle (@name, name, or a full profile URL).
        depth: How many posts to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted timeline
        - structured_content: SearchResponse model dump
        - meta: Handle, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_timeline")(
            handle=handle, max_items=DEPTH_LIMITS["fxtwitter_read"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"handle": handle, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_timeline_markdown")(
                        result
                    ),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"handle": handle, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_timeline failed")
        error_resp = format_error("read_x_timeline failed", str(e))
        return _error_tool_result(error_resp, {"handle": handle})


@mcp.tool(
    name="read_x_post",
    annotations={
        "title": "Read X post",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_post(url: str) -> ToolResult:
    """Read a single X post via FxTwitter (no login).

    Args:
        url: An x.com status URL.

    Returns:
        ToolResult with:
        - content: Markdown-formatted post
        - structured_content: SearchResponse model dump
        - meta: URL, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_post")(url=url)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"url": url})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_post_markdown")(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"url": url, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_post failed")
        error_resp = format_error("read_x_post failed", str(e))
        return _error_tool_result(error_resp, {"url": url})


@mcp.tool(
    name="read_x_media",
    annotations={
        "title": "Read X media",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_media(handle: str, depth: Depth = "default") -> ToolResult:
    """Read an X account's posts with media via FxTwitter (no login).

    Args:
        handle: An x.com handle (@name, name, or a full profile URL).
        depth: How many posts to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted media timeline
        - structured_content: SearchResponse model dump
        - meta: Handle, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_media")(
            handle=handle, max_items=DEPTH_LIMITS["fxtwitter_read"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"handle": handle, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_media_markdown")(
                        result
                    ),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"handle": handle, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_media failed")
        error_resp = format_error("read_x_media failed", str(e))
        return _error_tool_result(error_resp, {"handle": handle})


@mcp.tool(
    name="read_x_trends",
    annotations={
        "title": "Read X trends",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_x_trends(count: int = 20) -> ToolResult:
    """Read X trending topics via FxTwitter (no login).

    Args:
        count: How many trends to return (clamped to 1..50, default 20).

    Returns:
        ToolResult with:
        - content: Markdown-formatted trending topics
        - structured_content: SearchResponse model dump
        - meta: count, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.x", "read_x_trends")(count=count)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"count": count})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import("web_search_mcp.sources.x", "format_x_trends_markdown")(
                        result
                    ),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"count": count, "success": True},
        )
    except Exception as e:
        _logger.exception("read_x_trends failed")
        error_resp = format_error("read_x_trends failed", str(e))
        return _error_tool_result(error_resp, {"count": count})


@mcp.tool(
    name="search_appstore",
    annotations={
        "title": "Search App Store",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_appstore(name: str, country: str = "us", depth: Depth = "default") -> ToolResult:
    """Search the Apple App Store for apps (Apple's public iTunes search API).

    Args:
        name: The app name or search term.
        country: Two-letter country code (default "us").
        depth: How many apps to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted app list
        - structured_content: SearchResponse model dump
        - meta: Name, country, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.appstore", "search_appstore")(
            name=name, country=country, max_results=DEPTH_LIMITS["appstore"][depth]
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"name": name, "country": country, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.appstore", "format_appstore_search_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"name": name, "country": country, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("search_appstore failed")
        error_resp = format_error("search_appstore failed", str(e))
        return _error_tool_result(error_resp, {"name": name})


@mcp.tool(
    name="read_appstore",
    annotations={
        "title": "Read App Store app",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_appstore(
    url_or_id: str, country: str = "us", sort: str = "recent", depth: Depth = "default"
) -> ToolResult:
    """Read an App Store listing (details and customer reviews) via Apple's public feeds.

    Args:
        url_or_id: A numeric app ID or an apps.apple.com URL.
        country: Two-letter country code (default "us").
        sort: Review sort order ("recent" or "helpful").
        depth: How many reviews to return (quick/default/deep).

    Returns:
        ToolResult with:
        - content: Markdown-formatted listing and reviews
        - structured_content: SearchResponse model dump
        - meta: URL/ID, country, sort, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.appstore", "read_appstore")(
            url_or_id=url_or_id,
            country=country,
            sort=sort,
            max_reviews=DEPTH_LIMITS["appstore"][depth],
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(
                result,
                {
                    "url_or_id": url_or_id,
                    "country": country,
                    "sort": sort,
                    "depth": depth,
                },
            )

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.appstore", "format_appstore_read_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={
                "url_or_id": url_or_id,
                "country": country,
                "sort": sort,
                "depth": depth,
                "success": True,
            },
        )
    except Exception as e:
        _logger.exception("read_appstore failed")
        error_resp = format_error("read_appstore failed", str(e))
        return _error_tool_result(error_resp, {"url_or_id": url_or_id})


@mcp.tool(
    name="search_reddit",
    annotations={
        "title": "Search Reddit",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_reddit(query: str, depth: Depth = "default") -> ToolResult:
    """Search Reddit posts by keyword across every subreddit (Monid free API).

    Args:
        query: What to search Reddit posts for (a few keywords work best).
        depth: How many posts to return (quick/default/deep; capped at 10).

    Returns:
        ToolResult with:
        - content: Markdown-formatted posts
        - structured_content: SearchResponse model dump
        - meta: Query, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_reddit", "search_reddit")(
            query=query, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"query": query, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_reddit", "format_reddit_search_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"query": query, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("search_reddit failed")
        error_resp = format_error("search_reddit failed", str(e))
        return _error_tool_result(error_resp, {"query": query})


@mcp.tool(
    name="read_subreddit_posts",
    annotations={
        "title": "Read Subreddit posts",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_subreddit_posts(subreddit: str, sort: str = "hot", depth: Depth = "default") -> ToolResult:
    """Read a public subreddit's hot, new or top posts (Monid free API).

    Args:
        subreddit: A subreddit name, ``r/name`` or a reddit.com URL.
        sort: ``hot`` (default), ``new`` or ``top``.
        depth: How many posts to return (quick/default/deep; capped at 25).

    Returns:
        ToolResult with:
        - content: Markdown-formatted posts
        - structured_content: SearchResponse model dump
        - meta: Subreddit, sort, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_reddit", "read_subreddit_posts")(
            subreddit=subreddit, sort=sort, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(
                result, {"subreddit": subreddit, "sort": sort, "depth": depth}
            )

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_reddit", "format_subreddit_posts_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"subreddit": subreddit, "sort": sort, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_subreddit_posts failed")
        error_resp = format_error("read_subreddit_posts failed", str(e))
        return _error_tool_result(error_resp, {"subreddit": subreddit})


@mcp.tool(
    name="read_reddit_user",
    annotations={
        "title": "Read Reddit user",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_reddit_user(handle: str, depth: Depth = "default") -> ToolResult:
    """Read a Reddit user's public profile (Monid free API).

    Args:
        handle: A username, ``u/name`` or a reddit.com/user/... profile URL.
        depth: Accepted for consistency; a user profile is a single item.

    Returns:
        ToolResult with:
        - content: Markdown-formatted user profile
        - structured_content: SearchResponse model dump
        - meta: Handle, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_reddit", "read_reddit_user")(
            handle=handle, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"handle": handle, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_reddit", "format_reddit_user_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"handle": handle, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_reddit_user failed")
        error_resp = format_error("read_reddit_user failed", str(e))
        return _error_tool_result(error_resp, {"handle": handle})


# ─────────────────────────────────────────────────────────────
# Monid Free TikTok API tools
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_tiktok",
    annotations={
        "title": "Search TikTok",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_tiktok(
    query: str,
    sort_by: str = "relevance",
    posted_within: str | None = None,
    depth: Depth = "default",
) -> ToolResult:
    """Search TikTok videos by keyword (Monid free API, no request goes to tiktok.com).

    Args:
        query: What to search TikTok videos for.
        sort_by: ``relevance`` (default), ``most-liked`` or ``date-posted``.
        posted_within: A rolling window (``yesterday``/``this-week``/``this-month``/
            ``last-3-months``/``last-6-months``); omit for any time.
        depth: How many videos to return (quick/default/deep; capped at 20).

    Returns:
        ToolResult with:
        - content: Markdown-formatted videos
        - structured_content: SearchResponse model dump
        - meta: Query, sort_by, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "search_tiktok")(
            query=query, sort_by=sort_by, posted_within=posted_within, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"query": query, "sort_by": sort_by, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_search_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"query": query, "sort_by": sort_by, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("search_tiktok failed")
        error_resp = format_error("search_tiktok failed", str(e))
        return _error_tool_result(error_resp, {"query": query})


@mcp.tool(
    name="read_tiktok_profile",
    annotations={
        "title": "Read TikTok profile",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_tiktok_profile(handle: str) -> ToolResult:
    """Read a public TikTok account's profile (Monid free API).

    Args:
        handle: A username, ``@username`` or a TikTok profile URL.

    Returns:
        ToolResult with:
        - content: Markdown-formatted profile
        - structured_content: SearchResponse model dump
        - meta: Handle, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "read_tiktok_profile")(
            handle=handle
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"handle": handle})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_profile_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"handle": handle, "success": True},
        )
    except Exception as e:
        _logger.exception("read_tiktok_profile failed")
        error_resp = format_error("read_tiktok_profile failed", str(e))
        return _error_tool_result(error_resp, {"handle": handle})


@mcp.tool(
    name="read_tiktok_videos",
    annotations={
        "title": "Read TikTok videos",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_tiktok_videos(handle: str, depth: Depth = "default") -> ToolResult:
    """Read a TikTok account's latest videos (Monid free API).

    Args:
        handle: A username, ``@username`` or a TikTok profile URL.
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        ToolResult with:
        - content: Markdown-formatted videos
        - structured_content: SearchResponse model dump
        - meta: Handle, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "read_tiktok_videos")(
            handle=handle, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"handle": handle, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_videos_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"handle": handle, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_tiktok_videos failed")
        error_resp = format_error("read_tiktok_videos failed", str(e))
        return _error_tool_result(error_resp, {"handle": handle})


@mcp.tool(
    name="read_tiktok_video",
    annotations={
        "title": "Read TikTok video",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_tiktok_video(video: str) -> ToolResult:
    """Read one TikTok video's details (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.

    Returns:
        ToolResult with:
        - content: Markdown-formatted video
        - structured_content: SearchResponse model dump
        - meta: Video, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "read_tiktok_video")(
            video=video
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_video_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "success": True},
        )
    except Exception as e:
        _logger.exception("read_tiktok_video failed")
        error_resp = format_error("read_tiktok_video failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


@mcp.tool(
    name="read_tiktok_comments",
    annotations={
        "title": "Read TikTok comments",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_tiktok_comments(video: str, depth: Depth = "default") -> ToolResult:
    """Read the top-level comments on a TikTok video (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.
        depth: How many comments to return (quick/default/deep; capped at 20).

    Returns:
        ToolResult with:
        - content: Markdown-formatted comments
        - structured_content: SearchResponse model dump
        - meta: Video, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "read_tiktok_comments")(
            video=video, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_comments_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_tiktok_comments failed")
        error_resp = format_error("read_tiktok_comments failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


@mcp.tool(
    name="read_tiktok_transcript",
    annotations={
        "title": "Read TikTok transcript",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_tiktok_transcript(video: str) -> ToolResult:
    """Read a TikTok video's transcript (captions) (Monid free API).

    Args:
        video: A TikTok video URL or numeric id.

    Returns:
        ToolResult with:
        - content: Markdown-formatted transcript
        - structured_content: SearchResponse model dump
        - meta: Video, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_tiktok", "read_tiktok_transcript")(
            video=video
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_tiktok", "format_tiktok_transcript_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "success": True},
        )
    except Exception as e:
        _logger.exception("read_tiktok_transcript failed")
        error_resp = format_error("read_tiktok_transcript failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


# ─────────────────────────────────────────────────────────────
# Monid Free YouTube API tools
# ─────────────────────────────────────────────────────────────


@mcp.tool(
    name="search_youtube",
    annotations={
        "title": "Search YouTube",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def search_youtube(query: str, depth: Depth = "default") -> ToolResult:
    """Search YouTube videos by keyword (Monid free API, no request goes to youtube.com).

    Args:
        query: What to search YouTube videos for.
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        ToolResult with:
        - content: Markdown-formatted videos
        - structured_content: SearchResponse model dump
        - meta: Query, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_youtube", "search_youtube")(
            query=query, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"query": query, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube", "format_youtube_search_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"query": query, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("search_youtube failed")
        error_resp = format_error("search_youtube failed", str(e))
        return _error_tool_result(error_resp, {"query": query})


@mcp.tool(
    name="read_youtube_video",
    annotations={
        "title": "Read YouTube video",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_youtube_video(video: str) -> ToolResult:
    """Read one YouTube video's details (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.

    Returns:
        ToolResult with:
        - content: Markdown-formatted video
        - structured_content: SearchResponse model dump
        - meta: Video, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_youtube", "read_youtube_video")(
            video=video
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube", "format_youtube_video_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "success": True},
        )
    except Exception as e:
        _logger.exception("read_youtube_video failed")
        error_resp = format_error("read_youtube_video failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


@mcp.tool(
    name="read_youtube_transcript",
    annotations={
        "title": "Read YouTube transcript",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_youtube_transcript(video: str, language: str | None = None) -> ToolResult:
    """Read a YouTube video's transcript (captions) (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.
        language: A two-letter caption language code (e.g. ``en``); omit for the
            video's own language.

    Returns:
        ToolResult with:
        - content: Markdown-formatted transcript
        - structured_content: SearchResponse model dump
        - meta: Video, language, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_youtube", "read_youtube_transcript")(
            video=video, language=language
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video, "language": language})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube",
                        "format_youtube_transcript_markdown",
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "language": language, "success": True},
        )
    except Exception as e:
        _logger.exception("read_youtube_transcript failed")
        error_resp = format_error("read_youtube_transcript failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


@mcp.tool(
    name="read_youtube_comments",
    annotations={
        "title": "Read YouTube comments",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_youtube_comments(video: str, depth: Depth = "default") -> ToolResult:
    """Read the top-level comments on a YouTube video (Monid free API).

    Args:
        video: A watch / youtu.be / shorts URL or the 11-character id.
        depth: How many comments to return (quick/default/deep; capped at 20).

    Returns:
        ToolResult with:
        - content: Markdown-formatted comments
        - structured_content: SearchResponse model dump
        - meta: Video, depth, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_youtube", "read_youtube_comments")(
            video=video, depth=depth
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"video": video, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube", "format_youtube_comments_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"video": video, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_youtube_comments failed")
        error_resp = format_error("read_youtube_comments failed", str(e))
        return _error_tool_result(error_resp, {"video": video})


@mcp.tool(
    name="read_youtube_channel",
    annotations={
        "title": "Read YouTube channel",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_youtube_channel(channel: str) -> ToolResult:
    """Read a YouTube channel's profile (Monid free API).

    Args:
        channel: A handle (``@name``), a channel URL or a channel id (``UC...``).

    Returns:
        ToolResult with:
        - content: Markdown-formatted channel
        - structured_content: SearchResponse model dump
        - meta: Channel, success status
    """
    try:
        result = _lazy_import("web_search_mcp.sources.monid_youtube", "read_youtube_channel")(
            channel=channel
        )

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"channel": channel})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube", "format_youtube_channel_markdown"
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"channel": channel, "success": True},
        )
    except Exception as e:
        _logger.exception("read_youtube_channel failed")
        error_resp = format_error("read_youtube_channel failed", str(e))
        return _error_tool_result(error_resp, {"channel": channel})


@mcp.tool(
    name="read_youtube_channel_videos",
    annotations={
        "title": "Read YouTube channel videos",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
def read_youtube_channel_videos(channel: str, depth: Depth = "default") -> ToolResult:
    """Read a YouTube channel's latest videos (Monid free API).

    Args:
        channel: A handle (``@name``), a channel URL or a channel id (``UC...``).
        depth: How many videos to return (quick/default/deep; capped at 10).

    Returns:
        ToolResult with:
        - content: Markdown-formatted videos
        - structured_content: SearchResponse model dump
        - meta: Channel, depth, success status
    """
    try:
        result = _lazy_import(
            "web_search_mcp.sources.monid_youtube", "read_youtube_channel_videos"
        )(channel=channel, depth=depth)

        if isinstance(result, ErrorResponse):
            return _error_tool_result(result, {"channel": channel, "depth": depth})

        return ToolResult(
            content=[
                TextContent(
                    type="text",
                    text=_lazy_import(
                        "web_search_mcp.sources.monid_youtube",
                        "format_youtube_channel_videos_markdown",
                    )(result),
                )
            ],
            structured_content=result.model_dump() if hasattr(result, "model_dump") else result,
            meta={"channel": channel, "depth": depth, "success": True},
        )
    except Exception as e:
        _logger.exception("read_youtube_channel_videos failed")
        error_resp = format_error("read_youtube_channel_videos failed", str(e))
        return _error_tool_result(error_resp, {"channel": channel})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
