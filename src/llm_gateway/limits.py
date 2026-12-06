"""Per-tenant rate limiting (token bucket) and spend budgets (reserve, settle, release)."""

from __future__ import annotations

import time
from collections.abc import Callable


class TokenBucket:
    """Classic token bucket. ``rate`` tokens per second up to ``burst`` tokens."""

    def __init__(
        self, rate: float, burst: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.rate = rate
        self.burst = burst
        self._clock = clock
        self._tokens = burst
        self._last = clock()

    def try_acquire(self, cost: float = 1.0) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)``."""
        now = self._clock()
        self._tokens = min(self.burst, self._tokens + (now - self._last) * self.rate)
        self._last = now
        if self._tokens >= cost:
            self._tokens -= cost
            return True, 0.0
        if self.rate <= 0:
            return False, float("inf")
        return False, (cost - self._tokens) / self.rate


class SpendBudget:
    """A spend cap over a fixed window.

    Before calling a provider the gateway *reserves* the worst-case cost of the call
    (prompt plus ``max_tokens`` at that provider's price), so concurrent requests cannot
    jointly overshoot the cap. After the call it *settles* the reservation to the real cost.
    """

    def __init__(
        self, limit_usd: float, window_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit_usd = limit_usd
        self.window_s = window_s
        self._clock = clock
        self._window_start = clock()
        self._spent = 0.0
        self._reserved = 0.0

    def _roll(self) -> None:
        if self._clock() - self._window_start >= self.window_s:
            self._window_start = self._clock()
            self._spent = 0.0

    @property
    def spent_usd(self) -> float:
        self._roll()
        return self._spent

    @property
    def remaining_usd(self) -> float:
        self._roll()
        return max(0.0, self.limit_usd - self._spent - self._reserved)

    @property
    def remaining_fraction(self) -> float:
        if self.limit_usd <= 0:
            return 0.0
        return self.remaining_usd / self.limit_usd

    def try_reserve(self, amount_usd: float) -> bool:
        self._roll()
        if self._spent + self._reserved + amount_usd > self.limit_usd:
            return False
        self._reserved += amount_usd
        return True

    def settle(self, reserved_usd: float, actual_usd: float) -> None:
        self._roll()
        self._reserved = max(0.0, self._reserved - reserved_usd)
        self._spent += actual_usd

    def release(self, reserved_usd: float) -> None:
        self._reserved = max(0.0, self._reserved - reserved_usd)
