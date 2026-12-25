"""Shared transport for the Monid Free Social API (provider ``sft``).

Monid is an external per-call gateway: the free Reddit, TikTok and YouTube
endpoints all share ONE provider (``sft``), ONE base URL, ONE auth key and ONE
free-tier budget. This module owns that single HTTP stack — the ``POST
/v1/run`` transport, the run/provider/HTTP status classifiers and the shared
rate limiter — so no source module ever adds a second Monid client.

Free tier: 50 calls/hour, 200/day shared by the reddit/x/instagram/youtube/
tiktok/linkedin tools; 300/day shared by every ``sft`` endpoint (reset 00:00
UTC). Requires ``MONID_API_KEY`` (free at app.monid.ai — new accounts get $1
credit, no card; no OAuth/app approval).

User input is sent only inside the JSON body to the fixed Monid base URL —
this never fetches a user-supplied URL, so there is no SSRF surface here.

Monid is an external per-call API (not MIT-ported code); see THIRD_PARTY_LICENSES.md.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from .._http.client import get_json_client
from .._utils.circuit_breaker import CircuitOpenError, get_breaker
from .._utils.rate_limiter import RateLimiter
from . import base

MONID_BASE = "https://api.monid.ai/v1"
MONID_PROVIDER = "sft"
KEY_ENV = "MONID_API_KEY"

# ONE limiter for the whole Monid provider: the free-tier ceiling is shared
# across every sft tool, so the modules must not each hold their own.
monid_limiter = RateLimiter(requests_per_minute=50)  # free-tier ceiling (50/hour, 200/day)

# Monid is ONE upstream for every sft tool, so it gets ONE breaker.
_monid_breaker = get_breaker("monid", failure_threshold=5, cooldown_seconds=60.0)
# Only these say the gateway is sick. A 404 (documented no-match), a 429, an
# auth failure and a config error are answers, not outages: they never trip it.
_BREAKER_FAILURE_CODES = frozenset({"upstream_error", "network_error", "timeout"})


# ─────────────────────────────────────────────────────────────
# Pure logic functions (extracted for testability)
# ─────────────────────────────────────────────────────────────


def classify_http_status(status: int) -> tuple[str, str] | None:
    """Classify HTTP status code to error code and message.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK (200).
    """
    if status == 401:
        return ("auth_failed", "Monid rejected the API key (HTTP 401)")
    if status == 402:
        return ("blocked", "Monid: insufficient balance (HTTP 402)")
    if status == 429:
        return ("rate_limited", "Monid rate limit (HTTP 429)")
    if status == 404:
        # Monid's documented no-match answer: `/v1/run` returns transport 404
        # with a COMPLETED envelope and `providerResponse.httpStatus == 404`
        # when a search finds nothing (see /v1/inspect). Map it to not_found,
        # not upstream_error — it is a normal "no results" condition.
        return ("not_found", "Monid found no match (HTTP 404)")
    if status != 200:
        return ("upstream_error", f"Monid answered HTTP {status}")
    return None


def classify_run_status(run_status: str | None, data: dict[str, Any]) -> tuple[str, str] | None:
    """Classify Monid run lifecycle status.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK.
    """
    if run_status == "FAILED":
        return ("upstream_error", "Monid run failed (infrastructure error)")
    if run_status in ("BLOCKED", "STOPPED", "TIMED_OUT"):
        reason = data.get("reason") or "no output returned"
        return ("upstream_error", f"Monid run {run_status}: {reason}")
    if run_status not in (None, "COMPLETED"):
        return ("upstream_error", f"Monid run status {run_status!r}")
    return None


def classify_provider_status(provider: dict[str, Any]) -> tuple[str, str] | None:
    """Classify Monid provider response status.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if status is OK.
    """
    pstatus = provider.get("httpStatus")
    if pstatus == 404:
        return ("not_found", "Monid found no match (HTTP 404)")
    if pstatus == 429:
        return ("rate_limited", "Monid provider rate limit (HTTP 429)")
    if isinstance(pstatus, int) and pstatus >= 400:
        err = provider.get("error") or {}
        return (
            "upstream_error",
            f"Monid provider error HTTP {pstatus}: {err.get('message', '')}",
        )
    return None


def extract_output_payload(data: dict[str, Any]) -> Any:
    """Extract output from Monid response data.

    Pure function - no I/O, no side effects.
    """
    return data.get("output")


# ─────────────────────────────────────────────────────────────
# Effect functions (I/O operations)
# ─────────────────────────────────────────────────────────────


def post_run(endpoint: str, input_: dict[str, Any]) -> Any:
    """POST ``/v1/run`` and return the provider ``output``, or raise :class:`SourceError`.

    Maps the Monid run contract onto the server's taxonomy: a missing/invalid key
    is ``config``/``auth_failed``; the run lifecycle (``status``) and the provider
    HTTP status (``providerResponse.httpStatus``) are both checked, so a 404 "no
    match" is ``not_found``, a 429 is ``rate_limited`` and anything else non-2xx is
    ``upstream_error``. Provider errors are not billed by Monid.

    Shared by every Monid source module (Reddit, TikTok, YouTube, ...).
    """
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        raise base.SourceError("config", f"{KEY_ENV} is not set (free key at app.monid.ai)")
    try:
        _monid_breaker.acquire()
    except CircuitOpenError as exc:
        raise base.SourceError("upstream_error", f"Monid is failing fast ({exc})") from None
    try:
        output = _post_run(endpoint, input_, key)
    except base.SourceError as exc:
        if exc.code in _BREAKER_FAILURE_CODES:
            _monid_breaker.record_failure()
        raise
    _monid_breaker.record_success()
    return output


def _post_run(endpoint: str, input_: dict[str, Any], key: str) -> Any:
    """The unmetered Monid call: POST ``/v1/run`` and classify the answer."""
    monid_limiter.acquire()
    client = get_json_client(timeout=30.0)
    try:
        response = client.post(
            f"{MONID_BASE}/run",
            json={"provider": MONID_PROVIDER, "endpoint": endpoint, "input": input_},
            headers={"Authorization": f"Bearer {key}"},
        )
    except httpx.TransportError as exc:
        raise base.SourceError("network_error", f"api.monid.ai: network error: {exc}") from None

    # Classify HTTP status (pure)
    http_error = classify_http_status(response.status_code)
    if http_error:
        raise base.SourceError(*http_error)

    try:
        response_data = response.json()
    except ValueError:
        raise base.SourceError("upstream_error", "Monid returned invalid JSON") from None
    if not isinstance(response_data, dict):
        raise base.SourceError("upstream_error", "Monid returned an unexpected response")

    # Classify run status (pure)
    run_status = response_data.get("status")
    run_error = classify_run_status(run_status, response_data)
    if run_error:
        raise base.SourceError(*run_error)

    # Classify provider status (pure)
    provider = response_data.get("providerResponse") or {}
    provider_error = classify_provider_status(provider)
    if provider_error:
        raise base.SourceError(*provider_error)

    # Extract output (pure)
    return extract_output_payload(response_data)
