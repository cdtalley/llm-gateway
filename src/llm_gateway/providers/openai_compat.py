"""Adapter for any OpenAI-compatible ``/chat/completions`` endpoint (OpenAI, vLLM, Ollama, ...)."""

from __future__ import annotations

import time

import httpx

from llm_gateway.models import CompletionRequest, ProviderError, ProviderResult, ProviderSpec
from llm_gateway.providers.base import Provider
from llm_gateway.tokens import estimate_tokens


class OpenAICompatibleProvider(Provider):
    def __init__(
        self,
        spec: ProviderSpec,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_s: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.spec = spec
        self.model = model
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"), headers=headers, timeout=timeout_s
        )

    async def complete(self, request: CompletionRequest) -> ProviderResult:
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        started = time.perf_counter()
        try:
            response = await self._client.post("/chat/completions", json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"{self.name}: timeout", kind="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name}: {type(exc).__name__}", kind="network") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise ProviderError(
                f"{self.name}: HTTP {response.status_code}", kind=f"http_{response.status_code}"
            )
        if response.status_code >= 400:
            # The request itself is bad; other providers would reject it too.
            raise ProviderError(
                f"{self.name}: HTTP {response.status_code}",
                kind=f"http_{response.status_code}",
                retryable=False,
            )
        try:
            body = response.json()
            text = body["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.name}: malformed response", kind="malformed") from exc

        usage = body.get("usage") or {}
        prompt_tokens = int(
            usage.get("prompt_tokens") or sum(estimate_tokens(m.content) for m in request.messages)
        )
        completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(text))
        return ProviderResult(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_s=time.perf_counter() - started,
            provider=self.name,
        )

    async def aclose(self) -> None:
        await self._client.aclose()
