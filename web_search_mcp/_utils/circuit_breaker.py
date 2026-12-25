"""Compact, thread-safe circuit breaker for flaky upstreams.

A breaker guards one upstream and has three states:

``closed``
    Normal: calls pass through and consecutive failures are counted. When the
    count reaches ``failure_threshold`` the breaker goes to ``open``.
``open``
    Fail fast: ``acquire()`` raises :class:`CircuitOpenError` until the
    ``cooldown_seconds`` pass, so a sick upstream is not called again.
``half-open``
    Recovering: after the cooldown the breaker lets calls through again. The
    first recorded outcome decides — a success closes the breaker, a failure
    re-opens it with a fresh cooldown.

One logical operation records ONE outcome. A retry loop inside a call records a
single success or failure when the call ends, so retries alone never trip the
breaker.

Usage::

    breaker = get_breaker("fxtwitter", failure_threshold=3)
    try:
        breaker.acquire()
    except CircuitOpenError:
        ...  # fail fast, do not call the upstream
    try:
        data = upstream_call()
    except UpstreamError:
        breaker.record_failure()
        raise
    breaker.record_success()
    return data
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half-open"

# Breakers are shared per upstream name, so they survive across tool calls.
_breakers: dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()
# Per-host fetch breakers could grow without bound; cap the registry.
_MAX_REGISTRY = 512


class CircuitOpenError(Exception):
    """Raised by :meth:`CircuitBreaker.acquire` when the breaker is open."""

    def __init__(self, name: str, retry_after: float) -> None:
        super().__init__(f"{name}: circuit open, retry in {retry_after:.1f}s")
        self.name = name
        self.retry_after = retry_after


class CircuitBreaker:
    """A failure-count circuit breaker with a cooldown and a half-open probe."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if failure_threshold < 1:
            msg = "failure_threshold must be >= 1"
            raise ValueError(msg)
        if cooldown_seconds <= 0:
            msg = "cooldown_seconds must be > 0"
            raise ValueError(msg)

        self.name = name
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        # Public so a test can substitute a fake clock.
        self.clock: Callable[[], float] = clock or time.monotonic

        self._state = CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._lock = threading.Lock()

    # ── state ────────────────────────────────────────────────────────────

    @property
    def state(self) -> str:
        """The current state, after applying a due cooldown (``open`` → ``half-open``)."""
        with self._lock:
            self._expire_cooldown()
            return self._state

    @property
    def failures(self) -> int:
        """The number of consecutive failures counted while closed."""
        with self._lock:
            return self._failures

    def _expire_cooldown(self) -> None:
        """Move ``open`` → ``half-open`` once the cooldown has passed (caller holds the lock)."""
        if self._state == OPEN and self.clock() - self._opened_at >= self.cooldown_seconds:
            self._state = HALF_OPEN

    def _retry_after(self) -> float:
        """Seconds left in the cooldown (caller holds the lock)."""
        return max(0.0, self.cooldown_seconds - (self.clock() - self._opened_at))

    # ── transitions ──────────────────────────────────────────────────────

    def acquire(self) -> None:
        """Allow one call through, or raise :class:`CircuitOpenError` to fail fast."""
        with self._lock:
            self._expire_cooldown()
            if self._state == OPEN:
                raise CircuitOpenError(self.name, self._retry_after())

    def record_success(self) -> None:
        """Record a healthy call: close the breaker and clear the failure count."""
        with self._lock:
            self._state = CLOSED
            self._failures = 0
            self._opened_at = 0.0

    def record_failure(self) -> None:
        """Record an unhealthy call: open the breaker when it reaches the threshold."""
        with self._lock:
            self._failures += 1
            if self._state == HALF_OPEN or self._failures >= self.failure_threshold:
                self._state = OPEN
                self._opened_at = self.clock()

    def reset(self) -> None:
        """Return the breaker to a fresh closed state."""
        with self._lock:
            self._state = CLOSED
            self._failures = 0
            self._opened_at = 0.0


def get_breaker(
    name: str,
    *,
    failure_threshold: int = 5,
    cooldown_seconds: float = 60.0,
) -> CircuitBreaker:
    """Return the shared breaker for *name*, created with these settings on first use.

    Later calls for the same name return the existing breaker and ignore the
    settings — the breaker is per upstream, not per tool call.
    """
    with _registry_lock:
        breaker = _breakers.get(name)
        if breaker is not None:
            return breaker
        if len(_breakers) >= _MAX_REGISTRY:
            _evict_one()
        breaker = CircuitBreaker(
            name, failure_threshold=failure_threshold, cooldown_seconds=cooldown_seconds
        )
        _breakers[name] = breaker
        return breaker


def _evict_one() -> None:
    """Drop the oldest closed breaker to keep the registry bounded (caller holds the lock)."""
    for name, breaker in list(_breakers.items()):
        if breaker.state == CLOSED:
            del _breakers[name]
            return
    _breakers.pop(next(iter(_breakers)), None)


def reset_all() -> None:
    """Reset every registered breaker (used by tests)."""
    with _registry_lock:
        for breaker in _breakers.values():
            breaker.reset()
