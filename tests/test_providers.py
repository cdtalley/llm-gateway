from __future__ import annotations

import asyncio

import httpx
import pytest

from llm_gateway.config import ProviderConfig
from llm_gateway.models import CompletionRequest, Message, ProviderError, ProviderSpec
from llm_gateway.providers import OpenAICompatibleProvider, build_provider
from llm_gateway.providers.mock import MockProvider, prompt_digest

SPEC = ProviderSpec("mock", 0.7, 1.0, 2.0, 50)


async def instant(_: float) -> None:
    return None


def req(text: str = "hello", **kwargs) -> CompletionRequest:
    return CompletionRequest((Message("user", text),), **kwargs)


def test_mock_is_deterministic_and_prompt_dependent() -> None:
    a = asyncio.run(MockProvider(SPEC, sleep=instant).complete(req("hello world")))
    b = asyncio.run(MockProvider(SPEC, sleep=instant).complete(req("Hello   World ")))
    c = asyncio.run(MockProvider(SPEC, sleep=instant).complete(req("something else")))
    assert a.text == b.text != c.text
    assert a.meta["digest"] == prompt_digest(req("hello world"))
    assert a.completion_tokens > 0 and a.prompt_tokens > 0


def test_mock_respects_max_tokens() -> None:
    result = asyncio.run(MockProvider(SPEC, sleep=instant).complete(req(max_tokens=10)))
    assert result.completion_tokens <= 12


def test_mock_failure_rate_is_close_to_configured() -> None:
    provider = MockProvider(SPEC, failure_rate=0.3, seed=7, sleep=instant)
    failures = 0
    for i in range(2000):
        try:
            asyncio.run(provider.complete(req(f"q{i}")))
        except ProviderError as exc:
            assert exc.retryable
            failures += 1
    assert 0.25 < failures / 2000 < 0.35


def test_mock_failures_are_reproducible_for_a_seed() -> None:
    def run() -> list[bool]:
        p = MockProvider(SPEC, failure_rate=0.5, seed=3, sleep=instant)
        out = []
        for _ in range(30):
            try:
                asyncio.run(p.complete(req()))
                out.append(True)
            except ProviderError:
                out.append(False)
        return out

    assert run() == run()


def test_mock_latency_is_configurable() -> None:
    slept: list[float] = []

    async def record(seconds: float) -> None:
        slept.append(seconds)

    provider = MockProvider(SPEC, jitter_ms=0, sleep=record)
    asyncio.run(provider.complete(req()))
    provider.set_fault(extra_latency_ms=100)
    asyncio.run(provider.complete(req()))
    assert slept == [pytest.approx(0.05), pytest.approx(0.15)]


def _adapter(handler) -> OpenAICompatibleProvider:
    client = httpx.AsyncClient(
        base_url="https://llm.example/v1", transport=httpx.MockTransport(handler)
    )
    return OpenAICompatibleProvider(SPEC, base_url="", model="m-1", client=client)


def test_openai_adapter_success_and_payload() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["json"] = request.read().decode()
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hi there"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    result = asyncio.run(_adapter(handler).complete(req("yo", max_tokens=50)))
    assert seen["url"] == "https://llm.example/v1/chat/completions"
    assert '"model":"m-1"' in seen["json"].replace(" ", "")
    assert (result.text, result.prompt_tokens, result.completion_tokens) == ("hi there", 7, 3)


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (503, True), (400, False)]
)
def test_openai_adapter_error_classification(status: int, retryable: bool) -> None:
    adapter = _adapter(lambda r: httpx.Response(status, json={}))
    with pytest.raises(ProviderError) as info:
        asyncio.run(adapter.complete(req()))
    assert info.value.retryable is retryable


def test_openai_adapter_timeout_and_malformed() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError) as timeout:
        asyncio.run(_adapter(boom).complete(req()))
    assert timeout.value.kind == "timeout"
    with pytest.raises(ProviderError) as bad:
        asyncio.run(_adapter(lambda r: httpx.Response(200, json={"nope": 1})).complete(req()))
    assert bad.value.kind == "malformed"


def test_build_provider_from_config() -> None:
    assert isinstance(build_provider(ProviderConfig(name="m")), MockProvider)
    with pytest.raises(ValueError, match="unknown provider type"):
        build_provider(ProviderConfig(name="x", type="carrier-pigeon"))
