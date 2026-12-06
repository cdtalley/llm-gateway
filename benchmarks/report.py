"""Render docs/loadtest_results.json as Markdown tables (the README quotes this output).

python benchmarks/report.py docs/loadtest_results.json > docs/loadtest_report.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def usd(x: float) -> str:
    return f"${x:.4f}"


def render(r: dict) -> str:
    s = r["steady_state"]
    lat, hit, miss = s["latency_ms_all"], s["latency_ms_cache_hit"], s["latency_ms_cache_miss"]
    cost, cache, sat = s["cost_usd"], s["cache"], r["saturation_single_worker"]
    w = s["workload"]
    out = [
        "## Steady state",
        "",
        f"{s['requests']:,} requests, {s['arrival']}, against a real `uvicorn` process "
        f"(one worker). Workload: {w['distinct_prompts']} distinct prompts expressing "
        f"{w['distinct_intents']} intents. All providers are mocks.",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Success rate | {pct(s['success_rate'])} |",
        "| Latency p50 / p95 / p99, all requests | "
        f"{lat['p50']} / {lat['p95']} / {lat['p99']} ms |",
        f"| Latency p50 / p95, cache hit | {hit['p50']} / {hit['p95']} ms |",
        "| Latency p50 / p95, cache miss (mock provider time included) | "
        f"{miss['p50']} / {miss['p95']} ms |",
        "| Gateway overhead on a miss, p50 / p95 (server time minus provider time) | "
        f"{s['gateway_overhead_ms_miss']['p50']} / {s['gateway_overhead_ms_miss']['p95']} ms |",
        f"| Cache hit rate | {pct(cache['hit_rate'])} "
        f"({cache['hits']:,} of {cache['requests']:,}) |",
        f"| Wrong answers served from cache | {cache['false_hits']} |",
        f"| Misses served by small / medium / large | "
        f"{s['misses_by_provider'].get('mock-small', 0)} / "
        f"{s['misses_by_provider'].get('mock-medium', 0)} / "
        f"{s['misses_by_provider'].get('mock-large', 0)} |",
        "",
        "### Cost (mock prices)",
        "",
        "| | USD |",
        "|---|---:|",
        f"| Actual spend | {usd(cost['actual_spend'])} |",
        f"| Avoided by the cache | {usd(cost['saved_by_cache'])} |",
        f"| Spend with routing but no cache | {usd(cost['spend_without_cache'])} |",
        f"| Spend if every request went to `mock-large`, no cache | "
        f"{usd(cost['spend_if_every_request_went_to_mock_large_uncached'])} |",
        "",
        f"The cache removed {cost['cache_saving_pct']}% of routed spend. Routing alone cut cost on "
        f"cache misses by {cost['routing_saving_pct_on_misses']}% against sending them all to "
        f"`mock-large` (same token counts). Together: {cost['total_saving_pct_vs_always_large']}% "
        "below the always-large baseline.",
        "",
        "### Saturation (one worker, closed loop)",
        "",
        f"{sat['requests']:,} requests with 32 concurrent clients: "
        f"**{sat['throughput_rps']} req/s**, p50 {sat['latency_ms']['p50']} ms, "
        f"p95 {sat['latency_ms']['p95']} ms (queueing included), "
        f"success {pct(sat['success_rate'])}.",
        "",
        "## Cache threshold sweep",
        "",
        "Same 2,400 prompts replayed in process with zero-latency providers. A hit is *wrong* when "
        "the answer it returned was produced for a different intent.",
        "",
        "| Similarity threshold | Number/negation guards | Hit rate | Exact hits | Semantic hits "
        "| Wrong hits | Wrong share of hits |",
        "|---|:-:|---:|---:|---:|---:|---:|",
    ]
    for row in r["threshold_sweep"]:
        out.append(
            f"| {row['threshold']} | {'on' if row['number_and_negation_guards'] else 'off'} "
            f"| {pct(row['hit_rate'])} | {row['exact_hits']:,} | {row['semantic_hits']:,} "
            f"| {row['false_hits']} | {pct(row['false_hit_rate_of_hits'])} |"
        )
    for key, title in (
        ("outage", "Provider outage (errors)"),
        ("hung_provider", "Provider hang (timeouts)"),
    ):
        block = r[key]
        rates = block.get("injected_failure_rates")
        what = (
            "mock-small always errors, mock-medium errors 30% of calls, mock-large 5%"
            if rates
            else block["injected"]
        )
        out += [
            "",
            f"## {title}",
            "",
            f"{what}. Cache bypassed so every request reaches a provider. "
            f"{block['fallback_and_breaker']['requests']} requests, 16 concurrent clients.",
            "",
            "| Gateway config | Success | Served after fallback | Provider calls / request "
            "| Failed provider calls | Latency p50 / p95 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for name, label in (
            ("no_fallback", "Single attempt, no breaker"),
            ("fallback_no_breaker", "Fallback, no breaker"),
            ("fallback_and_breaker", "Fallback + breaker"),
        ):
            row = block[name]
            out.append(
                f"| {label} | {pct(row['success_rate'])} | {row['served_after_fallback']} "
                f"| {row['provider_calls_per_request']} | {row['failed_provider_calls']} "
                f"| {row['latency_ms_p50']} / {row['latency_ms_p95']} ms |"
            )
    rec = r["recovery"]
    secs = rec["seconds_until_mock_small_served_again"]
    states = "`, `".join(sorted(set(rec["breaker_state_after"].values())))
    pii = r["pii"]
    out += [
        "",
        "## Recovery",
        "",
        "After the error outage the faults were cleared. With a "
        f"{rec['breaker_recovery_s_configured']} s recovery timer, `mock-small` was serving "
        f"traffic again {secs} s later and every breaker was `{states}`.",
        "",
        "## PII",
        "",
        f"{pii['prompts_with_pii']} of {r['steady_state']['requests']:,} prompts carried PII "
        f"({pii['distinct_pii_values_sent']} distinct emails, phone numbers and names). "
        f"The gateway redacted {pii['entities_redacted']} entities. Occurrences of those values "
        f"in the server's {pii['request_log_lines']:,} log lines: "
        f"**{pii['occurrences_found_in_server_logs']}**; in `/metrics`: "
        f"**{pii['occurrences_found_in_metrics']}**.",
        "",
    ]
    return "\n".join(out)


if __name__ == "__main__":
    print(render(json.loads(Path(sys.argv[1]).read_text())))
