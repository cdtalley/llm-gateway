from __future__ import annotations

import asyncio

import pytest

from llm_gateway import Gateway, GatewayRequest
from llm_gateway.config import from_dict
from llm_gateway.models import Message, ProviderSpec
from llm_gateway.providers.mock import MockProvider


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def no_sleep(_: float) -> None:
    return None


def make_config(**overrides):
    base = {
        "providers": [
            {"name": "small", "quality": 0.55, "input_per_mtok": 0.15, "output_per_mtok": 0.6},
            {"name": "medium", "quality": 0.75, "input_per_mtok": 0.8, "output_per_mtok": 3.2},
            {"name": "large", "quality": 0.95, "input_per_mtok": 5.0, "output_per_mtok": 15.0},
        ],
        "tenants": [
            {"name": "acme", "api_key": "k-acme", "default_policy": "cost", "budget_usd": 1.0},
            {"name": "globex", "api_key": "k-globex", "default_policy": "cost", "budget_usd": 1.0},
        ],
    }
    base.update(overrides)
    return from_dict(base)


def make_providers(config, **faults) -> list[MockProvider]:
    providers = []
    for index, pc in enumerate(config.providers):
        spec = ProviderSpec(pc.name, pc.quality, pc.input_per_mtok, pc.output_per_mtok, 100)
        providers.append(
            MockProvider(spec, failure_rate=faults.get(pc.name, 0.0), seed=index, sleep=no_sleep)
        )
    return providers


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def gateway(clock):
    config = make_config()
    return Gateway(config, providers=make_providers(config), clock=clock)


def ask(gateway: Gateway, key: str, text: str, **kwargs):
    tenant = gateway.tenant_for_key(key)
    assert tenant is not None
    request = GatewayRequest((Message("user", text),), **kwargs)
    return asyncio.run(gateway.handle(tenant, request))
