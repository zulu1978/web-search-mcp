"""Tests for the per-source limits the companion read tools rely on."""

from __future__ import annotations

from web_search_mcp._config.limits import DEPTH_LIMITS

NEW_SOURCES = ("appstore", "arctic_shift", "linkedin_read", "fxtwitter_read", "hn_read")


def test_companion_read_sources_present():
    for source in NEW_SOURCES:
        assert source in DEPTH_LIMITS, f"{source} missing from DEPTH_LIMITS"


def test_companion_read_sources_have_depth_tiers():
    for source in NEW_SOURCES:
        tiers = DEPTH_LIMITS[source]
        assert set(tiers) == {"quick", "default", "deep"}, f"{source} tiers wrong: {tiers}"


def test_depth_tiers_are_ordered():
    for source in NEW_SOURCES:
        tiers = DEPTH_LIMITS[source]
        assert tiers["quick"] < tiers["default"] < tiers["deep"], f"{source} tiers not ascending"
