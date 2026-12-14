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
    client_story,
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
        title_lines=["OpenAI-compatible LLM gateway", "cost routing · semantic cache", "PII redaction · failover"],
        metric=f'{C["total_saving_pct_vs_always_large"]:.1f}%',
        metric_label="spend Δ vs always-large · synthetic",
    )
)

proof = proof_chips(
    [
        (
            "spend Δ vs always-large",
            f'{C["total_saving_pct_vs_always_large"]:.1f}%',
            "Routing + semantic cache vs sending every request to mock-large on a repetitive support workload (mock $/MTok).",
            "Synthetic · 2,400 requests",
        ),
        (
            "cache hit rate",
            f'{SS["cache"]["hit_rate"]:.1%}',
            f'Exact/semantic hits on the same workload; false hits (wrong intent served): {SS["cache"]["false_hits"]}.',
            "Synthetic · threshold 0.88 + guards",
        ),
        (
            "outage success rate",
            f'{OUT["no_fallback"]["success_rate"]:.1%} → {OUT["fallback_and_breaker"]["success_rate"]:.1%}',
            "Single-attempt vs ordered fallback + circuit breaker while mock providers inject failures.",
            "Synthetic · 600 requests",
        ),
    ]
)

hero = stats(
    [
        (
            f'{C["total_saving_pct_vs_always_large"]:.1f}%',
            "spend Δ vs always-large",
            "Routing + cache vs mock-large on the synthetic support workload (mock $/MTok).",
        ),
        (
            f'{SS["cache"]["hit_rate"]:.1%}',
            "cache hit rate",
            f'false hits (wrong intent): {SS["cache"]["false_hits"]}.',
        ),
        (
            f'{OUT["no_fallback"]["success_rate"]:.1%} → {OUT["fallback_and_breaker"]["success_rate"]:.1%}',
            "outage success rate",
            "Single attempt vs fallback + breaker under injected provider faults.",
        ),
        (
            f'{SS["gateway_overhead_ms_miss"]["p50"]:.2f} ms',
            "gateway overhead p50 (miss)",
            "Gateway time on a cache miss, excluding mock provider latency.",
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
    "Request path architecture",
    arch,
    "Every request hits the same ordered gates; the semantic cache sits after PII redaction so cache keys never hold raw identifiers.",
)
body += section(
    "results",
    "Benchmark results (synthetic)",
    hero
    + "<p>All providers are deterministic mocks with configured latency, prices and failure rates, and the workload is "
    "synthetic: 2,400 support-style prompts from 172 intents, "
    f"of which only {SS['workload']['distinct_prompts']} are distinct. It is repetitive by construction, so the cache "
    "savings are what a repetitive support workload earns; a workload with few repeats earns far less. Mock prices keep "
    "realistic tier ratios but are not any vendor's price list.</p>"
    + chart_card(
        "Spend ($) · 2,400-request workload · mock $/MTok",
        cost_svg,
        f'spend Δ: cache removed {C["cache_saving_pct"]}% of routed spend; routing alone cut miss cost by '
        f'{C["routing_saving_pct_on_misses"]}% vs always-large.',
    )
    + lat_tbl
    + f'<p>Saturation (1 worker, 32 concurrent clients): throughput {SAT["throughput_rps"]} req/s; '
    f'latency p50 {SAT["latency_ms"]["p50"]:.0f} ms / p95 {SAT["latency_ms"]["p95"]:.0f} ms; '
    f'success rate {SAT["success_rate"]:.0%}.</p>'
    + "<h3>Provider outage · success rate</h3>"
    + "<p>Injected failure rates: mock-small 1.0, mock-medium 0.3, mock-large 0.05. Cache bypassed. 600 requests.</p>"
    + chart_card(
        "Outage success rate by gateway config",
        outage_svg,
        "Fraction of requests that completed with a provider answer under injected faults.",
    )
    + out_tbl
    + "<h3>Provider hang · latency p50 / p95</h3>"
    + f'<p>{HUNG["injected"]}. 300 requests. Without a breaker, p50 waits out the timeout '
    f'({hnb["latency_ms_p50"]:.0f} ms); with breaker, p50 is {hf["latency_ms_p50"]:.0f} ms.</p>'
    + hung_tbl
    + f'<p>Breaker recovery: configured {R["recovery"]["breaker_recovery_s_configured"]} s; mock-small served again '
    f'{R["recovery"]["seconds_until_mock_small_served_again"]} s after faults cleared.</p>'
    + "<h3>Cache threshold sweep · hit rate / false-hit rate</h3>"
    + "<p>Same 2,400 prompts in-process. A false hit returns an answer produced for a different intent.</p>"
    + sweep_tbl
    + "<p>With number/negation guards on: false-hit rate 0% at every threshold. Guards off at 0.88: 6.4% of hits wrong; "
    "at 0.7: 19.4%.</p>"
    + "<h3>PII redaction · precision / recall</h3>"
    + f'<p>{PII["prompts_with_pii"]} / 2,400 prompts carried PII ({PII["distinct_pii_values_sent"]} distinct values). '
    f'Entities redacted: {PII["entities_redacted"]}. Raw-value occurrences in server logs '
    f'({PII["request_log_lines"]:,} lines): <strong>{PII["occurrences_found_in_server_logs"]}</strong>; in /metrics: '
    f'<strong>{PII["occurrences_found_in_metrics"]}</strong>.</p>'
    + pii_tbl
    + f'<p>Scored on {P["sentences"]} hand-labeled sentences ({P["gold_entities"]} entities). Author-written set → '
    "optimistic recall. Misses listed:</p>"
    + f'<ul class="tight">{misses}</ul>'
    + "<p>For free-text names in high-stakes data, put a trained NER behind the same interface; NER-lite is not a "
    "safety guarantee.</p>",
    "From the repo's benchmark scripts on one shared 8-core machine; absolute latencies are noisy. Numbers describe "
    "the gateway, not a vendor.",
    synthetic=True,
)
body += section(
    "run",
    "Reproduce locally",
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
    "<article><h3>Tenant-scoped cost routing + spend caps</h3><p>One OpenAI-compatible endpoint in front of internal "
    "apps. Cost/quality/balanced routing, semantic cache, and a hard per-tenant budget with worst-case reservation. "
    "Committed synthetic run: 99.0% spend Δ vs always-large on a repetitive support workload (mock $/MTok).</p></article>"
    "<article><h3>Pre-provider PII redaction + response restore</h3><p>Regex + NER-lite redaction before cache and "
    "providers; restore only for the caller. Synthetic loadtest: "
    f'{PII["entities_redacted"]} entities redacted; raw values in server logs '
    f'{PII["occurrences_found_in_server_logs"]}, in /metrics {PII["occurrences_found_in_metrics"]}.</p></article>'
    "<article><h3>Circuit-breaker failover across providers</h3><p>Per-provider breakers, ordered fallbacks, "
    f'per-attempt timeouts. Synthetic outage: success rate {nf["success_rate"]:.1%} → {fb["success_rate"]:.1%} with '
    f'fallback + breaker; hung-provider latency p50 {hnb["latency_ms_p50"]:.0f} ms → {hf["latency_ms_p50"]:.0f} ms.</p>'
    "</article>"
    "</div>"
    "<p>Drake Talley built RAG document search for Morgan Stanley and shipped PII redaction in a higher-education churn "
    "pipeline. This gateway is the open-source pattern around those same production constraints: cost, data leaving the "
    "network, and provider failure. No client data is in this repository.</p>"
    '<p class="btns" style="margin-top:16px">'
    '<a class="btn p" href="https://github.com/cdtalley/llm-gateway">View source on GitHub</a>'
    '<a class="btn" href="https://www.draketalley.ai">More work: draketalley.ai</a>'
    '<a class="btn ghost" href="#demo">Run the demo again</a></p>',
)

story = client_story(
    situation=(
        "A company with about ten product teams calling LLM APIs wants one shared OpenAI-compatible endpoint, "
        "so every app does not wire its own provider path."
    ),
    breaks=(
        "Spend climbs when every request goes to the largest model and the same FAQs are answered thousands of times; "
        "customer emails leave in provider prompts; one provider 5xx takes the feature down."
    ),
    built=(
        "Drake Talley built an OpenAI-compatible LLM gateway with cost routing, a semantic cache, PII redaction, "
        "per-tenant budgets, and circuit-breaker failover."
    ),
    proof=(
        f"On this repo's synthetic mock-provider run: spend Δ vs always-large {C['total_saving_pct_vs_always_large']:.1f}%; "
        f"cache hit rate {SS['cache']['hit_rate']:.1%} with {SS['cache']['false_hits']} false hits; "
        f"outage success rate {OUT['no_fallback']['success_rate']:.1%} → "
        f"{OUT['fallback_and_breaker']['success_rate']:.1%} with fallback + breaker."
    ),
    roles="Forward Deployed Engineer, AI Engineer, ML Engineer, Platform Engineer, Data Scientist",
)

html_text = page(
    repo="llm-gateway",
    title="OpenAI-compatible LLM gateway: cost routing, semantic cache, PII redaction, provider failover",
    tagline="OpenAI-compatible LLM gateway: cost routing, semantic cache, PII redaction, provider failover",
    lede="Sits in front of model providers: routes by cost/quality, serves repeats from a semantic cache, redacts PII "
    "before anything leaves the network, and fails over when a provider errors. Numbers below are from mock providers "
    "on synthetic load.",
    client_story_html=story,
    proof_html=proof,
    demo_html=interactive_shell(),
    sections=body,
    desc="OpenAI-compatible LLM gateway by Drake Talley: cost routing, semantic cache, PII redaction, circuit-breaker "
    "failover. Interactive browser simulation plus committed synthetic benchmarks.",
    kicker="llm-gateway · Drake Talley",
    extra_body=extra_body,
)
write_site(ROOT / "site", html_text, assets=[ROOT / "scripts" / "demo_app.js"])
print("wrote site/index.html", len(html_text), "bytes")
