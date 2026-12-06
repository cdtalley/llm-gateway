"""Circuit breaker: stop sending traffic to a provider that is failing, probe it to recover."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class State(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True)
class BreakerConfig:
    enabled: bool = True
    consecutive_failures: int = 5  # trips on a hard outage quickly
    window: int = 20  # rolling window of recent calls
    min_calls: int = 10  # do not judge the failure rate on fewer calls than this
    failure_rate: float = 0.5  # trips on a flaky provider
    recovery_s: float = 10.0  # how long to stay open before probing
    half_open_probes: int = 1  # concurrent probe calls allowed while half-open


class CircuitBreaker:
    """Closed -> open on repeated failures -> half-open after ``recovery_s`` -> closed on success.

    ``allow()`` is the admission check and must be followed by ``record_success`` or
    ``record_failure`` for every call it admitted.
    """

    def __init__(self, config: BreakerConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self._clock = clock
        self._state = State.CLOSED
        self._opened_at = 0.0
        self._consecutive = 0
        self._recent: deque[bool] = deque(maxlen=config.window)
        self._probes_in_flight = 0
        self.trips = 0

    @property
    def state(self) -> State:
        if self._state is State.OPEN and self._clock() - self._opened_at >= self.config.recovery_s:
            self._state = State.HALF_OPEN
            self._probes_in_flight = 0
        return self._state

    def allow(self) -> bool:
        if not self.config.enabled:
            return True
        state = self.state
        if state is State.CLOSED:
            return True
        if state is State.HALF_OPEN and self._probes_in_flight < self.config.half_open_probes:
            self._probes_in_flight += 1
            return True
        return False

    def record_success(self) -> None:
        self._consecutive = 0
        self._recent.append(True)
        if self._state is State.HALF_OPEN:
            self._state = State.CLOSED
            self._recent.clear()
        self._probes_in_flight = max(0, self._probes_in_flight - 1)

    def record_failure(self) -> None:
        self._consecutive += 1
        self._recent.append(False)
        self._probes_in_flight = max(0, self._probes_in_flight - 1)
        if self._state is State.HALF_OPEN:
            self._trip()
            return
        if self._state is State.CLOSED and self._should_trip():
            self._trip()

    def _should_trip(self) -> bool:
        if self._consecutive >= self.config.consecutive_failures:
            return True
        if len(self._recent) >= self.config.min_calls:
            failures = sum(1 for ok in self._recent if not ok)
            return failures / len(self._recent) >= self.config.failure_rate
        return False

    def _trip(self) -> None:
        self._state = State.OPEN
        self._opened_at = self._clock()
        self._consecutive = 0
        self.trips += 1
