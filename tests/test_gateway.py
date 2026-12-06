from __future__ import annotations

import asyncio
import io
import json
import logging

import pytest
from conftest import ask, make_config, make_providers

from llm_gateway import Gateway
from llm_gateway.errors import (
    BadRequest,
    BudgetExceeded,
    NoProviderAvailable,
    PIIBlocked,
    RateLimited,
    UpstreamFailed,
)
from llm_gateway.logging_setup import setup_logging
from llm_gateway.models import CompletionRequest, ProviderError, ProviderResult


def build(clock, tenants=None, faults=None, **cfg):
    overrides = dict(cfg)
    if tenants is not None:
        overrides["tenants"] = tenants
    config = make_config(**overrides)
    providers = make_providers(config, **(faults or {}))
    return Gateway(config, providers=providers, clock=clock), providers


def test_cost_policy_routes_simple_prompt_to_cheapest(gateway) -> None:
    result = ask(gateway, "k-acme", "What are your opening hours?")
    assert result.provider == "small" and not result.cached and result.cost_usd > 0


def test_cache_hit_is_free_and_reports_savings(gateway) -> None:
    first = ask(gateway, "k-acme", "How do I reset my password?")
    second = ask(gateway, "k-acme", "how do i reset my password")
    assert second.cached and second.cost_usd == 0.0
    assert second.saved_usd == pytest.approx(first.cost_usd)
    assert second.text == first.text
    assert gateway.stats()["saved_usd"] == pytest.approx(first.cost_usd)


def test_semantic_hit_on_paraphrase(gateway) -> None:
    ask(gateway, "k-acme", "How do I reset my password?")
    hit = ask(gateway, "k-acme", "How can I reset my password")
    assert hit.cached and (hit.cache_similarity or 0) >= 0.8
    assert gateway.cache.stats.semantic_hits == 1 and gateway.cache.stats.exact_hits == 0


def test_cache_is_tenant_isolated(gateway) -> None:
    ask(gateway, "k-acme", "How do I reset my password?")
    other = ask(gateway, "k-globex", "How do I reset my password?")
    assert not other.cached


def test_cache_bypass_and_high_temperature_skip_cache(gateway) -> None:
    ask(gateway, "k-acme", "What is the refund window?")
    assert not ask(gateway, "k-acme", "What is the refund window?", bypass_cache=True).cached
    assert not ask(gateway, "k-acme", "What is the refund window?", temperature=1.0).cached


def test_different_order_numbers_do_not_collide(gateway) -> None:
    a = ask(gateway, "k-acme", "What is the status of order 1001?")
    b = ask(gateway, "k-acme", "What is the status of order 1002?")
    assert not b.cached and a.text != b.text


def test_pii_never_reaches_provider_and_is_restored_for_caller(clock) -> None:
    gw, providers = build(clock)
    seen: list[CompletionRequest] = []
    original = providers[0].complete

    async def spy(request):
        seen.append(request)
        result = await original(request)
        # Echo the prompt so we can check tag restoration on the way back.
        return ProviderResult(
            f"ok {request.last_user_text}",
            result.prompt_tokens,
            result.completion_tokens,
            result.latency_s,
            result.provider,
        )

    providers[0].complete = spy  # type: ignore[method-assign]
    result = ask(gw, "k-acme", "Send the receipt to dana@acme.com, SSN 123-45-6789")
    sent = " ".join(m.content for r in seen for m in r.messages)
    assert "dana@acme.com" not in sent and "123-45-6789" not in sent
    assert "[EMAIL_1]" in sent and "[SSN_1]" in sent
    assert "dana@acme.com" in result.text  # the caller gets their own values back
    assert result.redactions == {"EMAIL": 1, "SSN": 1}


def test_cache_stores_redacted_text_only(clock) -> None:
    gw, _ = build(clock)
    ask(gw, "k-acme", "Email the invoice to dana@acme.com please")
    for space in gw.cache._spaces.values():
        for slot in space.slots.values():
            assert "dana@acme.com" not in slot.key and "dana@acme.com" not in slot.entry.text


def test_cache_hit_across_different_pii_values_restores_each_callers_own(clock) -> None:
    gw, _ = build(clock)
    first = ask(gw, "k-acme", "Email the invoice to dana@acme.com please")
    second = ask(gw, "k-acme", "Email the invoice to lee@other.org please")
    assert second.cached and second.text == first.text.replace("dana@acme.com", "lee@other.org")


def test_block_mode_rejects_sensitive_data(clock) -> None:
    gw, _ = build(clock, tenants=[{"name": "strict", "api_key": "k", "pii_mode": "block"}])
    with pytest.raises(PIIBlocked):
        ask(gw, "k", "my ssn is 123-45-6789")
    assert ask(gw, "k", "mail me at a@b.co").redactions == {"EMAIL": 1}  # not sensitive


def test_off_mode_passes_text_through(clock) -> None:
    gw, _ = build(clock, tenants=[{"name": "t", "api_key": "k", "pii_mode": "off"}])
    result = ask(gw, "k", "mail dana@acme.com")
    assert result.redactions == {}


def test_logs_carry_no_prompt_or_pii(clock) -> None:
    stream = io.StringIO()
    setup_logging("INFO", stream)
    gw, _ = build(clock)
    ask(gw, "k-acme", "my secret question for dana@acme.com about SSN 123-45-6789")
    line = stream.getvalue().strip().splitlines()[-1]
    record = json.loads(line)
    assert record["event"] == "request" and record["tenant"] == "acme"
    assert record["redactions"] == {"EMAIL": 1, "SSN": 1}
    assert (
        "dana@acme.com" not in line and "123-45-6789" not in line and "secret question" not in line
    )
    logging.getLogger("llm_gateway").handlers.clear()


def test_fallback_to_next_provider_on_failure(clock) -> None:
    gw, _ = build(clock, faults={"small": 1.0})
    result = ask(gw, "k-acme", "What are your opening hours?")
    assert result.provider == "medium" and result.fallbacks == 1
    assert [a.outcome for a in result.attempts] == ["error", "ok"]


def test_all_providers_failing_returns_502(clock) -> None:
    gw, _ = build(clock, faults={"small": 1.0, "medium": 1.0, "large": 1.0})
    with pytest.raises(UpstreamFailed):
        ask(gw, "k-acme", "What are your opening hours?")


def test_max_attempts_limits_fallbacks(clock) -> None:
    gw, _ = build(
        clock,
        faults={"small": 1.0, "medium": 1.0},
        resilience={"max_attempts": 2},
    )
    with pytest.raises(UpstreamFailed):
        ask(gw, "k-acme", "What are your opening hours?")  # large is never tried


def test_breaker_opens_then_skips_failing_provider_then_recovers(clock) -> None:
    gw, providers = build(
        clock, faults={"small": 1.0}, resilience={"breaker": {"consecutive_failures": 3}}
    )
    small = providers[0]
    for i in range(3):
        ask(gw, "k-acme", f"question number {i} about opening hours")
    assert gw.breakers["small"].state.value == "open"
    calls_before = small.calls
    result = ask(gw, "k-acme", "yet another distinct topic about shipping")
    assert small.calls == calls_before  # no call was wasted on the open breaker
    assert result.attempts[0].outcome == "skipped_breaker" and result.provider == "medium"

    small.set_fault(failure_rate=0.0)
    clock.advance(11)  # past recovery_s
    probe = ask(gw, "k-acme", "a final unrelated question about warranty terms")
    assert probe.provider == "small" and gw.breakers["small"].state.value == "closed"


def test_all_breakers_open_without_last_resort_gives_503(clock) -> None:
    gw, _ = build(
        clock,
        faults={"small": 1.0, "medium": 1.0, "large": 1.0},
        resilience={"last_resort": False, "breaker": {"consecutive_failures": 1}},
    )
    with pytest.raises(UpstreamFailed):
        ask(gw, "k-acme", "first question about opening hours")
    with pytest.raises(NoProviderAvailable):
        ask(gw, "k-acme", "second question about delivery times")


def test_last_resort_probes_open_breakers_instead_of_failing(clock) -> None:
    gw, providers = build(
        clock,
        faults={"small": 1.0, "medium": 1.0, "large": 1.0},
        resilience={"breaker": {"consecutive_failures": 1, "recovery_s": 999}},
    )
    with pytest.raises(UpstreamFailed):
        ask(gw, "k-acme", "first question about opening hours")
    assert all(gw.breakers[n].state.value == "open" for n in ("small", "medium", "large"))
    for provider in providers:
        provider.set_fault(failure_rate=0.0)  # upstream is healthy again, breakers do not know yet
    result = ask(gw, "k-acme", "second question about delivery times")
    assert result.attempts[-1].detail == "last_resort" and result.attempts[-1].outcome == "ok"
    assert gw.breakers["small"].state.value == "open"  # a last-resort call does not close it


def test_timeout_counts_as_failure_and_falls_back(clock) -> None:
    gw, providers = build(clock, resilience={"attempt_timeout_s": 0.05})

    async def hang(request):
        await asyncio.sleep(1)

    providers[0].complete = hang  # type: ignore[method-assign]
    result = ask(gw, "k-acme", "What are your opening hours?")
    assert [a.outcome for a in result.attempts] == ["timeout", "ok"]


def test_non_retryable_error_is_not_retried_elsewhere(clock) -> None:
    gw, providers = build(clock)

    async def reject(request):
        raise ProviderError("bad", kind="http_400", retryable=False)

    providers[0].complete = reject  # type: ignore[method-assign]
    with pytest.raises(BadRequest):
        ask(gw, "k-acme", "What are your opening hours?")
    assert providers[1].calls == 0


def test_rate_limit_per_tenant(clock) -> None:
    gw, _ = build(
        clock,
        tenants=[
            {"name": "slow", "api_key": "k1", "rate_per_sec": 1, "burst": 2},
            {"name": "other", "api_key": "k2"},
        ],
    )
    ask(gw, "k1", "q one")
    ask(gw, "k1", "q two")
    with pytest.raises(RateLimited) as info:
        ask(gw, "k1", "q three")
    assert info.value.headers["Retry-After"] == "1"
    ask(gw, "k2", "unaffected tenant")
    clock.advance(1.0)
    ask(gw, "k1", "q four")


def test_budget_exhaustion_returns_402_and_cache_still_serves(clock) -> None:
    gw, _ = build(
        clock,
        tenants=[{"name": "tiny", "api_key": "k", "budget_usd": 0.0004, "default_policy": "cost"}],
    )
    first = ask(gw, "k", "What are your opening hours?", max_tokens=100)
    with pytest.raises(BudgetExceeded):
        for i in range(50):
            ask(gw, "k", f"unique question {i} about something else entirely", max_tokens=100)
    # An already-cached answer costs nothing, so it is still served after the budget is gone.
    assert ask(gw, "k", "What are your opening hours?", max_tokens=100).text == first.text


def test_budget_never_overshoots_by_more_than_one_call(clock) -> None:
    limit = 0.001
    gw, _ = build(clock, tenants=[{"name": "t", "api_key": "k", "budget_usd": limit}])
    tenant = gw.tenant_for_key("k")
    for i in range(200):
        try:
            ask(gw, "k", f"distinct prompt {i} on subject {i * 13}", max_tokens=100)
        except BudgetExceeded:
            break
    assert tenant.budget.spent_usd <= limit  # reservations are worst-case, so it cannot exceed


def test_low_budget_degrades_policy_to_cost(clock) -> None:
    gw, _ = build(
        clock,
        tenants=[
            {
                "name": "t",
                "api_key": "k",
                "budget_usd": 0.01,
                "default_policy": "quality",
                "degrade_below_fraction": 0.9,
            }
        ],
    )
    rich = ask(gw, "k", "first distinct question")
    assert rich.provider == "large"
    poor = ask(gw, "k", "second distinct question about billing", max_tokens=64)
    tenant = gw.tenant_for_key("k")
    assert tenant.budget.remaining_fraction < 0.9
    assert poor.provider != "large"


def test_pinned_model_and_unknown_model(gateway) -> None:
    assert ask(gateway, "k-acme", "hello pinned", model="large").provider == "large"
    with pytest.raises(BadRequest):
        ask(gateway, "k-acme", "hello", model="gpt-nonexistent")


def test_metrics_render_prometheus_text(gateway) -> None:
    ask(gateway, "k-acme", "How do I reset my password?")
    ask(gateway, "k-acme", "How do I reset my password?")
    text = gateway.metrics.render()
    assert 'llm_gateway_requests_total{tenant="acme",status="ok",cached="true"} 1' in text
    assert 'llm_gateway_cache_lookups_total{result="hit"} 1' in text
    assert "llm_gateway_request_seconds_bucket" in text
    assert "# TYPE llm_gateway_breaker_open gauge" in text
