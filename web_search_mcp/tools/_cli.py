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
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        _log(logger, prefix, f"Timeout: {exc}")
        return {"results": [], "error": str(exc)}
    except FileNotFoundError as exc:
        _log(logger, prefix, f"Binary missing: {exc}")
        return {"results": [], "error": str(exc)}
    except OSError as exc:
        _log(logger, prefix, f"Spawn failed: {exc}")
        return {"results": [], "error": str(exc)}

    if result.returncode != 0:
        snippet = (result.stderr or "").strip().splitlines()[:1]
        first = snippet[0] if snippet else f"exit {result.returncode}"
        _log(logger, prefix, f"CLI exit {result.returncode}: {first}")
        return {"results": [], "error": first}

    stdout = result.stdout or ""
    if not stdout.strip():
        return {"results": []}

    if no_results_prefix and stdout.strip().startswith(no_results_prefix):
        return {"results": []}

    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        _log(logger, prefix, f"JSON decode failed: {exc}")
        return {"results": [], "error": f"json decode: {exc}"}

    return data


def coerce_list(data: Any) -> list[dict[str, Any]]:
    """Coerce various JSON response shapes into a list of dicts."""
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        results = data.get("results")
        if isinstance(results, list):
            return [r for r in results if isinstance(r, dict)]
    return []
