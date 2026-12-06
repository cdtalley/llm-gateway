from __future__ import annotations

from llm_gateway.config import RouterConfig
from llm_gateway.models import CompletionRequest, Message, ProviderSpec
from llm_gateway.router import Router, estimate_complexity

SPECS = [
    ProviderSpec("small", 0.55, 0.15, 0.6, 80),
    ProviderSpec("medium", 0.75, 0.8, 3.2, 250),
    ProviderSpec("large", 0.95, 5.0, 15.0, 600),
]


def req(text: str, **kwargs) -> CompletionRequest:
    return CompletionRequest((Message("user", text),), **kwargs)


def names(decision) -> list[str]:
    return [s.name for s in decision.candidates]


def router() -> Router:
    return Router(SPECS, RouterConfig())


def test_complexity_grows_with_hard_cues_and_length() -> None:
    easy = estimate_complexity(req("What are your opening hours?"))
    hard = estimate_complexity(
        req("Analyze the trade-offs of this architecture step by step and debug the root cause.")
    )
    long = estimate_complexity(req("word " * 2000))
    assert easy < 0.1 < 0.6 < hard
    assert long >= 0.4


def test_cost_policy_picks_cheapest_adequate_and_chains_fallbacks() -> None:
    d = router().route(req("What are your opening hours?"), policy="cost")
    assert names(d) == ["small", "medium", "large"]


def test_cost_policy_skips_models_below_required_quality() -> None:
    hard = req("Analyze and compare these designs step by step, then debug the root cause. ```x```")
    d = router().route(hard, policy="cost")
    assert names(d)[0] != "small"
    assert names(d)[0] == "large" or d.min_quality <= 0.75


def test_quality_policy_prefers_best_first() -> None:
    assert names(router().route(req("hi"), policy="quality")) == ["large", "medium", "small"]


def test_balanced_sits_between_cost_and_quality() -> None:
    d = router().route(req("hi"), policy="balanced")
    assert names(d)[0] == "medium"


def test_explicit_min_quality_overrides_heuristic() -> None:
    d = router().route(req("hi"), policy="cost", min_quality=0.9)
    assert names(d)[0] == "large"


def test_max_cost_filters_expensive_models() -> None:
    d = router().route(req("hi", max_tokens=200), policy="quality", max_cost_usd=0.0005)
    assert "large" not in names(d)
    assert d.filtered["large"] == "over max_cost_usd"


def test_latency_budget_filters_slow_models() -> None:
    lat = {"small": 80.0, "medium": 250.0, "large": 600.0}
    d = router().route(
        req("hi"), policy="quality", latency_budget_ms=300, latency_ms=lambda n: lat[n]
    )
    assert names(d) == ["medium", "small"]


def test_latency_budget_keeps_fastest_if_nothing_fits() -> None:
    lat = {"small": 80.0, "medium": 250.0, "large": 600.0}
    d = router().route(
        req("hi"), policy="quality", latency_budget_ms=10, latency_ms=lambda n: lat[n]
    )
    assert names(d) == ["small"]


def test_pinned_model_goes_first_with_better_fallbacks() -> None:
    d = router().route(req("hi"), policy="cost", pinned="medium")
    assert names(d) == ["medium", "large", "small"] and d.policy == "pinned"


def test_unknown_policy_rejected() -> None:
    import pytest

    with pytest.raises(ValueError, match="policy"):
        router().route(req("hi"), policy="vibes")


def test_costs_scale_with_tokens() -> None:
    r = router()
    short, long = req("hi", max_tokens=100), req("hi " * 500, max_tokens=100)
    assert r.plan_cost(SPECS[0], long) > r.plan_cost(SPECS[0], short)
    assert r.worst_case_cost(SPECS[0], short) >= r.plan_cost(SPECS[0], short)
