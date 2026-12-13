"""Build the static demo page for llm-gateway into site/.

Reads the committed output of `python benchmarks/loadtest.py` and `benchmarks/pii_eval.py`
(docs/loadtest_results.json, docs/pii_eval.json), plus docs/request_traces.json.
Standard library only, so it runs in a plain Vercel build container with no install step.

The interactive console is client-side only (scripts/demo_app.js) over mock prices and
redaction regexes. Benchmark figures stay wired to the JSON files above.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from site_lib import (  # noqa: E402
    chart_card,
    code,
    flow,
    hbar,
    interactive_shell,
    make_og_png,
    page,
    proof_chips,
    section,
    stats,
    table,
    write_site,
)

ROOT = Path(__file__).resolve().parent.parent
R = json.loads((ROOT / "docs/loadtest_results.json").read_text())
P = json.loads((ROOT / "docs/pii_eval.json").read_text())
TRACES = json.loads((ROOT / "docs/request_traces.json").read_text())
SS = R["steady_state"]
SAT = R["saturation_single_worker"]
OUT = R["outage"]
HUNG = R["hung_provider"]
SW = R["threshold_sweep"]
PII = R["pii"]
C = SS["cost_usd"]
assert "Mock providers" in R["note"]
assert {s["id"] for s in TRACES["scenarios"]} == {"repeat", "new", "pii", "provider_down"}

# Keep social preview in sync with the live UI.
(ROOT / "docs/og.png").write_bytes(
    make_og_png(
        title_lines=["llm-gateway", "Watch routing, cache,", "PII redaction & failover"],
        metric=f'{C["total_saving_pct_vs_always_large"]:.1f}%',
        metric_label="lower spend vs always-large · synthetic",
    )
)

proof = proof_chips(
    [
        (
            f'{C["total_saving_pct_vs_always_large"]:.1f}%',
            "Cheaper than sending every request to the large model — routing + cache on a repetitive support workload.",
            "Synthetic · mock prices · 2,400 requests",
        ),
        (
            f'{SS["cache"]["hit_rate"]:.1%}',
            f'Repeated questions answered from cache instead of calling a provider ({SS["cache"]["false_hits"]} wrong hits).',
            "Synthetic · same workload",
        ),
        (
            f'{OUT["no_fallback"]["success_rate"]:.1%} → {OUT["fallback_and_breaker"]["success_rate"]:.1%}',
            "Requests that still got an answer during a provider outage: single attempt vs fallback + breaker.",
            "Synthetic · 600 outage requests",
        ),
    ]
)

hero = stats(
    [
        (
            f'{C["total_saving_pct_vs_always_large"]:.1f}%',
            "lower spend vs always-large",
            "Routing + cache on the synthetic support workload (mock prices).",
        ),
        (
            f'{SS["cache"]["hit_rate"]:.1%}',
            "cache hit rate",
            f'{SS["cache"]["false_hits"]} wrong answers served on this repetitive workload.',
        ),
        (
            f'{OUT["no_fallback"]["success_rate"]:.1%} → {OUT["fallback_and_breaker"]["success_rate"]:.1%}',
            "outage success",
            "Single attempt vs fallback + breaker when providers fail.",
        ),
        (
            f'{SS["gateway_overhead_ms_miss"]["p50"]:.2f} ms',
            "gateway overhead p50",
            "Extra time the gateway adds on a cache miss, before provider latency.",
        ),
    ]
)

arch = flow(
    nodes={
        "client": ("Client app", "one OpenAI-style endpoint", 0, 0),
        "rl": ("Rate limit", "token bucket per tenant", 1, 0),
        "pii": ("PII redactor", "regex + NER-lite", 2, 0),
        "cache": ("Semantic cache", "exact, then cosine + guards", 2, 1),
        "router": ("Router", "complexity to model tier", 1, 1),
        "budget": ("Budget", "reserve worst-case cost", 0, 1),
        "breaker": ("Circuit breaker + fallback", "per provider", 0, 2),
        "prov": ("Providers", "mock small, medium, large", 1, 2),
        "out": ("Settle + restore PII", "response with cost and attempts", 2, 2),
    },
    edges=[
        ("client", "rl", None),
        ("rl", "pii", None),
        ("pii", "cache", None),
        ("cache", "router", "miss"),
        ("router", "budget", None),
        ("budget", "breaker", None),
        ("breaker", "prov", None),
        ("prov", "out", None),
    ],
    mobile_order=["client", "rl", "pii", "cache", "router", "budget", "breaker", "prov", "out"],
)

cost_svg = hbar(
    [
        ("routing + cache (actual)", C["actual_spend"], "#6d9bff"),
        ("routing, no cache", C["spend_without_cache"], "#8fb3ff"),
        ("always large, no cache", C["spend_if_every_request_went_to_mock_large_uncached"], "#e0707a"),
    ],
    title="Spend for 2,400 requests, mock prices",
    fmt="${:.3f}",
    label_w=200,
)

fb = OUT["fallback_and_breaker"]
nf = OUT["no_fallback"]
fnb = OUT["fallback_no_breaker"]
outage_svg = hbar(
    [
        ("single attempt, no breaker", nf["success_rate"] * 100, "#e0707a"),
        ("fallback, no breaker", fnb["success_rate"] * 100, "#8fb3ff"),
        ("fallback + breaker", fb["success_rate"] * 100, "#6d9bff"),
    ],
    vmax=100,
    title="Request success rate during a provider outage",
    fmt="{:.1f}",
    unit="%",
)


def row(name, d):
    return [
        name,
        f'{d["success_rate"]:.1%}',
        d["served_after_fallback"],
        f'{d["provider_calls_per_request"]:.3f}',
        d["failed_provider_calls"],
        f'{d["latency_ms_p50"]:.0f} / {d["latency_ms_p95"]:.0f} ms',
    ]


hd = [
    "Gateway config",
    "Success",
    "Served after fallback",
    "Provider calls / request",
    "Failed provider calls",
    "Latency p50 / p95",
]
out_tbl = table(
    hd,
    [
        row("Single attempt, no breaker", nf),
        row("Fallback, no breaker", fnb),
        row("<strong>Fallback + breaker</strong>", fb),
    ],
    numeric=(1, 2, 3, 4),
)
hf = HUNG["fallback_and_breaker"]
hn = HUNG["no_fallback"]
hnb = HUNG["fallback_no_breaker"]
hung_tbl = table(
    hd,
    [
        row("Single attempt, no breaker", hn),
        row("Fallback, no breaker", hnb),
        row("<strong>Fallback + breaker</strong>", hf),
    ],
    numeric=(1, 2, 3, 4),
)

sweep_rows = [
    [
        (f'{s["threshold"]:g}' if isinstance(s["threshold"], (int, float)) else "exact only"),
        "on" if s["number_and_negation_guards"] else "<strong>off</strong>",
        f'{s["hit_rate"]:.1%}',
        f'{s["exact_hits"]:,}',
        f'{s["semantic_hits"]:,}',
        s["false_hits"],
        f'{s["false_hit_rate_of_hits"]:.1%}',
    ]
    for s in SW
]
sweep_tbl = table(
    [
        "Similarity threshold",
        "Number/negation guards",
        "Hit rate",
        "Exact hits",
        "Semantic hits",
        "Wrong hits",
        "Wrong share of hits",
    ],
    sweep_rows,
    numeric=(2, 3, 4, 5, 6),
)

ov, rg, nl = P["overall"], P["regex_types"], P["ner_lite_types"]
pii_tbl = table(
    ["Type group", "Precision", "Recall"],
    [
        [
            "Structured identifiers (email, phone, SSN, card, IP, key, password, DOB, address)",
            f'{rg["precision"]:.3f}',
            f'{rg["recall"]:.3f}',
        ],
        ["Names and organizations (NER-lite)", f'{nl["precision"]:.3f}', f'{nl["recall"]:.3f}'],
        ["<strong>All</strong>", f'<strong>{ov["precision"]:.3f}</strong>', f'<strong>{ov["recall"]:.3f}</strong>'],
    ],
    numeric=(1, 2),
)
misses = "".join(f"<li><code>{m}</code></li>" for m in P["misses"])

lat_tbl = table(
    ["Steady state, 2,400 requests, 40 req/s open loop", "p50", "p95"],
    [
        ["All requests", f'{SS["latency_ms_all"]["p50"]:.2f} ms', f'{SS["latency_ms_all"]["p95"]:.2f} ms'],
        ["Cache hit", f'{SS["latency_ms_cache_hit"]["p50"]:.2f} ms', f'{SS["latency_ms_cache_hit"]["p95"]:.2f} ms'],
        [
            "Cache miss (mock provider time included)",
            f'{SS["latency_ms_cache_miss"]["p50"]:.2f} ms',
            f'{SS["latency_ms_cache_miss"]["p95"]:.2f} ms',
        ],
        [
            "Gateway overhead on a miss",
            f'{SS["gateway_overhead_ms_miss"]["p50"]:.2f} ms',
            f'{SS["gateway_overhead_ms_miss"]["p95"]:.2f} ms',
        ],
    ],
    numeric=(1, 2),
)

demo_data = {
    "results": R,
    "pii_eval": P,
    "traces": TRACES,
}
_demo_json = json.dumps(demo_data, separators=(",", ":")).replace("</", "<\\/")
extra_body = f"""
<script>window.__GATEWAY_DEMO__={_demo_json};</script>
<script src="/demo_app.js" defer></script>
"""

body = ""
body += section(
    "plain",
    "In plain language",
    "<p>Companies that add AI features pay for every request, depend on outside AI providers that sometimes fail, "
    "and risk pasting customer data into prompts. This project sits in front of the providers: it sends easy questions "
    "to cheaper models, reuses answers to repeated questions, removes personal data before it leaves, and switches "
    "providers when one fails. On simulated providers with made-up prices, spend was 99.0% lower than sending everything "
    "to the large model, and requests succeeded 98.7% of the time during an outage instead of 8.2%. The savings come from "
    "a deliberately repetitive workload, so a real workload would save less.</p>",
)
body += section(
    "arch",
    "Architecture",
    arch,
    "Each request passes the same gates in the same order; the cache sits after redaction so nothing sensitive is stored or shared between tenants.",
)
body += section(
    "results",
    "Results",
    hero
    + "<p>All providers are deterministic mocks with configured latency, prices and failure rates, and the workload is "
    "synthetic: 2,400 support-style prompts from 172 intents, "
    f"of which only {SS['workload']['distinct_prompts']} are distinct. It is repetitive by construction, so the cache "
    "savings are what a repetitive support workload earns; a workload with few repeats earns far less. Mock prices keep "
    "realistic tier ratios but are not any vendor's price list.</p>"
    + chart_card(
        "Spend for the 2,400-request workload (mock prices)",
        cost_svg,
        f'Meaning: actual spend after routing + cache. The cache removed {C["cache_saving_pct"]}% of routed spend; '
        f'routing alone cut miss cost by {C["routing_saving_pct_on_misses"]}% vs always-large.',
    )
    + lat_tbl
    + f'<p>Saturation, one worker with 32 concurrent clients: {SAT["throughput_rps"]} req/s '
    f'(meaning: how many requests one process handled), p50 {SAT["latency_ms"]["p50"]:.0f} ms, p95 '
    f'{SAT["latency_ms"]["p95"]:.0f} ms, {SAT["success_rate"]:.0%} success.</p>'
    + "<h3>Provider outage</h3>"
    + "<p>mock-small always errors, mock-medium errors 30% of calls, mock-large 5%. The cache is bypassed so every "
    "request reaches a provider. 600 requests.</p>"
    + chart_card(
        "Request success rate during the outage",
        outage_svg,
        "Meaning: share of requests that still received an answer while providers were failing.",
    )
    + out_tbl
    + "<h3>Provider hang</h3>"
    + f'<p>{HUNG["injected"]}. 300 requests. Meaning: without a breaker every request waits out the timeout '
    f'(p50 {hnb["latency_ms_p50"]:.0f} ms); with it p50 is {hf["latency_ms_p50"]:.0f} ms.</p>'
    + hung_tbl
    + f'<p>Recovery: with a {R["recovery"]["breaker_recovery_s_configured"]} s timer, mock-small was serving traffic '
    f'again {R["recovery"]["seconds_until_mock_small_served_again"]} s after the faults cleared.</p>'
    + "<h3>Cache threshold sweep</h3>"
    + "<p>The same 2,400 prompts replayed in process. A hit is wrong when the answer it returned was produced for a "
    "different intent.</p>"
    + sweep_tbl
    + "<p>With the number and negation guards on, no wrong answer was served at any threshold. With them off at 0.88, "
    "6.4% of hits answered a different question; at 0.7 it was 19.4%.</p>"
    + "<h3>PII</h3>"
    + f'<p>{PII["prompts_with_pii"]} of 2,400 prompts carried PII ({PII["distinct_pii_values_sent"]} distinct emails, '
    f'phone numbers and names). The gateway redacted {PII["entities_redacted"]} entities. '
    f'Meaning: those raw values appeared <strong>{PII["occurrences_found_in_server_logs"]}</strong> times in server '
    f'logs ({PII["request_log_lines"]:,} lines) and <strong>{PII["occurrences_found_in_metrics"]}</strong> times in '
    "/metrics.</p>"
    + pii_tbl
    + f'<p>Scored on {P["sentences"]} hand-labeled sentences ({P["gold_entities"]} entities). The set was written by '
    "the author of the rules, so recall is optimistic. The misses are listed rather than hidden:</p>"
    + f'<ul class="tight">{misses}</ul>'
    + "<p>For free-text names in high-stakes data, a trained NER model belongs behind the same interface; NER-lite is "
    "not a safety guarantee.</p>",
    "Everything here comes from the repo's own benchmark scripts, run on one shared 8-core machine, so absolute "
    "latencies are noisy. The numbers describe the gateway, not any vendor.",
    synthetic=True,
)
body += section(
    "run",
    "Run the code",
    code(
        "git clone https://github.com/cdtalley/llm-gateway.git\n"
        "cd llm-gateway\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "python benchmarks/loadtest.py   # writes docs/loadtest_results.json\n"
        "python benchmarks/pii_eval.py   # scores the PII redactor"
    )
    + "<p>State lives in process memory (cache, budgets, rate limits, breaker), so replicas would need a shared store; "
    "streaming is not supported. Both limits are listed in the README.</p>",
)
body += section(
    "build",
    "What I'd build for your team",
    '<div class="build-for">'
    "<article><h3>One control plane for model spend</h3><p>Put internal apps behind a single OpenAI-style endpoint. "
    "Route easy traffic to cheaper tiers, cache repeats, and enforce a hard per-team spend cap so one job cannot drain "
    "another team's budget. The committed synthetic run cut spend 99.0% vs always-large on a repetitive support workload "
    "(mock prices).</p></article>"
    "<article><h3>PII stopped before the provider</h3><p>Redact emails, phones, cards and keys in process before the "
    "cache or any third party sees the prompt; restore values only for the caller. On the synthetic loadtest, "
    f'{PII["entities_redacted"]} entities were redacted and those values appeared '
    f'{PII["occurrences_found_in_server_logs"]} times in server logs and {PII["occurrences_found_in_metrics"]} times in '
    "/metrics.</p></article>"
    "<article><h3>Failover you can measure</h3><p>Per-provider breakers and ordered fallbacks keep answering when a "
    f'vendor returns 5xx or hangs. In the synthetic outage, success moved from {nf["success_rate"]:.1%} with a single '
    f'attempt to {fb["success_rate"]:.1%} with fallback + breaker; a hung provider\'s p50 fell from '
    f'{hnb["latency_ms_p50"]:.0f} ms without a breaker to {hf["latency_ms_p50"]:.0f} ms with one.</p></article>'
    "</div>"
    "<p>Drake Talley built RAG document search for Morgan Stanley and shipped PII redaction in a higher-education churn "
    "pipeline. This gateway is the open-source pattern around those same production constraints: cost, data leaving the "
    "network, and provider failure. No client data is in this repository.</p>"
    '<p class="btns" style="margin-top:16px">'
    '<a class="btn p" href="https://github.com/cdtalley/llm-gateway">View source on GitHub</a>'
    '<a class="btn" href="https://www.draketalley.ai">More work: draketalley.ai</a>'
    '<a class="btn ghost" href="#demo">Run the demo again</a></p>',
)

html_text = page(
    repo="llm-gateway",
    title="llm-gateway: cut LLM spend, redact PII, survive outages",
    tagline="One endpoint that cuts spend, strips PII, and survives outages",
    problem="AI features get expensive, leak customer data into prompts, and go down when a vendor fails.",
    lede="This gateway sits in front of your model providers: cheap models for easy asks, cache for repeats, redaction "
    "before anything leaves your network, and failover when a provider errors. Press Run the demo — under 20 seconds, "
    "no API key. Numbers below are from mock providers on synthetic load.",
    proof_html=proof,
    demo_html=interactive_shell(),
    sections=body,
    desc="Interactive LLM gateway demo by Drake Talley: cost routing, semantic cache, PII redaction and failover. "
    "Guided browser simulation plus committed synthetic benchmarks.",
    kicker="llm-gateway · by Drake Talley",
    extra_body=extra_body,
)
write_site(ROOT / "site", html_text, assets=[ROOT / "scripts" / "demo_app.js"])
print("wrote site/index.html", len(html_text), "bytes")
