"""Cost/quality router.

Routing is two steps. First, estimate how demanding the request is (a cheap heuristic over
length and task keywords) and turn that into a *minimum quality* a provider must offer. Second,
order the eligible providers by the tenant's policy:

* ``cost``     cheapest eligible provider first,
* ``quality``  highest quality first,
* ``balanced`` quality minus a weighted, normalized cost penalty.

Providers below the minimum quality are kept at the tail as a last resort, ordered by quality,
so a fallback chain always exists. Per-request cost and latency budgets filter candidates first.
The complexity heuristic is intentionally simple and inspectable; swap in a learned classifier
by passing your own ``complexity_fn``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from llm_gateway.config import RouterConfig
from llm_gateway.models import CompletionRequest, ProviderSpec
from llm_gateway.tokens import estimate_tokens

POLICIES = ("cost", "quality", "balanced")

_HARD_CUES = re.compile(
    r"(?i)\b(analy[sz]e|step[- ]by[- ]step|prove|derive|compare|trade-?offs?|refactor|debug"
    r"|architecture|design a|write (?:a|an) (?:function|program|script|class)|root cause"
    r"|optimi[sz]e|critique|evaluate)\b|```"
)


def estimate_complexity(request: CompletionRequest) -> float:
    """Score in [0, 1]. 0 is a short factual lookup, 1 is long multi-step reasoning or code."""
    text = " ".join(m.content for m in request.messages)
    length = min(estimate_tokens(text) / 600, 1.0) * 0.4
    cues = min(len(_HARD_CUES.findall(text)), 3) * 0.2
    turns = min(max(len(request.messages) - 2, 0) / 10, 1.0) * 0.1
    return min(length + cues + turns, 1.0)


@dataclass(frozen=True)
class RouteDecision:
    candidates: list[ProviderSpec]
    complexity: float
    min_quality: float
    policy: str
    reason: str
    filtered: dict[str, str] = field(default_factory=dict)  # provider -> why it was removed


class Router:
    def __init__(
        self,
        specs: list[ProviderSpec],
        config: RouterConfig,
        complexity_fn: Callable[[CompletionRequest], float] = estimate_complexity,
    ) -> None:
        self.specs = specs
        self.config = config
        self._complexity_fn = complexity_fn

    def plan_cost(self, spec: ProviderSpec, request: CompletionRequest) -> float:
        """Expected cost of this request on this provider (planning figure, not a bound)."""
        prompt = sum(estimate_tokens(m.content) for m in request.messages)
        completion = min(request.max_tokens, self.config.expected_completion_tokens)
        return spec.cost(prompt, completion)

    def worst_case_cost(self, spec: ProviderSpec, request: CompletionRequest) -> float:
        prompt = sum(estimate_tokens(m.content) for m in request.messages)
        return spec.cost(prompt, request.max_tokens)

    def route(
        self,
        request: CompletionRequest,
        *,
        policy: str,
        min_quality: float | None = None,
        max_cost_usd: float | None = None,
        latency_budget_ms: float | None = None,
        latency_ms: Callable[[str], float] | None = None,
        pinned: str | None = None,
    ) -> RouteDecision:
        if policy not in POLICIES:
            raise ValueError(f"unknown policy {policy!r}")
        complexity = self._complexity_fn(request)
        required = min_quality if min_quality is not None else 0.5 + 0.45 * complexity
        pool = list(self.specs)
        filtered: dict[str, str] = {}

        if pinned is not None:
            chosen = [s for s in pool if s.name == pinned]
            others = sorted((s for s in pool if s.name != pinned), key=lambda s: -s.quality)
            return RouteDecision(
                [*chosen, *others], complexity, required, "pinned", f"model pinned to {pinned}"
            )

        if max_cost_usd is not None:
            within = [s for s in pool if self.plan_cost(s, request) <= max_cost_usd]
            for spec in pool:
                if spec not in within:
                    filtered[spec.name] = "over max_cost_usd"
            pool = within
        if latency_budget_ms is not None and pool and latency_ms is not None:
            fast = [s for s in pool if latency_ms(s.name) <= latency_budget_ms]
            if not fast:  # nothing fits the budget: keep the fastest rather than fail
                fast = [min(pool, key=lambda s: latency_ms(s.name))]
            for spec in pool:
                if spec not in fast:
                    filtered[spec.name] = "over latency budget"
            pool = fast

        eligible = [s for s in pool if s.quality >= required]
        below = sorted((s for s in pool if s.quality < required), key=lambda s: -s.quality)
        if not eligible:  # nothing is good enough: use the best available first
            eligible, below = below[:1], below[1:]

        if policy == "cost":
            eligible.sort(key=lambda s: (self.plan_cost(s, request), -s.quality))
        elif policy == "quality":
            eligible.sort(key=lambda s: -s.quality)
        else:
            costs = [self.plan_cost(s, request) for s in eligible] or [1.0]
            top = max(costs) or 1.0
            weight = self.config.balanced_cost_weight
            eligible.sort(key=lambda s: -(s.quality - weight * self.plan_cost(s, request) / top))
        ordered = [*eligible, *below]
        reason = f"{policy} policy, complexity {complexity:.2f}, min quality {required:.2f}"
        return RouteDecision(ordered, complexity, required, policy, reason, filtered)
