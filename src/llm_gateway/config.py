"""Configuration: plain dataclasses, loadable from a TOML file or a dict."""

from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llm_gateway.breaker import BreakerConfig


@dataclass
class ProviderConfig:
    name: str
    type: str = "mock"  # "mock" or "openai_compatible"
    quality: float = 0.7  # 0..1, relative answer quality used by the router
    input_per_mtok: float = 1.0  # USD per million prompt tokens
    output_per_mtok: float = 2.0  # USD per million completion tokens
    latency_ms: float = 200.0  # mock: mean latency. openai_compatible: router prior only
    jitter_ms: float = 40.0  # mock only
    failure_rate: float = 0.0  # mock only
    seed: int = 0  # mock only
    base_url: str = ""  # openai_compatible only
    api_key_env: str = ""  # openai_compatible: env var that holds the key
    model: str = ""  # openai_compatible: upstream model name


@dataclass
class TenantConfig:
    name: str
    api_key: str
    rate_per_sec: float = 50.0
    burst: float = 100.0
    budget_usd: float = 10.0
    budget_window_s: float = 86_400.0
    pii_mode: str = "redact"  # "redact", "block" (reject if secrets/IDs found) or "off"
    restore_pii: bool = True  # put redacted values back into the response for this caller
    default_policy: str = "balanced"  # "cost", "quality" or "balanced"
    cache_enabled: bool = True
    degrade_below_fraction: float = 0.2  # force the cost policy when this little budget is left


@dataclass
class CacheConfig:
    enabled: bool = True
    threshold: float = 0.88  # cosine similarity needed for a semantic hit
    max_entries_per_namespace: int = 2000
    ttl_s: float = 3600.0
    max_temperature: float = 0.3  # do not cache sampled (high temperature) requests
    embedder: str = "hashing"  # "hashing" (no model download) or "sentence-transformers"
    dim: int = 512
    st_model: str = "sentence-transformers/all-MiniLM-L6-v2"


@dataclass
class RouterConfig:
    balanced_cost_weight: float = 0.35  # how much cost matters against quality in "balanced"
    expected_completion_tokens: int = 150  # planning figure for cost estimates


@dataclass
class ResilienceConfig:
    max_attempts: int = 3
    attempt_timeout_s: float = 5.0
    last_resort: bool = True  # probe open-breaker providers rather than fail a request
    breaker: BreakerConfig = field(default_factory=BreakerConfig)


@dataclass
class GatewayConfig:
    providers: list[ProviderConfig] = field(default_factory=list)
    tenants: list[TenantConfig] = field(default_factory=list)
    cache: CacheConfig = field(default_factory=CacheConfig)
    router: RouterConfig = field(default_factory=RouterConfig)
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
    admin_key: str = ""  # empty disables the /v1/admin endpoints
    log_level: str = "INFO"


def _build(cls: type, data: dict[str, Any]) -> Any:
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"unknown {cls.__name__} keys: {sorted(unknown)}")
    return cls(**data)


def from_dict(data: dict[str, Any]) -> GatewayConfig:
    """Build a :class:`GatewayConfig` from a nested dict (the shape of the TOML file)."""
    data = dict(data)
    providers = [_build(ProviderConfig, p) for p in data.pop("providers", [])]
    tenants = [_build(TenantConfig, t) for t in data.pop("tenants", [])]
    cache = _build(CacheConfig, data.pop("cache", {}))
    router = _build(RouterConfig, data.pop("router", {}))
    res = dict(data.pop("resilience", {}))
    breaker = _build(BreakerConfig, res.pop("breaker", {}))
    resilience = _build(ResilienceConfig, {**res, "breaker": breaker})
    config = _build(
        GatewayConfig,
        {
            **data,
            "providers": providers,
            "tenants": tenants,
            "cache": cache,
            "router": router,
            "resilience": resilience,
        },
    )
    validate(config)
    return config


def validate(config: GatewayConfig) -> None:
    if not config.providers:
        raise ValueError("at least one provider is required")
    names = [p.name for p in config.providers]
    if len(set(names)) != len(names):
        raise ValueError("provider names must be unique")
    keys = [t.api_key for t in config.tenants]
    if len(set(keys)) != len(keys):
        raise ValueError("tenant api keys must be unique")
    for tenant in config.tenants:
        if tenant.pii_mode not in {"redact", "block", "off"}:
            raise ValueError(f"tenant {tenant.name}: bad pii_mode {tenant.pii_mode!r}")
        if tenant.default_policy not in {"cost", "quality", "balanced"}:
            raise ValueError(f"tenant {tenant.name}: bad default_policy")
    if not 0.0 < config.cache.threshold <= 1.0:
        raise ValueError("cache.threshold must be in (0, 1]")


def load_config(path: str | Path) -> GatewayConfig:
    with open(path, "rb") as handle:
        return from_dict(tomllib.load(handle))


def default_config() -> GatewayConfig:
    """Three mock providers (small, medium, large) and one demo tenant. No network needed.

    Prices are illustrative, chosen to have realistic ratios between tiers. They are not any
    vendor's price list.
    """
    return from_dict(
        {
            "providers": [
                {
                    "name": "mock-small",
                    "quality": 0.55,
                    "input_per_mtok": 0.15,
                    "output_per_mtok": 0.60,
                    "latency_ms": 80,
                    "jitter_ms": 20,
                    "seed": 1,
                },
                {
                    "name": "mock-medium",
                    "quality": 0.75,
                    "input_per_mtok": 0.80,
                    "output_per_mtok": 3.20,
                    "latency_ms": 250,
                    "jitter_ms": 60,
                    "seed": 2,
                },
                {
                    "name": "mock-large",
                    "quality": 0.95,
                    "input_per_mtok": 5.00,
                    "output_per_mtok": 15.00,
                    "latency_ms": 600,
                    "jitter_ms": 150,
                    "seed": 3,
                },
            ],
            "tenants": [{"name": "demo", "api_key": "demo-key", "budget_usd": 5.0}],
        }
    )
