"""Plain data types shared by providers, the router and the gateway."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class CompletionRequest:
    """What a provider receives. PII has already been redacted by the time this is built."""

    messages: tuple[Message, ...]
    max_tokens: int = 256
    temperature: float = 0.0

    @property
    def last_user_text(self) -> str:
        for message in reversed(self.messages):
            if message.role == "user":
                return message.content
        return self.messages[-1].content if self.messages else ""


@dataclass(frozen=True)
class ProviderResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float
    provider: str
    meta: dict[str, str] = field(default_factory=dict)


class ProviderError(Exception):
    """A provider call failed.

    ``retryable`` errors (timeouts, 5xx, 429) cause a fallback to the next provider.
    Non-retryable errors (a 400 caused by the request itself) are returned to the caller,
    because every other provider would reject the same request.
    """

    def __init__(self, message: str, *, kind: str = "error", retryable: bool = True) -> None:
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


@dataclass(frozen=True)
class ProviderSpec:
    """Static facts the router needs about a provider. Prices are USD per million tokens."""

    name: str
    quality: float
    input_per_mtok: float
    output_per_mtok: float
    typical_latency_ms: float

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (
            prompt_tokens * self.input_per_mtok + completion_tokens * self.output_per_mtok
        ) / 1_000_000
