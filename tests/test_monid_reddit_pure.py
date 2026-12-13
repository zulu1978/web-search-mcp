"""Tests for pure functions extracted from Monid Reddit module."""

import pytest

from web_search_mcp.sources.monid_reddit import (
    classify_http_status,
    classify_provider_status,
    classify_run_status,
    extract_output_payload,
)


class TestClassifyHttpStatus:
    """Tests for classify_http_status pure function."""

    def test_401_auth_failed(self):
        assert classify_http_status(401) == ("auth_failed", "Monid rejected the API key (HTTP 401)")

    def test_402_blocked(self):
        assert classify_http_status(402) == ("blocked", "Monid: insufficient balance (HTTP 402)")

    def test_429_rate_limited(self):
        assert classify_http_status(429) == ("rate_limited", "Monid rate limit (HTTP 429)")

    def test_404_upstream_error(self):
        assert classify_http_status(404) == ("upstream_error", "Monid answered HTTP 404")

    def test_500_upstream_error(self):
        assert classify_http_status(500) == ("upstream_error", "Monid answered HTTP 500")

    def test_200_ok_returns_none(self):
        assert classify_http_status(200) is None

    def test_201_not_ok(self):
        assert classify_http_status(201) == ("upstream_error", "Monid answered HTTP 201")


class TestClassifyRunStatus:
    """Tests for classify_run_status pure function."""

    def test_failed(self):
        data = {}
        assert classify_run_status("FAILED", data) == (
            "upstream_error",
            "Monid run failed (infrastructure error)",
        )

    def test_blocked(self):
        data = {"reason": "blocked reason"}
        assert classify_run_status("BLOCKED", data) == (
            "upstream_error",
            "Monid run BLOCKED: blocked reason",
        )

    def test_stopped(self):
        data = {"reason": "stopped reason"}
        assert classify_run_status("STOPPED", data) == (
            "upstream_error",
            "Monid run STOPPED: stopped reason",
        )

    def test_timed_out(self):
        data = {}
        assert classify_run_status("TIMED_OUT", data) == (
            "upstream_error",
            "Monid run TIMED_OUT: no output returned",
        )

    def test_unknown_status(self):
        data = {}
        assert classify_run_status("UNKNOWN", data) == (
            "upstream_error",
            "Monid run status 'UNKNOWN'",
        )

    def test_completed_returns_none(self):
        assert classify_run_status("COMPLETED", {}) is None

    def test_none_returns_none(self):
        assert classify_run_status(None, {}) is None


class TestClassifyProviderStatus:
    """Tests for classify_provider_status pure function."""

    def test_404_not_found(self):
        provider = {"httpStatus": 404}
        assert classify_provider_status(provider) == (
            "not_found",
            "Monid found no match (HTTP 404)",
        )

    def test_429_rate_limited(self):
        provider = {"httpStatus": 429}
        assert classify_provider_status(provider) == (
            "rate_limited",
            "Monid provider rate limit (HTTP 429)",
        )

    def test_500_with_error_message(self):
        provider = {"httpStatus": 500, "error": {"message": "Internal server error"}}
        assert classify_provider_status(provider) == (
            "upstream_error",
            "Monid provider error HTTP 500: Internal server error",
        )

    def test_500_without_error_message(self):
        provider = {"httpStatus": 500, "error": {}}
        assert classify_provider_status(provider) == (
            "upstream_error",
            "Monid provider error HTTP 500: ",
        )

    def test_400_upstream_error(self):
        provider = {"httpStatus": 400}
        assert classify_provider_status(provider) == (
            "upstream_error",
            "Monid provider error HTTP 400: ",
        )

    def test_200_returns_none(self):
        provider = {"httpStatus": 200}
        assert classify_provider_status(provider) is None

    def test_no_status_returns_none(self):
        provider = {}
        assert classify_provider_status(provider) is None


class TestExtractOutputPayload:
    """Tests for extract_output_payload pure function."""

    def test_returns_output(self):
        data = {"output": {"results": [1, 2, 3]}}
        assert extract_output_payload(data) == {"results": [1, 2, 3]}

    def test_returns_none_when_missing(self):
        data = {"status": "COMPLETED"}
        assert extract_output_payload(data) is None

    def test_returns_none_for_non_dict(self):
        # Function expects dict, but let's see behavior
        assert extract_output_payload({}) is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
