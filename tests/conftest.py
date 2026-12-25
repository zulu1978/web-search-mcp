"""Shared test setup.

Circuit breakers are process-wide (one per upstream), so a test that trips a
breaker would leak into the next test. Reset them around every test.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from web_search_mcp._utils import circuit_breaker


@pytest.fixture(autouse=True)
def _reset_circuit_breakers() -> Iterator[None]:
    """Give every test a fresh set of closed breakers."""
    circuit_breaker.reset_all()
    yield
    circuit_breaker.reset_all()
