from __future__ import annotations

from llm_gateway.breaker import BreakerConfig, CircuitBreaker, State
from llm_gateway.limits import SpendBudget, TokenBucket


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def test_breaker_trips_on_consecutive_failures_and_recovers() -> None:
    clock = Clock()
    b = CircuitBreaker(BreakerConfig(consecutive_failures=3, recovery_s=10), clock)
    for _ in range(3):
        assert b.allow()
        b.record_failure()
    assert b.state is State.OPEN and not b.allow() and b.trips == 1
    clock.now += 10
    assert b.state is State.HALF_OPEN
    assert b.allow()  # the single probe
    assert not b.allow()  # no second probe while one is in flight
    b.record_success()
    assert b.state is State.CLOSED and b.allow()


def test_failed_probe_reopens() -> None:
    clock = Clock()
    b = CircuitBreaker(BreakerConfig(consecutive_failures=1, recovery_s=5), clock)
    b.allow()
    b.record_failure()
    clock.now += 5
    assert b.allow()
    b.record_failure()
    assert b.state is State.OPEN and b.trips == 2
    clock.now += 4
    assert b.state is State.OPEN  # recovery timer restarted


def test_breaker_trips_on_failure_rate_without_consecutive_run() -> None:
    b = CircuitBreaker(
        BreakerConfig(consecutive_failures=99, window=10, min_calls=10, failure_rate=0.5), Clock()
    )
    for i in range(10):
        b.allow()
        (b.record_failure if i % 2 == 1 else b.record_success)()
    assert b.state is State.OPEN


def test_breaker_does_not_judge_rate_before_min_calls() -> None:
    b = CircuitBreaker(BreakerConfig(consecutive_failures=99, min_calls=10), Clock())
    for _ in range(5):
        b.allow()
        b.record_failure()
    assert b.state is State.CLOSED


def test_disabled_breaker_always_allows() -> None:
    b = CircuitBreaker(BreakerConfig(enabled=False, consecutive_failures=1), Clock())
    for _ in range(5):
        assert b.allow()
        b.record_failure()


def test_token_bucket_burst_then_refill() -> None:
    clock = Clock()
    bucket = TokenBucket(rate=2.0, burst=3, clock=clock)
    assert [bucket.try_acquire()[0] for _ in range(4)] == [True, True, True, False]
    ok, retry = bucket.try_acquire()
    assert not ok and abs(retry - 0.5) < 1e-9
    clock.now += 1.0  # two tokens back
    assert bucket.try_acquire()[0] and bucket.try_acquire()[0] and not bucket.try_acquire()[0]


def test_budget_reserve_settle_release() -> None:
    clock = Clock()
    budget = SpendBudget(1.00, 100, clock)
    assert budget.try_reserve(0.60)
    assert not budget.try_reserve(0.50)  # concurrent reservations cannot jointly overshoot
    budget.settle(0.60, 0.10)
    assert abs(budget.spent_usd - 0.10) < 1e-12 and abs(budget.remaining_usd - 0.90) < 1e-12
    assert budget.try_reserve(0.90)
    budget.release(0.90)
    assert abs(budget.remaining_fraction - 0.90) < 1e-9


def test_budget_window_rolls() -> None:
    clock = Clock()
    budget = SpendBudget(1.0, 60, clock)
    budget.try_reserve(1.0)
    budget.settle(1.0, 1.0)
    assert budget.remaining_usd == 0.0
    clock.now += 61
    assert budget.remaining_usd == 1.0
