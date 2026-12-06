"""Deterministic mock provider with configurable latency and failure rate.

The answer text is a pure function of the (normalized) prompt, so tests and load runs are
reproducible and a cache hit can be checked against the answer a fresh call would give.
Failures are drawn from a seeded RNG, so a given call sequence fails the same way every run.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import re
import time

from llm_gateway.models import CompletionRequest, ProviderError, ProviderResult, ProviderSpec
from llm_gateway.providers.base import Provider
from llm_gateway.tokens import estimate_tokens

_WS = re.compile(r"\s+")
_FILLER = (
    "the", "request", "was", "processed", "and", "a", "grounded", "response", "is", "returned",
    "with", "steps", "details", "for", "your", "review",
)  # fmt: skip


def prompt_digest(request: CompletionRequest) -> str:
    """Stable 8-hex-character fingerprint of the conversation."""
    joined = "\n".join(
        f"{m.role}:{_WS.sub(' ', m.content.strip().lower())}" for m in request.messages
    )
    return hashlib.sha1(joined.encode()).hexdigest()[:8]


class MockProvider(Provider):
    def __init__(
        self,
        spec: ProviderSpec,
        *,
        jitter_ms: float = 0.0,
        failure_rate: float = 0.0,
        seed: int = 0,
        sleep=asyncio.sleep,
    ) -> None:
        self.spec = spec
        self.jitter_ms = jitter_ms
        self.failure_rate = failure_rate
        self.extra_latency_ms = 0.0
        self._rng = random.Random(seed)
        self._sleep = sleep
        self.calls = 0
        self.failures = 0

    def set_fault(
        self, *, failure_rate: float | None = None, extra_latency_ms: float | None = None
    ):
        """Inject (or clear) faults at runtime. Used by tests and the load test."""
        if failure_rate is not None:
            self.failure_rate = failure_rate
        if extra_latency_ms is not None:
            self.extra_latency_ms = extra_latency_ms

    def _latency_s(self) -> float:
        jitter = self._rng.uniform(-self.jitter_ms, self.jitter_ms)
        return max(0.0, self.spec.typical_latency_ms + self.extra_latency_ms + jitter) / 1000

    async def complete(self, request: CompletionRequest) -> ProviderResult:
        self.calls += 1
        started = time.perf_counter()
        latency = self._latency_s()
        if self._rng.random() < self.failure_rate:
            self.failures += 1
            # A failing upstream usually fails after some delay, not instantly.
            await self._sleep(latency * 0.5)
            raise ProviderError(f"{self.name}: injected 503", kind="http_503", retryable=True)
        await self._sleep(latency)

        digest = prompt_digest(request)
        target_tokens = min(request.max_tokens, 40 + int(digest, 16) % 120)
        words = [f"[{self.name}] answer:{digest}"]
        while estimate_tokens(" ".join(words)) < target_tokens:
            words.append(_FILLER[(len(words) + int(digest[0], 16)) % len(_FILLER)])
        text = " ".join(words)
        prompt_tokens = sum(estimate_tokens(m.content) for m in request.messages)
        return ProviderResult(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(text),
            latency_s=time.perf_counter() - started,
            provider=self.name,
            meta={"digest": digest},
        )
