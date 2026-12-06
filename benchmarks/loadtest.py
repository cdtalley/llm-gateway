"""Load test for llm-gateway against its mock providers.

Everything here runs against deterministic *mock* providers with configured latency, prices
and failure rates, on a synthetic workload. Results show how the gateway behaves, not what any
real vendor costs or how fast one answers. Run it with ``make loadtest``.

Experiments
  1. steady state    real uvicorn server, paced open-loop arrivals: latency, cache, cost
     (plus a closed-loop saturation run to find single-worker throughput)
  2. outage          the same injected failures against three gateway configurations
                     (fallback + breaker, single attempt, fallback without breaker), once with
                     a provider that errors and once with one that hangs
  3. recovery        clear the fault and watch the breaker close again
  4. threshold sweep in-process: cache hit rate vs false-hit rate at several thresholds
  5. PII             PII values sent through the server must not appear in its logs
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import workload

from llm_gateway import Gateway, GatewayRequest
from llm_gateway.config import from_dict
from llm_gateway.models import Message, ProviderSpec
from llm_gateway.providers.mock import MockProvider

KEY, ADMIN = "load-key", "load-admin"
PROVIDERS = [
    {"name": "mock-small", "quality": 0.55, "input_per_mtok": 0.15, "output_per_mtok": 0.60,
     "latency_ms": 80, "jitter_ms": 20, "seed": 1},
    {"name": "mock-medium", "quality": 0.75, "input_per_mtok": 0.80, "output_per_mtok": 3.20,
     "latency_ms": 250, "jitter_ms": 60, "seed": 2},
    {"name": "mock-large", "quality": 0.95, "input_per_mtok": 5.00, "output_per_mtok": 15.00,
     "latency_ms": 600, "jitter_ms": 150, "seed": 3},
]  # fmt: skip
RECOVERY_S = 5.0


def toml_for(max_attempts: int = 3, breaker_enabled: bool = True) -> str:
    lines = [f'admin_key = "{ADMIN}"', 'log_level = "INFO"', ""]
    for p in PROVIDERS:
        lines.append("[[providers]]")
        lines += [f"{k} = {json.dumps(v)}" for k, v in p.items()]
        lines.append("")
    lines += [
        "[[tenants]]", 'name = "loadtest"', f'api_key = "{KEY}"', "rate_per_sec = 100000.0",
        "burst = 100000.0", "budget_usd = 1000.0", 'default_policy = "cost"', "",
        "[cache]", "threshold = 0.88", "", "[resilience]", f"max_attempts = {max_attempts}",
        "attempt_timeout_s = 1.5", "", "[resilience.breaker]",
        f"enabled = {str(breaker_enabled).lower()}", "consecutive_failures = 5",
        f"recovery_s = {RECOVERY_S}",
    ]  # fmt: skip
    return "\n".join(lines) + "\n"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server:
    """A real uvicorn process serving the gateway, with stderr (the JSON logs) captured."""

    def __init__(self, config_toml: str, workdir: Path, name: str) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.log_path = workdir / f"{name}.log"
        config_path = workdir / f"{name}.toml"
        config_path.write_text(config_toml)
        env = {**os.environ, "LLM_GATEWAY_CONFIG": str(config_path)}
        self._log = open(self.log_path, "w")  # noqa: SIM115 - closed in stop()
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "llm_gateway.cli:build_app_from_env", "--factory",
             "--port", str(self.port), "--log-level", "warning"],
            env=env, stdout=self._log, stderr=self._log,
        )  # fmt: skip

    async def wait_ready(self) -> None:
        async with httpx.AsyncClient() as client:
            for _ in range(100):
                try:
                    if (await client.get(f"{self.url}/healthz")).status_code == 200:
                        return
                except httpx.HTTPError:
                    await asyncio.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self) -> str:
        self.proc.terminate()
        self.proc.wait(timeout=10)
        self._log.close()
        return self.log_path.read_text()


@dataclass
class Sample:
    prompt: workload.Prompt
    status: int
    latency_ms: float
    cached: bool = False
    provider: str = ""
    cost: float = 0.0
    saved: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 0  # provider calls actually made
    failed_calls: int = 0
    gateway_ms: float = 0.0
    provider_ms: float = 0.0
    digest: str = ""
    redactions: int = 0


async def send(
    client: httpx.AsyncClient, url: str, prompt: workload.Prompt, bypass: bool
) -> Sample:
    body = {"messages": [{"role": "user", "content": prompt.text}], "max_tokens": 200}
    if bypass:
        body["gateway"] = {"bypass_cache": True}
    started = time.perf_counter()
    try:
        response = await client.post(
            f"{url}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {KEY}"}
        )
    except httpx.HTTPError:
        return Sample(prompt, 0, (time.perf_counter() - started) * 1000)
    latency = (time.perf_counter() - started) * 1000
    if response.status_code != 200:
        return Sample(prompt, response.status_code, latency)
    data = response.json()
    gw = data["gateway"]
    called = [a for a in gw["attempts"] if not a["outcome"].startswith("skipped")]
    text = data["choices"][0]["message"]["content"]
    marker = text.split("answer:")[1].split()[0] if "answer:" in text else ""
    return Sample(
        prompt, 200, latency, gw["cached"], gw["provider"], gw["cost_usd"], gw["saved_usd"],
        data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"], len(called),
        sum(1 for a in called if a["outcome"] != "ok"), gw["latency_ms"], gw["provider_latency_ms"],
        marker, sum(gw["redactions"].values()),
    )  # fmt: skip


async def run_load(
    url: str,
    prompts: list[workload.Prompt],
    concurrency: int,
    bypass: bool = False,
    rate: float | None = None,
    seed: int = 0,
) -> tuple[list[Sample], float]:
    """Closed loop (``concurrency`` clients in flight) or, with ``rate``, open loop: requests
    arrive on a Poisson schedule at ``rate`` per second whether or not earlier ones finished,
    which keeps latency from being dominated by client-side queueing."""
    limits = httpx.Limits(max_connections=max(concurrency, 256) * 2)
    semaphore = asyncio.Semaphore(concurrency if rate is None else 10**6)
    rng = np.random.default_rng(seed)
    offsets = np.cumsum(rng.exponential(1.0 / rate, len(prompts))) if rate else None
    async with httpx.AsyncClient(limits=limits, timeout=30) as client:
        started = time.perf_counter()

        async def one(index: int, prompt: workload.Prompt) -> Sample:
            if offsets is not None:
                await asyncio.sleep(max(0.0, started + float(offsets[index]) - time.perf_counter()))
            async with semaphore:
                return await send(client, url, prompt, bypass)

        samples = await asyncio.gather(*(one(i, p) for i, p in enumerate(prompts)))
        return list(samples), time.perf_counter() - started


def pct(values: list[float], q: float) -> float:
    return round(float(np.percentile(values, q)), 2) if values else 0.0


def latency_summary(values: list[float], quantiles: tuple[int, ...]) -> dict[str, float]:
    return {f"p{q}": pct(values, q) for q in quantiles}


def saving_pct(saved: float, baseline: float) -> float:
    return round(100 * saved / baseline, 1) if baseline else 0.0


def large_cost(sample: Sample) -> float:
    spec = PROVIDERS[2]
    return (
        sample.prompt_tokens * spec["input_per_mtok"]
        + sample.completion_tokens * spec["output_per_mtok"]
    ) / 1e6


def cache_quality(samples: list[Sample]) -> dict:
    """Hit rate and false-hit rate. A hit is correct if the answer it returned was originally
    produced for a prompt with the same intent."""
    digest_intent = {s.digest: s.prompt.intent for s in samples if s.status == 200 and not s.cached}
    hits = [s for s in samples if s.status == 200 and s.cached]
    false_hits = [s for s in hits if digest_intent.get(s.digest) != s.prompt.intent]
    ok = [s for s in samples if s.status == 200]
    return {
        "requests": len(ok),
        "hits": len(hits),
        "hit_rate": round(len(hits) / len(ok), 4) if ok else 0.0,
        "false_hits": len(false_hits),
        "false_hit_rate_of_hits": round(len(false_hits) / len(hits), 4) if hits else 0.0,
    }


def summarize_steady(samples: list[Sample], seconds: float) -> dict:
    ok = [s for s in samples if s.status == 200]
    hits = [s for s in ok if s.cached]
    misses = [s for s in ok if not s.cached]
    actual = sum(s.cost for s in ok)
    saved = sum(s.saved for s in ok)
    always_large = sum(large_cost(s) for s in ok)
    miss_actual = sum(s.cost for s in misses)
    miss_if_large = sum(large_cost(s) for s in misses)
    by_provider = Counter(s.provider for s in misses)
    return {
        "requests": len(samples),
        "success_rate": round(len(ok) / len(samples), 4),
        "wall_seconds": round(seconds, 2),
        "throughput_rps": round(len(samples) / seconds, 1),
        "latency_ms_all": latency_summary([s.latency_ms for s in ok], (50, 95, 99)),
        "latency_ms_cache_hit": latency_summary([s.latency_ms for s in hits], (50, 95)),
        "latency_ms_cache_miss": latency_summary([s.latency_ms for s in misses], (50, 95)),
        # Server-side time minus the provider's own time, i.e. what the gateway adds.
        "gateway_overhead_ms_miss": latency_summary(
            [s.gateway_ms - s.provider_ms for s in misses], (50, 95)
        ),
        "cache": cache_quality(samples),
        "misses_by_provider": dict(by_provider),
        "cost_usd": {
            "actual_spend": round(actual, 6),
            "saved_by_cache": round(saved, 6),
            "spend_without_cache": round(actual + saved, 6),
            "spend_if_every_request_went_to_mock_large_uncached": round(always_large, 6),
            "cache_saving_pct": saving_pct(saved, actual + saved),
            "routing_saving_pct_on_misses": saving_pct(miss_if_large - miss_actual, miss_if_large),
            "total_saving_pct_vs_always_large": saving_pct(always_large - actual, always_large),
        },
    }


def summarize_outage(samples: list[Sample], seconds: float) -> dict:
    ok = [s for s in samples if s.status == 200]
    return {
        "requests": len(samples),
        "success_rate": round(len(ok) / len(samples), 4),
        "http_errors": dict(Counter(s.status for s in samples if s.status != 200)),
        "served_after_fallback": sum(1 for s in ok if s.failed_calls > 0),
        "provider_calls_per_request": round(sum(s.attempts for s in samples) / len(samples), 3),
        "failed_provider_calls": sum(s.failed_calls for s in samples),
        "latency_ms_p50": pct([s.latency_ms for s in ok], 50),
        "latency_ms_p95": pct([s.latency_ms for s in ok], 95),
        "served_by": dict(Counter(s.provider for s in ok)),
        "wall_seconds": round(seconds, 2),
    }


async def admin(url: str, path: str, body: dict | None = None) -> dict:
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{url}{path}", json=body or {}, headers={"x-admin-key": ADMIN}
        )
        response.raise_for_status()
        return response.json()


async def inject(url: str, small: float, medium: float, large: float) -> None:
    for name, rate in (("mock-small", small), ("mock-medium", medium), ("mock-large", large)):
        await admin(url, f"/v1/admin/providers/{name}/fault", {"failure_rate": rate})


async def replay(gateway: Gateway, tenant, prompts: list[workload.Prompt]) -> list[Sample]:
    out = []
    for prompt in prompts:
        request = GatewayRequest((Message("user", prompt.text),), max_tokens=200)
        result = await gateway.handle(tenant, request)
        marker = result.text.split("answer:")[1].split()[0]
        out.append(
            Sample(prompt, 200, 0.0, result.cached, result.provider, result.cost_usd,
                   result.saved_usd, digest=marker)
        )  # fmt: skip
    return out


async def threshold_sweep(prompts: list[workload.Prompt]) -> list[dict]:
    """In-process, zero-latency providers: same prompts, different similarity thresholds."""
    rows = []
    settings = [(0.70, True), (0.80, True), (0.88, True), (0.95, True), (1.01, True),
                (0.70, False), (0.88, False)]  # fmt: skip
    for threshold, guards in settings:  # 1.01 disables semantic matching
        config = from_dict(
            {
                "providers": PROVIDERS,
                "tenants": [
                    {
                        "name": "t",
                        "api_key": "k",
                        "budget_usd": 1000,
                        "rate_per_sec": 1e6,
                        "burst": 1e6,
                        "default_policy": "cost",
                    }
                ],
                "cache": {"threshold": min(threshold, 1.0)},
            }
        )  # fmt: skip

        async def no_sleep(_: float) -> None:
            return None

        providers = [
            MockProvider(
                ProviderSpec(p["name"], p["quality"], p["input_per_mtok"], p["output_per_mtok"], 1),
                seed=p["seed"],
                sleep=no_sleep,
            )
            for p in PROVIDERS
        ]
        gateway = Gateway(config, providers=providers)
        gateway.cache.guards = guards
        if threshold > 1.0:
            gateway.cache.threshold = 2.0  # exact-match only
        tenant = gateway.tenant_for_key("k")

        quality = cache_quality(await replay(gateway, tenant, prompts))
        stats = gateway.cache.stats
        rows.append(
            {
                "threshold": "exact only" if threshold > 1.0 else threshold,
                "number_and_negation_guards": guards,
                **quality,
                "exact_hits": stats.exact_hits,
                "semantic_hits": stats.semantic_hits,
                "guard_rejections": stats.guard_rejections,
            }
        )
    return rows


async def main_async(args: argparse.Namespace) -> dict:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="llm-gateway-load-"))
    results: dict = {
        "note": "Mock providers, synthetic workload. Numbers describe the gateway, not a vendor.",
        "python": sys.version.split()[0],
        "seed": args.seed,
    }

    # 1. steady state ---------------------------------------------------------------------
    steady_prompts = workload.generate(args.requests, args.seed)
    server = Server(toml_for(), work, "steady")
    await server.wait_ready()
    print(
        f"[1/5] steady state: {args.requests} requests at {args.rate:g}/s (open loop)", flush=True
    )
    samples, seconds = await run_load(
        server.url, steady_prompts, args.concurrency, rate=args.rate, seed=args.seed
    )
    results["steady_state"] = summarize_steady(samples, seconds)
    results["steady_state"]["arrival"] = f"open loop, Poisson arrivals at {args.rate:g} req/s"
    results["steady_state"]["workload"] = {
        "distinct_intents": len({p.intent for p in steady_prompts}),
        "distinct_prompts": len({p.text for p in steady_prompts}),
        "by_category": dict(Counter(p.category for p in steady_prompts)),
    }
    # Saturation: a fresh server, closed loop, to find where one worker tops out.
    sat_server = Server(toml_for(), work, "saturation")
    await sat_server.wait_ready()
    sat_prompts = workload.generate(args.saturation_requests, args.seed + 5)
    print(f"      saturation: {len(sat_prompts)} requests, {args.concurrency} clients", flush=True)
    sat_samples, sat_seconds = await run_load(sat_server.url, sat_prompts, args.concurrency)
    sat_ok = [s for s in sat_samples if s.status == 200]
    results["saturation_single_worker"] = {
        "arrival": f"closed loop, {args.concurrency} concurrent clients",
        "requests": len(sat_samples),
        "success_rate": round(len(sat_ok) / len(sat_samples), 4),
        "throughput_rps": round(len(sat_samples) / sat_seconds, 1),
        "latency_ms": latency_summary([s.latency_ms for s in sat_ok], (50, 95)),
        "cache_hit_rate": cache_quality(sat_samples)["hit_rate"],
    }
    sat_server.stop()
    pii_values = sorted({v for p in steady_prompts for v in p.pii_values})
    metrics_text = httpx.get(f"{server.url}/metrics").text

    # 3. recovery (reuses the outage server below) is run after the outage block ----------
    # 2. outage ---------------------------------------------------------------------------
    outage_prompts = workload.generate(args.outage_requests, args.seed + 1)
    # Failure plan: mock-small is fully down, mock-medium fails 30%, mock-large fails 5%.
    plan = (1.0, 0.3, 0.05)
    outage: dict = {
        "injected_failure_rates": dict(
            zip(["mock-small", "mock-medium", "mock-large"], plan, strict=True)
        )
    }
    server.stop()
    pii_log_hits = 0
    first_log = (work / "steady.log").read_text()
    pii_log_hits += sum(1 for v in pii_values if v in first_log)
    pii_metric_hits = sum(1 for v in pii_values if v in metrics_text)
    log_lines = [json.loads(line) for line in first_log.splitlines() if line.startswith("{")]
    results["pii"] = {
        "distinct_pii_values_sent": len(pii_values),
        "prompts_with_pii": sum(1 for p in steady_prompts if p.pii_values),
        "occurrences_found_in_server_logs": pii_log_hits,
        "occurrences_found_in_metrics": pii_metric_hits,
        "request_log_lines": len(log_lines),
        "entities_redacted": sum(sum(line.get("redactions", {}).values()) for line in log_lines),
    }

    configs = {
        "fallback_and_breaker": toml_for(3, True),
        "no_fallback": toml_for(1, False),
        "fallback_no_breaker": toml_for(3, False),
    }
    recovery: dict = {}
    print("[2/5] outage: same injected failures against three gateway configs", flush=True)
    for name, config_toml in configs.items():
        srv = Server(config_toml, work, f"outage-{name}")
        await srv.wait_ready()
        await inject(srv.url, *plan)
        samples, seconds = await run_load(
            srv.url, outage_prompts, args.outage_concurrency, bypass=True
        )
        outage[name] = summarize_outage(samples, seconds)
        if name == "fallback_and_breaker":
            health = httpx.get(f"{srv.url}/healthz").json()
            outage[name]["breaker_state_at_end"] = {
                p["name"]: p["breaker"] for p in health["providers"]
            }
            outage[name]["breaker_trips"] = {
                p["name"]: p["breaker_trips"] for p in health["providers"]
            }
            # 3. recovery: clear the fault, wait out the breaker, send traffic.
            print("[3/5] recovery", flush=True)
            await inject(srv.url, 0.0, 0.0, 0.0)
            cleared = time.perf_counter()
            probe_prompts = workload.generate(60, args.seed + 2)
            recovered_after = None
            served = Counter()
            for prompt in probe_prompts:
                async with httpx.AsyncClient(timeout=30) as client:
                    sample = await send(client, srv.url, prompt, True)
                served[sample.provider] += 1
                if recovered_after is None and sample.provider == "mock-small":
                    recovered_after = time.perf_counter() - cleared
                await asyncio.sleep(0.15)
            health = httpx.get(f"{srv.url}/healthz").json()
            recovery = {
                "breaker_recovery_s_configured": RECOVERY_S,
                "seconds_until_mock_small_served_again": round(recovered_after, 2)
                if recovered_after
                else None,
                "breaker_state_after": {p["name"]: p["breaker"] for p in health["providers"]},
                "served_by_during_recovery_probe": dict(served),
            }
        srv.stop()
    results["outage"] = outage

    # A hung provider: mock-small answers in about 5 s, longer than the 1.5 s attempt timeout.
    # This is where a breaker earns its keep: it stops every request paying the timeout.
    print("      hung provider: mock-small stalls past the attempt timeout", flush=True)
    hang_prompts = workload.generate(args.hang_requests, args.seed + 3)
    hang: dict = {"injected": "mock-small adds 5000 ms latency; attempt timeout is 1500 ms"}
    for name, config_toml in configs.items():
        srv = Server(config_toml, work, f"hang-{name}")
        await srv.wait_ready()
        await admin(srv.url, "/v1/admin/providers/mock-small/fault", {"extra_latency_ms": 5000})
        samples, seconds = await run_load(
            srv.url, hang_prompts, args.outage_concurrency, bypass=True
        )
        hang[name] = summarize_outage(samples, seconds)
        srv.stop()
    results["hung_provider"] = hang
    results["recovery"] = recovery

    print("[4/5] cache threshold sweep (in-process)", flush=True)
    results["threshold_sweep"] = await threshold_sweep(steady_prompts)
    print("[5/5] done", flush=True)
    (out_dir / "loadtest_results.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs")
    parser.add_argument("--requests", type=int, default=2400)
    parser.add_argument("--concurrency", type=int, default=32)
    parser.add_argument("--rate", type=float, default=40.0, help="steady-state arrivals per second")
    parser.add_argument("--saturation-requests", type=int, default=1500)
    parser.add_argument("--outage-requests", type=int, default=600)
    parser.add_argument("--hang-requests", type=int, default=300)
    parser.add_argument("--outage-concurrency", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    results = asyncio.run(main_async(args))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
