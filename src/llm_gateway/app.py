"""FastAPI surface: an OpenAI-style chat completions endpoint plus health, metrics and admin."""

from __future__ import annotations

import hmac
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from llm_gateway.config import GatewayConfig, default_config
from llm_gateway.errors import BadRequest, GatewayError, Unauthorized
from llm_gateway.gateway import Gateway, GatewayRequest, GatewayResult
from llm_gateway.logging_setup import setup_logging
from llm_gateway.models import Message
from llm_gateway.providers.mock import MockProvider
from llm_gateway.router import POLICIES


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(system|user|assistant)$")
    content: str = Field(min_length=1, max_length=100_000)


class GatewayOptions(BaseModel):
    policy: str | None = None
    min_quality: float | None = Field(default=None, ge=0, le=1)
    max_cost_usd: float | None = Field(default=None, gt=0)
    latency_budget_ms: float | None = Field(default=None, gt=0)
    bypass_cache: bool = False


class ChatRequest(BaseModel):
    model: str = "auto"
    messages: list[ChatMessage] = Field(min_length=1)
    max_tokens: int = Field(default=256, ge=1, le=8192)
    temperature: float = Field(default=0.0, ge=0, le=2)
    gateway: GatewayOptions = Field(default_factory=GatewayOptions)


class FaultRequest(BaseModel):
    failure_rate: float | None = Field(default=None, ge=0, le=1)
    extra_latency_ms: float | None = Field(default=None, ge=0)


def _error(exc: GatewayError) -> JSONResponse:
    body = {"error": {"message": exc.message, "type": exc.code, **exc.details}}
    return JSONResponse(body, status_code=exc.status, headers=exc.headers)


def _render(result: GatewayResult) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{result.request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": result.provider,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": result.text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_tokens": result.prompt_tokens + result.completion_tokens,
        },
        "gateway": {
            "request_id": result.request_id,
            "provider": result.provider,
            "cached": result.cached,
            "cache_similarity": result.cache_similarity,
            "cost_usd": round(result.cost_usd, 8),
            "saved_usd": round(result.saved_usd, 8),
            "latency_ms": round(result.latency_ms, 2),
            "provider_latency_ms": round(result.provider_latency_ms, 2),
            "attempts": [
                {"provider": a.provider, "outcome": a.outcome, "detail": a.detail}
                for a in result.attempts
            ],
            "fallbacks": result.fallbacks,
            "redactions": result.redactions,
            "route": result.route_reason,
        },
    }


def create_app(config: GatewayConfig | None = None, gateway: Gateway | None = None) -> FastAPI:
    config = config or default_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging(config.log_level)
        app.state.gateway = gateway or Gateway(config)
        yield
        await app.state.gateway.aclose()

    app = FastAPI(title="llm-gateway", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(GatewayError)
    async def _gateway_error(_: Request, exc: GatewayError) -> JSONResponse:
        return _error(exc)

    def _gw(request: Request) -> Gateway:
        return request.app.state.gateway

    def _require_admin(request: Request, key: str | None) -> None:
        if not config.admin_key:
            raise Unauthorized("admin API is disabled")
        if key is None or not hmac.compare_digest(key, config.admin_key):
            raise Unauthorized("bad admin key")

    @app.post("/v1/chat/completions")
    async def chat(
        body: ChatRequest, request: Request, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        gw = _gw(request)
        token = (authorization or "").removeprefix("Bearer ").strip()
        tenant = gw.tenant_for_key(token) if token else None
        if tenant is None:
            raise Unauthorized("missing or unknown API key")
        if body.gateway.policy is not None and body.gateway.policy not in POLICIES:
            raise BadRequest(f"policy must be one of {', '.join(POLICIES)}")
        result = await gw.handle(
            tenant,
            GatewayRequest(
                messages=tuple(Message(m.role, m.content) for m in body.messages),
                model=body.model,
                max_tokens=body.max_tokens,
                temperature=body.temperature,
                policy=body.gateway.policy,
                min_quality=body.gateway.min_quality,
                max_cost_usd=body.gateway.max_cost_usd,
                latency_budget_ms=body.gateway.latency_budget_ms,
                bypass_cache=body.gateway.bypass_cache,
            ),
        )
        headers = {
            "x-gateway-request-id": result.request_id,
            "x-gateway-provider": result.provider,
            "x-gateway-cache": "hit" if result.cached else "miss",
        }
        return JSONResponse(_render(result), headers=headers)

    @app.get("/healthz")
    async def healthz(request: Request) -> dict[str, Any]:
        providers = _gw(request).provider_status()
        usable = [p for p in providers if p["breaker"] != "open"]
        return {"status": "ok" if usable else "degraded", "providers": providers}

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics(request: Request) -> str:
        return _gw(request).metrics.render()

    @app.get("/v1/admin/stats")
    async def stats(request: Request, x_admin_key: str | None = Header(default=None)):
        _require_admin(request, x_admin_key)
        return _gw(request).stats()

    @app.post("/v1/admin/providers/{name}/fault")
    async def inject_fault(
        name: str,
        body: FaultRequest,
        request: Request,
        x_admin_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Fault injection for mock providers. Used by the load test to simulate outages."""
        _require_admin(request, x_admin_key)
        provider = _gw(request).providers.get(name)
        if not isinstance(provider, MockProvider):
            raise BadRequest(f"{name} is not a mock provider")
        provider.set_fault(failure_rate=body.failure_rate, extra_latency_ms=body.extra_latency_ms)
        return {"provider": name, "failure_rate": provider.failure_rate}

    @app.post("/v1/admin/cache/clear")
    async def clear_cache(request: Request, x_admin_key: str | None = Header(default=None)):
        _require_admin(request, x_admin_key)
        _gw(request).cache.clear()
        return {"cleared": True}

    return app
