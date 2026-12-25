"""Shared utilities: formatting, scoring, rate limiting, and date helpers."""

from __future__ import annotations

from .circuit_breaker import CircuitBreaker, CircuitOpenError, get_breaker, reset_all
from .dates import time_range_to_date_window
from .formatting import (
    date_to_unix,
    format_error,
    format_results_markdown,
    iso_to_date,
    truncate_content,
    unix_to_date,
)
from .rate_limiter import RateLimiter
from .scoring import compute_relevance, token_overlap_relevance

__all__ = [
    "CircuitBreaker",
    "CircuitOpenError",
    "RateLimiter",
    "compute_relevance",
    "date_to_unix",
    "format_error",
    "format_results_markdown",
    "get_breaker",
    "iso_to_date",
    "reset_all",
    "token_overlap_relevance",
    "truncate_content",
    "unix_to_date",
    "time_range_to_date_window",
]
