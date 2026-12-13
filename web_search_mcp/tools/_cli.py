"""Shared CLI utilities for tools that shell out to external binaries."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from typing import Any


def _log(logger: logging.Logger, prefix: str, msg: str) -> None:
    """Log a debug message with a tool-specific prefix."""
    logger.debug(f"[{prefix}] {msg}")


def is_available(cli_bin: str) -> bool:
    """True when the CLI binary is on PATH."""
    return shutil.which(cli_bin) is not None


# ─────────────────────────────────────────────────────────────
# Pure logic functions (extracted for testability)
# ─────────────────────────────────────────────────────────────


def classify_exit_code(returncode: int, stderr: str) -> tuple[str, str] | None:
    """Classify subprocess exit code and stderr to error info.

    Pure function - no I/O, no side effects.
    Returns (error_code, message) or None if exit code is 0.
    """
    if returncode != 0:
        snippet = (stderr or "").strip().splitlines()[:1]
        first = snippet[0] if snippet else f"exit {returncode}"
        return ("cli_error", first)
    return None


def parse_json_envelope(stdout: str, no_results_prefix: str | None = None) -> dict[str, Any]:
    """Parse JSON from CLI stdout with optional no-results prefix check.

    Pure function - no I/O, no side effects.
    Returns dict with "results" (list) and optional "error" (str).
    """
    if not stdout.strip():
        return {"results": []}

    if no_results_prefix and stdout.strip().startswith(no_results_prefix):
        return {"results": []}

    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        return {"results": [], "error": f"json decode: {exc}"}

    return data


def coerce_results(data: Any) -> list[dict[str, Any]]:
    """Coerce various JSON response shapes into a list of dicts.

    Pure function - no I/O, no side effects.
    """
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        results = data.get("results")
        if isinstance(results, list):
            return [r for r in results if isinstance(r, dict)]
    return []


# Backward compatibility alias
coerce_list = coerce_results


# ─────────────────────────────────────────────────────────────
# Effect functions (I/O operations)
# ─────────────────────────────────────────────────────────────


def execute_subprocess(
    cmd: list[str],
    timeout: int,
) -> subprocess.CompletedProcess[str]:
    """Execute subprocess and return completed process.

    Effect function - performs I/O.
    """
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def run_cli(
    logger: logging.Logger,
    prefix: str,
    cli_bin: str,
    cmd: list[str],
    timeout: int,
    no_results_prefix: str | None = None,
) -> dict[str, Any]:
    """Run a CLI command and parse the JSON envelope.

    Returns a dict with "results" (list) and optional "error" (str).
    Never raises - all errors are returned in the dict.
    """
    if not is_available(cli_bin):
        return {"results": [], "error": f"{cli_bin} not on PATH"}

    try:
        result = execute_subprocess(cmd, timeout)
    except subprocess.TimeoutExpired as exc:
        _log(logger, prefix, f"Timeout: {exc}")
        return {"results": [], "error": str(exc)}
    except FileNotFoundError as exc:
        _log(logger, prefix, f"Binary missing: {exc}")
        return {"results": [], "error": str(exc)}
    except OSError as exc:
        _log(logger, prefix, f"Spawn failed: {exc}")
        return {"results": [], "error": str(exc)}

    # Classify exit code (pure)
    exit_error = classify_exit_code(result.returncode, result.stderr or "")
    if exit_error:
        _log(logger, prefix, f"CLI {exit_error[0]} {result.returncode}: {exit_error[1]}")
        return {"results": [], "error": exit_error[1]}

    # Parse JSON envelope (pure)
    parsed = parse_json_envelope(result.stdout, no_results_prefix)
    if "error" in parsed:
        _log(logger, prefix, f"JSON decode failed: {parsed['error']}")

    return parsed
