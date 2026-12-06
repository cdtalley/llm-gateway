"""The provider interface. Anything that can turn a request into text can sit behind the gateway."""

from __future__ import annotations

from abc import ABC, abstractmethod

from llm_gateway.models import CompletionRequest, ProviderResult, ProviderSpec


class Provider(ABC):
    spec: ProviderSpec

    @property
    def name(self) -> str:
        return self.spec.name

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> ProviderResult:
        """Return a completion or raise :class:`llm_gateway.models.ProviderError`."""

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        """Release network resources. Default: nothing to release."""
