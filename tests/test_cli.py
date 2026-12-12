"""Unit tests for shared CLI utilities (_cli): run_cli, coerce_list, is_available."""

from __future__ import annotations

import json
import logging
import subprocess

from web_search_mcp.tools import _cli

logger = logging.getLogger("test_cli")


class TestIsAvailable:
    """Test PATH detection."""

    def test_true_when_on_path(self, monkeypatch) -> None:
        monkeypatch.setattr(_cli.shutil, "which", lambda _b: "/fake/bin")
        assert _cli.is_available("some-bin") is True

    def test_false_when_missing(self, monkeypatch) -> None:
        monkeypatch.setattr(_cli.shutil, "which", lambda _b: None)
        assert _cli.is_available("some-bin") is False


class _Proc:
    """Minimal CompletedProcess stand-in."""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class TestRunCli:
    """Test run_cli edge cases (subprocess mocking is unavoidable — no real CLI binary)."""

    def _run(self, monkeypatch, proc, *, no_results_prefix=None, which="/fake/bin"):
        monkeypatch.setattr(_cli.shutil, "which", lambda _b: which)
        monkeypatch.setattr(_cli.subprocess, "run", lambda *_a, **_k: proc)
        return _cli.run_cli(logger, "Test", "fake-bin", ["fake-bin"], 30, no_results_prefix)

    def test_missing_binary(self, monkeypatch) -> None:
        result = self._run(monkeypatch, _Proc(), which=None)
        assert result == {"results": [], "error": "fake-bin not on PATH"}

    def test_timeout(self, monkeypatch) -> None:
        def boom(*_a, **_k):
            raise subprocess.TimeoutExpired("fake-bin", 30)

        monkeypatch.setattr(_cli.shutil, "which", lambda _b: "/fake/bin")
        monkeypatch.setattr(_cli.subprocess, "run", boom)
        result = _cli.run_cli(logger, "Test", "fake-bin", ["fake-bin"], 30)
        assert result["results"] == []
        assert "error" in result

    def test_nonzero_exit(self, monkeypatch) -> None:
        result = self._run(monkeypatch, _Proc(stderr="boom\nline2", returncode=1))
        assert result == {"results": [], "error": "boom"}

    def test_empty_stdout(self, monkeypatch) -> None:
        result = self._run(monkeypatch, _Proc(stdout="  \n"))
        assert result == {"results": []}

    def test_no_results_prefix_match(self, monkeypatch) -> None:
        result = self._run(
            monkeypatch, _Proc(stdout="No results found"), no_results_prefix="No results"
        )
        assert result == {"results": []}

    def test_json_decode_error(self, monkeypatch) -> None:
        result = self._run(monkeypatch, _Proc(stdout="{not json"))
        assert result["results"] == []
        assert result["error"].startswith("json decode:")

    def test_success_dict_envelope(self, monkeypatch) -> None:
        payload = {"results": [{"id": 1}]}
        result = self._run(monkeypatch, _Proc(stdout=json.dumps(payload)))
        assert result == payload

    def test_success_bare_list(self, monkeypatch) -> None:
        """run_cli returns the parsed JSON as-is; consumers normalize."""
        payload = [{"id": 1}, {"id": 2}]
        result = self._run(monkeypatch, _Proc(stdout=json.dumps(payload)))
        assert result == payload


class TestCoerceList:
    """Test shape-agnostic list coercion."""

    def test_list_of_dicts(self) -> None:
        assert _cli.coerce_list([{"a": 1}, {"b": 2}]) == [{"a": 1}, {"b": 2}]

    def test_list_filters_non_dicts(self) -> None:
        assert _cli.coerce_list([{"a": 1}, "x", 3, None]) == [{"a": 1}]

    def test_dict_with_results_list(self) -> None:
        assert _cli.coerce_list({"results": [{"a": 1}, "x"]}) == [{"a": 1}]

    def test_dict_without_results(self) -> None:
        assert _cli.coerce_list({"foo": "bar"}) == []

    def test_non_list_or_dict(self) -> None:
        assert _cli.coerce_list("nope") == []
        assert _cli.coerce_list(None) == []
