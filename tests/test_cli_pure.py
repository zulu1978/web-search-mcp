"""Tests for pure functions extracted from CLI module."""

import pytest

from web_search_mcp.tools._cli import (
    classify_exit_code,
    coerce_results,
    parse_json_envelope,
)


class TestClassifyExitCode:
    """Tests for classify_exit_code pure function."""

    def test_zero_exit_returns_none(self):
        result = classify_exit_code(0, "")
        assert result is None

    def test_nonzero_exit_returns_error(self):
        result = classify_exit_code(1, "error message")
        assert result is not None
        if result:
            assert result[0] == "cli_error"
            assert result[1] == "error message"

    def test_nonzero_empty_stderr(self):
        result = classify_exit_code(2, "")
        assert result is not None
        assert result[1] == "exit 2"

    def test_multiline_stderr_takes_first(self):
        result = classify_exit_code(1, "first line\nsecond line")
        assert result[1] == "first line"


class TestParseJsonEnvelope:
    """Tests for parse_json_envelope pure function."""

    def test_empty_stdout(self):
        assert parse_json_envelope("") == {"results": []}
        assert parse_json_envelope("   ") == {"results": []}

    def test_no_results_prefix(self):
        assert parse_json_envelope("No results found", "No results") == {"results": []}

    def test_no_results_prefix_not_matched(self):
        result = parse_json_envelope("Some output", "No results")
        assert "results" in result

    def test_valid_json_list(self):
        # When JSON is a list, it's returned as-is (not wrapped in results)
        result = parse_json_envelope('[{"a": 1}, {"b": 2}]')
        assert result == [{"a": 1}, {"b": 2}]

    def test_valid_json_dict_with_results(self):
        result = parse_json_envelope('{"results": [{"a": 1}]}')
        assert result == {"results": [{"a": 1}]}

    def test_valid_json_dict_without_results(self):
        # When JSON is a dict without "results" key, the raw dict is returned
        result = parse_json_envelope('{"other": "value"}')
        assert result == {"other": "value"}

    def test_invalid_json(self):
        result = parse_json_envelope("not json")
        assert "error" in result
        assert "json decode" in result["error"]


class TestCoerceResults:
    """Tests for coerce_results pure function."""

    def test_list_of_dicts(self):
        data = [{"a": 1}, {"b": 2}]
        assert coerce_results(data) == data

    def test_list_with_non_dicts(self):
        data = [{"a": 1}, "not a dict", {"b": 2}]
        assert coerce_results(data) == [{"a": 1}, {"b": 2}]

    def test_dict_with_results_list(self):
        data = {"results": [{"a": 1}, {"b": 2}]}
        assert coerce_results(data) == [{"a": 1}, {"b": 2}]

    def test_dict_with_results_non_list(self):
        data = {"results": "not a list"}
        assert coerce_results(data) == []

    def test_dict_without_results(self):
        data = {"other": "value"}
        assert coerce_results(data) == []

    def test_non_dict_non_list(self):
        assert coerce_results("string") == []
        assert coerce_results(123) == []
        assert coerce_results(None) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
