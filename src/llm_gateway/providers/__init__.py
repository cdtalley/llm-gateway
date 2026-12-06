"""Provider construction from config."""

from __future__ import annotations

import os

from llm_gateway.config import ProviderConfig
from llm_gateway.models import ProviderSpec
from llm_gateway.providers.base import Provider
from llm_gateway.providers.mock import MockProvider
from llm_gateway.providers.openai_compat import OpenAICompatibleProvider

__all__ = ["MockProvider", "OpenAICompatibleProvider", "Provider", "build_provider"]


def build_provider(config: ProviderConfig) -> Provider:
    spec = ProviderSpec(
        name=config.name,
        quality=config.quality,
        input_per_mtok=config.input_per_mtok,
        output_per_mtok=config.output_per_mtok,
        typical_latency_ms=config.latency_ms,
    )
    if config.type == "mock":
        return MockProvider(
            spec, jitter_ms=config.jitter_ms, failure_rate=config.failure_rate, seed=config.seed
        )
    if config.type == "openai_compatible":
        return OpenAICompatibleProvider(
            spec,
            base_url=config.base_url,
            model=config.model,
            api_key=os.environ.get(config.api_key_env, "") if config.api_key_env else "",
        )
    raise ValueError(f"unknown provider type {config.type!r}")
