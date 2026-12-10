"""Record four deterministic gateway scenarios into docs/request_traces.json.

Used by the live demo's client-side request-replay panel. Re-run when gateway
behavior that these scenarios exercise changes:

    python benchmarks/request_traces.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from llm_gateway import Gateway, GatewayRequest  # noqa: E402
from llm_gateway.config import from_dict  # noqa: E402
from llm_gateway.models import Message, ProviderSpec  # noqa: E402
from llm_gateway.providers.mock import MockProvider  # noqa: E402


async def no_sleep(_: float) -> None:
    return None


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_config():
    return from_dict(
        {
            "providers": [
                {
                    "name": "mock-small",
                    "quality": 0.55,
                    "input_per_mtok": 0.15,
                    "output_per_mtok": 0.6,
                },
                {
                    "name": "mock-medium",
                    "quality": 0.75,
                    "input_per_mtok": 0.8,
                    "output_per_mtok": 3.2,
                },
                {
                    "name": "mock-large",
                    "quality": 0.95,
                    "input_per_mtok": 5.0,
                    "output_per_mtok": 15.0,
                },
            ],
            "tenants": [
                {
                    "name": "demo",
                    "api_key": "k-demo",
                    "default_policy": "cost",
                    "budget_usd": 10.0,
                },
            ],
            "cache": {"threshold": 0.88},
        }
    )


def make_providers(config, **faults):
    providers = []
    for index, pc in enumerate(config.providers):
        spec = ProviderSpec(pc.name, pc.quality, pc.input_per_mtok, pc.output_per_mtok, 100)
        providers.append(
            MockProvider(spec, failure_rate=faults.get(pc.name, 0.0), seed=index, sleep=no_sleep)
        )
    return providers


async def ask(gw: Gateway, text: str):
    return await gw.handle(gw.tenant_for_key("k-demo"), GatewayRequest((Message("user", text),)))


def serialize(result, *, prompt, kind, label, note, primed=None, provider_saw=None):
    return {
        "id": kind,
        "label": label,
        "note": note,
        "prompt": prompt,
        "primed_with": primed,
        "route": result.provider,
        "route_reason": result.route_reason,
        "cache_hit": result.cached,
        "cache_similarity": None
        if result.cache_similarity is None
        else round(float(result.cache_similarity), 4),
        "cost_usd": round(float(result.cost_usd), 8),
        "saved_usd": round(float(result.saved_usd), 8),
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "redactions": dict(result.redactions),
        "attempts": [
            {"provider": a.provider, "outcome": a.outcome, "detail": a.detail}
            for a in result.attempts
        ],
        "fallbacks": result.fallbacks,
        "provider_saw": provider_saw,
        "response_preview": result.text[:160],
    }


async def main() -> None:
    clock = FakeClock()
    by_id = {}

    cfg = make_config()
    gw = Gateway(cfg, providers=make_providers(cfg), clock=clock)
    prompt_new = "What are your business hours?"
    r = await ask(gw, prompt_new)
    assert not r.cached and r.provider == "mock-small"
    by_id["new"] = serialize(
        r,
        prompt=prompt_new,
        kind="new",
        label="New question",
        note="First ask of this FAQ. Cost policy routes to mock-small; cache miss.",
    )

    cfg2 = make_config()
    gw2 = Gateway(cfg2, providers=make_providers(cfg2), clock=clock)
    prime = "How do I reset my password?"
    first = await ask(gw2, prime)
    prompt_repeat = "how do i reset my password"
    r2 = await ask(gw2, prompt_repeat)
    assert r2.cached and r2.cost_usd == 0.0 and abs(r2.saved_usd - first.cost_usd) < 1e-12
    by_id["repeat"] = serialize(
        r2,
        prompt=prompt_repeat,
        kind="repeat",
        primed=prime,
        label="Repeat question",
        note="Same FAQ asked again (normalized). Exact cache hit; no provider call; cost is $0.",
    )

    cfg3 = make_config()
    providers3 = make_providers(cfg3)
    seen: list[str] = []
    original = providers3[0].complete

    async def spy(request):
        seen.append(request.last_user_text)
        return await original(request)

    providers3[0].complete = spy  # type: ignore[method-assign]
    gw3 = Gateway(cfg3, providers=providers3, clock=clock)
    prompt_pii = "Send the receipt for order 10012 to maria.4821@example.com"
    r3 = await ask(gw3, prompt_pii)
    assert r3.redactions.get("EMAIL") == 1
    assert "maria.4821@example.com" not in seen[0] and "[EMAIL_1]" in seen[0]
    by_id["pii"] = serialize(
        r3,
        prompt=prompt_pii,
        kind="pii",
        label="PII-bearing",
        note="Email redacted before the provider and the cache. Provider saw a placeholder, not the raw address.",
        provider_saw=seen[0],
    )

    cfg4 = make_config()
    gw4 = Gateway(cfg4, providers=make_providers(cfg4, **{"mock-small": 1.0}), clock=clock)
    prompt_down = "How do I cancel my subscription?"
    r4 = await ask(gw4, prompt_down)
    assert r4.provider == "mock-medium" and r4.fallbacks == 1
    by_id["provider_down"] = serialize(
        r4,
        prompt=prompt_down,
        kind="provider_down",
        label="Provider down",
        note="mock-small always errors. Gateway falls back to the next provider on the cost-ordered chain.",
    )

    out = {
        "note": "Deterministic gateway runs against mock providers (seeded). Numbers come from the gateway itself; prompts are from the synthetic workload.",
        "seed": 42,
        "scenarios": [by_id[k] for k in ("repeat", "new", "pii", "provider_down")],
    }
    path = ROOT / "docs" / "request_traces.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {path}")


if __name__ == "__main__":
    asyncio.run(main())
