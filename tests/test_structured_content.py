"""Regression tests: ``structured_content`` must be a ``dict`` or ``None``.

FastMCP 4.2.x validates a tool's ``structured_content`` against its output
schema, which requires ``dict | None``. Several OmniSearch tools passed a raw
list (JSON response paths) or a markdown string, which the schema rejected at
the MCP boundary with ``structured_content must be a dict or None``. The
``_structured_dict`` helper wraps non-dict values so the data is still
returned while satisfying the schema. These tests pin that normalization.
"""

from __future__ import annotations

from web_search_mcp.server import _structured_dict


def test_none_passthrough() -> None:
    assert _structured_dict(None) is None


def test_dict_passthrough() -> None:
    data = {"query": "llm", "results": [1, 2]}
    assert _structured_dict(data) is data


def test_list_wrapped_as_results() -> None:
    items = [{"title": "a"}, {"title": "b"}]
    assert _structured_dict(items) == {"results": items}


def test_str_wrapped_as_content() -> None:
    assert _structured_dict("# arXiv results") == {"content": "# arXiv results"}


def test_other_scalar_wrapped_as_data() -> None:
    assert _structured_dict(42) == {"data": 42}
