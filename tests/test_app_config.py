from __future__ import annotations

import pytest
from conftest import make_config, make_providers
from fastapi.testclient import TestClient

from llm_gateway import Gateway
from llm_gateway.app import create_app
from llm_gateway.config import default_config, from_dict, load_config

AUTH = {"Authorization": "Bearer k-acme"}


@pytest.fixture
def client():
    config = make_config(admin_key="admin-secret")
    gateway = Gateway(config, providers=make_providers(config))
    with TestClient(create_app(config, gateway)) as test_client:
        yield test_client


def chat(client, text="What are your opening hours?", headers=AUTH, **extra):
    body = {"messages": [{"role": "user", "content": text}], **extra}
    return client.post("/v1/chat/completions", json=body, headers=headers)


def test_chat_completion_shape_and_headers(client) -> None:
    response = chat(client)
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["usage"]["total_tokens"] == (
        body["usage"]["prompt_tokens"] + body["usage"]["completion_tokens"]
    )
    assert body["gateway"]["cached"] is False
    assert response.headers["x-gateway-cache"] == "miss"
    assert chat(client).headers["x-gateway-cache"] == "hit"


def test_auth_required(client) -> None:
    assert chat(client, headers={}).status_code == 401
    assert chat(client, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_validation_errors(client) -> None:
    assert (
        client.post("/v1/chat/completions", json={"messages": []}, headers=AUTH).status_code == 422
    )
    bad_policy = chat(client, gateway={"policy": "vibes"})
    assert bad_policy.status_code == 400
    assert bad_policy.json()["error"]["type"] == "bad_request"


def test_pii_block_maps_to_422() -> None:
    config = make_config(tenants=[{"name": "s", "api_key": "k", "pii_mode": "block"}])
    gateway = Gateway(config, providers=make_providers(config))
    with TestClient(create_app(config, gateway)) as c:
        response = chat(c, "ssn 123-45-6789", headers={"Authorization": "Bearer k"})
    assert response.status_code == 422 and response.json()["error"]["type"] == "pii_blocked"


def test_rate_limit_maps_to_429_with_retry_after() -> None:
    config = make_config(tenants=[{"name": "s", "api_key": "k", "rate_per_sec": 0.1, "burst": 1}])
    gateway = Gateway(config, providers=make_providers(config))
    with TestClient(create_app(config, gateway)) as c:
        headers = {"Authorization": "Bearer k"}
        assert chat(c, "one", headers=headers).status_code == 200
        limited = chat(c, "two", headers=headers)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1


def test_budget_maps_to_402() -> None:
    config = make_config(tenants=[{"name": "s", "api_key": "k", "budget_usd": 0.0}])
    gateway = Gateway(config, providers=make_providers(config))
    with TestClient(create_app(config, gateway)) as c:
        response = chat(c, "hello", headers={"Authorization": "Bearer k"})
    assert response.status_code == 402


def test_health_metrics_and_admin(client) -> None:
    chat(client)
    health = client.get("/healthz").json()
    assert health["status"] == "ok" and len(health["providers"]) == 3
    assert "llm_gateway_requests_total" in client.get("/metrics").text
    assert client.get("/v1/admin/stats").status_code == 401
    stats = client.get("/v1/admin/stats", headers={"x-admin-key": "admin-secret"}).json()
    assert stats["requests"] == 1


def test_admin_fault_injection_triggers_fallback(client) -> None:
    admin = {"x-admin-key": "admin-secret"}
    set_fault = client.post(
        "/v1/admin/providers/small/fault", json={"failure_rate": 1.0}, headers=admin
    )
    assert set_fault.status_code == 200
    body = chat(client, "a fresh question about shipping").json()
    assert body["gateway"]["provider"] == "medium" and body["gateway"]["fallbacks"] == 1
    assert client.post("/v1/admin/providers/nope/fault", json={}, headers=admin).status_code == 400
    assert client.post("/v1/admin/cache/clear", headers=admin).json() == {"cleared": True}


def test_admin_disabled_without_key() -> None:
    config = make_config()
    with TestClient(create_app(config, Gateway(config, providers=make_providers(config)))) as c:
        assert c.get("/v1/admin/stats", headers={"x-admin-key": "x"}).status_code == 401


def test_default_config_is_valid_and_has_three_tiers() -> None:
    config = default_config()
    assert [p.name for p in config.providers] == ["mock-small", "mock-medium", "mock-large"]
    assert config.tenants[0].api_key == "demo-key"


def test_toml_round_trip(tmp_path) -> None:
    path = tmp_path / "gw.toml"
    path.write_text(
        """
admin_key = "a"
[[providers]]
name = "p"
[[tenants]]
name = "t"
api_key = "k"
[cache]
threshold = 0.9
[resilience]
max_attempts = 2
[resilience.breaker]
recovery_s = 3.0
"""
    )
    config = load_config(path)
    assert config.cache.threshold == 0.9 and config.resilience.max_attempts == 2
    assert config.resilience.breaker.recovery_s == 3.0


@pytest.mark.parametrize(
    "bad",
    [
        {"providers": []},
        {"providers": [{"name": "a"}, {"name": "a"}]},
        {"providers": [{"name": "a"}], "tenants": [{"name": "t", "api_key": "k", "pii_mode": "x"}]},
        {"providers": [{"name": "a"}], "cache": {"threshold": 0}},
        {"providers": [{"name": "a", "bogus": 1}]},
    ],
)
def test_invalid_config_rejected(bad) -> None:
    with pytest.raises(ValueError):
        from_dict(bad)


def test_example_configs_load_and_build_gateways() -> None:
    from pathlib import Path

    examples = Path(__file__).resolve().parents[1] / "examples"
    config = load_config(examples / "gateway.toml")
    assert [p.name for p in config.providers] == ["mock-small", "mock-large"]
    assert {t.name: t.pii_mode for t in config.tenants} == {
        "support-bot": "redact",
        "finance-analytics": "block",
    }
    upstream = load_config(examples / "with_upstream.toml")
    gateway = Gateway(upstream)
    assert gateway.providers["upstream-chat"].spec.quality == 0.80
    assert upstream.providers[0].type == "openai_compatible"
