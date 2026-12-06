"""The gateway pipeline: auth'd tenant in, completion out.

    rate limit -> PII redaction -> cache lookup -> route -> (budget reserve -> breaker ->
    provider call, falling back down the candidate list) -> cache store -> restore PII

Everything that touches a provider sees only redacted text. Logs carry ids, counts, costs and
timings, never prompt or response text.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from llm_gateway.breaker import CircuitBreaker, State
from llm_gateway.cache import CacheEntry, SemanticCache, exact_key
from llm_gateway.config import GatewayConfig, TenantConfig
from llm_gateway.embeddings import build_embedder
from llm_gateway.errors import (
    BadRequest,
    BudgetExceeded,
    NoProviderAvailable,
    PIIBlocked,
    RateLimited,
    UpstreamFailed,
)
from llm_gateway.limits import SpendBudget, TokenBucket
from llm_gateway.logging_setup import log_event
from llm_gateway.metrics import Metrics
from llm_gateway.models import CompletionRequest, Message, ProviderError, ProviderSpec
from llm_gateway.pii import SENSITIVE_TYPES, Redactor, restore
from llm_gateway.providers import Provider, build_provider
from llm_gateway.router import Router

_LATENCY_EWMA = 0.2


@dataclass(frozen=True)
class GatewayRequest:
    messages: tuple[Message, ...]
    model: str = "auto"  # "auto" routes; a provider name pins that provider first
    max_tokens: int = 256
    temperature: float = 0.0
    policy: str | None = None
    min_quality: float | None = None
    max_cost_usd: float | None = None
    latency_budget_ms: float | None = None
    bypass_cache: bool = False


@dataclass
class Attempt:
    provider: str
    outcome: str  # ok, error, timeout, skipped_breaker, skipped_budget
    detail: str = ""


@dataclass
class GatewayResult:
    request_id: str
    text: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    saved_usd: float
    cached: bool
    cache_similarity: float | None
    latency_ms: float
    provider_latency_ms: float
    attempts: list[Attempt] = field(default_factory=list)
    redactions: dict[str, int] = field(default_factory=dict)
    route_reason: str = ""

    @property
    def fallbacks(self) -> int:
        """Provider calls that failed before the one that succeeded."""
        return sum(1 for a in self.attempts if a.outcome in {"error", "timeout"})


class _Tenant:
    def __init__(self, config: TenantConfig, clock: Callable[[], float]) -> None:
        self.config = config
        self.bucket = TokenBucket(config.rate_per_sec, config.burst, clock)
        self.budget = SpendBudget(config.budget_usd, config.budget_window_s, clock)


class Gateway:
    def __init__(
        self,
        config: GatewayConfig,
        *,
        providers: list[Provider] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self._clock = clock
        self.providers: dict[str, Provider] = {
            p.name: p for p in (providers or [build_provider(c) for c in config.providers])
        }
        self.router = Router([p.spec for p in self.providers.values()], config.router)
        self.breakers = {
            name: CircuitBreaker(config.resilience.breaker, clock) for name in self.providers
        }
        self.tenants_by_key = {t.api_key: _Tenant(t, clock) for t in config.tenants}
        self.redactor = Redactor()
        self.cache = SemanticCache(
            build_embedder(
                config.cache.embedder, dim=config.cache.dim, st_model=config.cache.st_model
            ),
            threshold=config.cache.threshold,
            max_entries_per_namespace=config.cache.max_entries_per_namespace,
            ttl_s=config.cache.ttl_s,
            clock=clock,
        )
        self.metrics = Metrics()
        self._latency_ewma = {n: p.spec.typical_latency_ms for n, p in self.providers.items()}

    def tenant_for_key(self, api_key: str) -> _Tenant | None:
        return self.tenants_by_key.get(api_key)

    # ---------------------------------------------------------------- request path

    async def handle(self, tenant: _Tenant, request: GatewayRequest) -> GatewayResult:
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:16]
        cfg = tenant.config
        try:
            result = await self._handle(tenant, request, request_id, started)
        except Exception as exc:
            code = getattr(exc, "code", "internal_error")
            self.metrics.requests.inc(cfg.name, code, "false")
            log_event(
                "request_failed",
                request_id=request_id,
                tenant=cfg.name,
                error=code,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            raise
        self.metrics.requests.inc(cfg.name, "ok", str(result.cached).lower())
        self.metrics.latency.observe(result.latency_ms / 1000, str(result.cached).lower())
        log_event(
            "request",
            request_id=request_id,
            tenant=cfg.name,
            provider=result.provider,
            cached=result.cached,
            cache_similarity=result.cache_similarity,
            cost_usd=round(result.cost_usd, 8),
            saved_usd=round(result.saved_usd, 8),
            latency_ms=round(result.latency_ms, 2),
            attempts=[f"{a.provider}:{a.outcome}" for a in result.attempts],
            redactions=result.redactions,
            route=result.route_reason,
        )
        return result

    async def _handle(
        self, tenant: _Tenant, request: GatewayRequest, request_id: str, started: float
    ) -> GatewayResult:
        cfg = tenant.config
        if not request.messages:
            raise BadRequest("messages must not be empty")
        if request.model not in ("auto", *self.providers):
            raise BadRequest(f"unknown model {request.model!r}")

        allowed, retry_after = tenant.bucket.try_acquire()
        if not allowed:
            self.metrics.rejections.inc("rate_limited")
            raise RateLimited(
                "rate limit exceeded",
                headers={"Retry-After": str(max(1, int(retry_after + 0.999)))},
            )

        # 1. PII: everything downstream sees only redacted messages.
        if cfg.pii_mode == "off":
            messages, mapping, counts = request.messages, {}, Counter()
        else:
            redaction = self.redactor.redact_messages(request.messages)
            messages, mapping, counts = redaction.messages, redaction.mapping, redaction.counts
            if cfg.pii_mode == "block" and redaction.found_sensitive:
                self.metrics.rejections.inc("pii_blocked")
                kinds = sorted(k for k in counts if k in SENSITIVE_TYPES)
                raise PIIBlocked(f"request contains sensitive data: {', '.join(kinds)}")
            for kind, number in counts.items():
                self.metrics.pii.inc(kind, amount=number)

        provider_request = CompletionRequest(messages, request.max_tokens, request.temperature)

        # 2. Cache.
        namespace = self._namespace(cfg.name, request, messages)
        cacheable = (
            self.config.cache.enabled
            and cfg.cache_enabled
            and not request.bypass_cache
            and request.temperature <= self.config.cache.max_temperature
        )
        last_user = provider_request.last_user_text
        if cacheable:
            hit = self.cache.lookup(namespace, last_user)
            self.metrics.cache.inc("hit" if hit else "miss")
            if hit:
                entry = hit.entry
                self.metrics.saved.inc(cfg.name, amount=entry.cost_usd)
                return GatewayResult(
                    request_id=request_id,
                    text=restore(entry.text, mapping),
                    provider=entry.provider,
                    prompt_tokens=entry.prompt_tokens,
                    completion_tokens=entry.completion_tokens,
                    cost_usd=0.0,
                    saved_usd=entry.cost_usd,
                    cached=True,
                    cache_similarity=round(hit.similarity, 4),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    provider_latency_ms=0.0,
                    redactions=dict(counts),
                    route_reason="cache hit",
                )

        # 3. Route.
        policy = request.policy or cfg.default_policy
        if tenant.budget.remaining_fraction < cfg.degrade_below_fraction:
            policy = "cost"  # running low on budget: stop paying for quality
        decision = self.router.route(
            provider_request,
            policy=policy,
            min_quality=request.min_quality,
            max_cost_usd=request.max_cost_usd,
            latency_budget_ms=request.latency_budget_ms,
            latency_ms=lambda name: self._latency_ewma[name],
            pinned=None if request.model == "auto" else request.model,
        )

        # 4. Call providers down the candidate list.
        resilience = self.config.resilience
        attempts: list[Attempt] = []
        calls = 0
        budget_skips = 0
        # Providers skipped for an open breaker are queued again at the end as a last resort:
        # a request that would otherwise fail is allowed to probe them.
        queue: list[tuple[ProviderSpec, bool]] = [(s, True) for s in decision.candidates]
        index = 0
        while index < len(queue):
            spec, honor_breaker = queue[index]
            index += 1
            if calls >= resilience.max_attempts:
                break
            breaker = self.breakers[spec.name]
            reserve = self.router.worst_case_cost(spec, provider_request)
            if not tenant.budget.try_reserve(reserve):
                attempts.append(Attempt(spec.name, "skipped_budget"))
                budget_skips += 1
                continue
            if honor_breaker and not breaker.allow():
                tenant.budget.release(reserve)
                attempts.append(Attempt(spec.name, "skipped_breaker"))
                if resilience.last_resort:
                    queue.append((spec, False))
                continue
            calls += 1
            record = honor_breaker  # last-resort calls do not move the breaker's state
            try:
                result = await asyncio.wait_for(
                    self.providers[spec.name].complete(provider_request),
                    timeout=resilience.attempt_timeout_s,
                )
            except TimeoutError:
                tenant.budget.release(reserve)
                if record:
                    breaker.record_failure()
                self._record_provider(spec.name, "timeout")
                attempts.append(
                    Attempt(spec.name, "timeout", "" if honor_breaker else "last_resort")
                )
                continue
            except ProviderError as exc:
                tenant.budget.release(reserve)
                if not exc.retryable:
                    self._record_provider(spec.name, "rejected")
                    if record:
                        breaker.record_success()  # the provider is healthy; the request is bad
                    raise BadRequest(f"provider rejected the request ({exc.kind})") from exc
                if record:
                    breaker.record_failure()
                self._record_provider(spec.name, "error")
                attempts.append(Attempt(spec.name, "error", exc.kind))
                continue

            if record:
                breaker.record_success()
            cost = spec.cost(result.prompt_tokens, result.completion_tokens)
            tenant.budget.settle(reserve, cost)
            attempts.append(Attempt(spec.name, "ok", "" if honor_breaker else "last_resort"))
            self._record_provider(spec.name, "ok", result.latency_s)
            self._latency_ewma[spec.name] += _LATENCY_EWMA * (
                result.latency_s * 1000 - self._latency_ewma[spec.name]
            )
            self.metrics.cost.inc(cfg.name, spec.name, amount=cost)
            if any(a.outcome in {"error", "timeout"} for a in attempts):
                self.metrics.fallbacks.inc()
            if cacheable:
                self.cache.store(
                    namespace,
                    last_user,
                    CacheEntry(
                        result.text,
                        spec.name,
                        result.prompt_tokens,
                        result.completion_tokens,
                        cost,
                        self._clock(),
                    ),
                )
            return GatewayResult(
                request_id=request_id,
                text=restore(result.text, mapping),
                provider=spec.name,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                cost_usd=cost,
                saved_usd=0.0,
                cached=False,
                cache_similarity=None,
                latency_ms=(time.perf_counter() - started) * 1000,
                provider_latency_ms=result.latency_s * 1000,
                attempts=attempts,
                redactions=dict(counts),
                route_reason=decision.reason,
            )

        # Nothing succeeded.
        summary = ", ".join(f"{a.provider}:{a.outcome}" for a in attempts)
        if calls == 0 and budget_skips:
            self.metrics.rejections.inc("budget_exceeded")
            raise BudgetExceeded("tenant budget exhausted for this request", attempts=summary)
        if calls == 0:
            self.metrics.rejections.inc("no_provider")
            raise NoProviderAvailable("all providers are unavailable", attempts=summary)
        self.metrics.rejections.inc("upstream_failed")
        raise UpstreamFailed(f"all providers failed ({summary})", attempts=summary)

    # ---------------------------------------------------------------- helpers

    def _namespace(
        self, tenant: str, request: GatewayRequest, messages: tuple[Message, ...]
    ) -> str:
        """Entries are shared only within a tenant, a pinned model and an identical context."""
        context = "\n".join(f"{m.role}:{exact_key(m.content)}" for m in messages[:-1])
        digest = hashlib.sha1(context.encode()).hexdigest()[:12]
        return f"{tenant}|{request.model}|{request.max_tokens}|{digest}"

    def _record_provider(self, name: str, outcome: str, latency_s: float | None = None) -> None:
        self.metrics.provider_calls.inc(name, outcome)
        if latency_s is not None:
            self.metrics.provider_latency.observe(latency_s, name)
        for provider, breaker in self.breakers.items():
            self.metrics.breaker_state.set(
                provider, value=0.0 if breaker.state is State.CLOSED else 1.0
            )

    def provider_status(self) -> list[dict[str, object]]:
        return [
            {
                "name": name,
                "quality": provider.spec.quality,
                "breaker": self.breakers[name].state.value,
                "breaker_trips": self.breakers[name].trips,
                "latency_ewma_ms": round(self._latency_ewma[name], 1),
            }
            for name, provider in self.providers.items()
        ]

    def stats(self) -> dict[str, object]:
        m = self.metrics
        return {
            "requests": int(m.requests.total()),
            "cost_usd": round(m.cost.total(), 10),
            "saved_usd": round(m.saved.total(), 10),
            "fallbacks": int(m.fallbacks.total()),
            "cache": {
                "entries": len(self.cache),
                "lookups": self.cache.stats.lookups,
                "exact_hits": self.cache.stats.exact_hits,
                "semantic_hits": self.cache.stats.semantic_hits,
                "guard_rejections": self.cache.stats.guard_rejections,
                "hit_rate": round(self.cache.stats.hit_rate, 4),
            },
            "providers": self.provider_status(),
        }

    async def aclose(self) -> None:
        for provider in self.providers.values():
            await provider.aclose()
