"""Build the static demo page for llm-gateway into site/.

Reads the committed output of `python benchmarks/loadtest.py` and `benchmarks/pii_eval.py`
(docs/loadtest_results.json, docs/pii_eval.json), plus docs/request_traces.json for the
client-side request replay panel. Standard library only, so it runs in a plain Vercel
build container with no install step.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from site_lib import (chart_card, code, flow, hbar, page, section, stats, table, write_site)  # noqa: E402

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

hero = stats(
    [
        (f'{C["total_saving_pct_vs_always_large"]:.1f}%', "lower spend than sending every request to the large model, with routing and cache together (mock prices)"),
        (f'{SS["cache"]["hit_rate"]:.1%}', f'cache hit rate on a repetitive workload, with {SS["cache"]["false_hits"]} wrong answers served'),
        (f'{OUT["no_fallback"]["success_rate"]:.1%} to {OUT["fallback_and_breaker"]["success_rate"]:.1%}', "request success during a provider outage: single attempt vs fallback + breaker"),
        (f'{SS["gateway_overhead_ms_miss"]["p50"]:.2f} ms', "gateway overhead on a cache miss, p50"),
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

fb = OUT["fallback_and_breaker"]; nf = OUT["no_fallback"]; fnb = OUT["fallback_no_breaker"]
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
    return [name, f'{d["success_rate"]:.1%}', d["served_after_fallback"], f'{d["provider_calls_per_request"]:.3f}', d["failed_provider_calls"], f'{d["latency_ms_p50"]:.0f} / {d["latency_ms_p95"]:.0f} ms']


hd = ["Gateway config", "Success", "Served after fallback", "Provider calls / request", "Failed provider calls", "Latency p50 / p95"]
out_tbl = table(hd, [row("Single attempt, no breaker", nf), row("Fallback, no breaker", fnb), row("<strong>Fallback + breaker</strong>", fb)], numeric=(1, 2, 3, 4))
hf = HUNG["fallback_and_breaker"]; hn = HUNG["no_fallback"]; hnb = HUNG["fallback_no_breaker"]
hung_tbl = table(hd, [row("Single attempt, no breaker", hn), row("Fallback, no breaker", hnb), row("<strong>Fallback + breaker</strong>", hf)], numeric=(1, 2, 3, 4))

sweep_rows = [
    [(f'{s["threshold"]:g}' if isinstance(s["threshold"], (int, float)) else "exact only"), "on" if s["number_and_negation_guards"] else "<strong>off</strong>", f'{s["hit_rate"]:.1%}', f'{s["exact_hits"]:,}', f'{s["semantic_hits"]:,}', s["false_hits"], f'{s["false_hit_rate_of_hits"]:.1%}']
    for s in SW
]
sweep_tbl = table(["Similarity threshold", "Number/negation guards", "Hit rate", "Exact hits", "Semantic hits", "Wrong hits", "Wrong share of hits"], sweep_rows, numeric=(2, 3, 4, 5, 6))

ov, rg, nl = P["overall"], P["regex_types"], P["ner_lite_types"]
pii_tbl = table(
    ["Type group", "Precision", "Recall"],
    [
        ["Structured identifiers (email, phone, SSN, card, IP, key, password, DOB, address)", f'{rg["precision"]:.3f}', f'{rg["recall"]:.3f}'],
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
        ["Cache miss (mock provider time included)", f'{SS["latency_ms_cache_miss"]["p50"]:.2f} ms', f'{SS["latency_ms_cache_miss"]["p95"]:.2f} ms'],
        ["Gateway overhead on a miss", f'{SS["gateway_overhead_ms_miss"]["p50"]:.2f} ms', f'{SS["gateway_overhead_ms_miss"]["p95"]:.2f} ms'],
    ],
    numeric=(1, 2),
)

replay_buttons = "".join(
    f'<button type="button" data-id="{s["id"]}" aria-pressed="{"true" if i == 0 else "false"}">{s["label"]}</button>'
    for i, s in enumerate(TRACES["scenarios"])
)
replay_panel = (
    '<div class="replay" id="replay">'
    "<p>Pick a request type. The panel shows the route, cache result, redaction and cost from a committed gateway run against mock providers. No API key and no server call.</p>"
    f'<div class="opts" role="group" aria-label="Request type">{replay_buttons}</div>'
    '<p class="sub" id="replay-note" style="margin:0 0 10px"></p>'
    '<div class="prompt" id="replay-prompt"></div>'
    '<dl id="replay-fields"></dl>'
    "</div>"
)

_traces_json = json.dumps(TRACES, separators=(",", ":")).replace("</", "<\\/")
replay_js = f"""
<script type="application/json" id="replay-data">{_traces_json}</script>
<script>
(function () {{
  var data = JSON.parse(document.getElementById("replay-data").textContent);
  var byId = {{}};
  data.scenarios.forEach(function (s) {{ byId[s.id] = s; }});
  var note = document.getElementById("replay-note");
  var promptEl = document.getElementById("replay-prompt");
  var fields = document.getElementById("replay-fields");
  var buttons = Array.prototype.slice.call(document.querySelectorAll("#replay .opts button"));

  function money(v) {{
    if (v === 0) return "$0";
    var s = v.toFixed(8).replace(/0+$/, "").replace(/\\.$/, "");
    return "$" + s;
  }}
  function esc(s) {{
    return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  }}
  function show(id) {{
    var s = byId[id];
    if (!s) return;
    buttons.forEach(function (b) {{ b.setAttribute("aria-pressed", b.getAttribute("data-id") === id ? "true" : "false"); }});
    note.textContent = s.note;
    var promptText = s.prompt;
    if (s.primed_with) promptText = "Primed with: " + s.primed_with + "\\nThen asked: " + s.prompt;
    promptEl.textContent = promptText;
    var cacheLabel = s.cache_hit
      ? '<span class="ok">hit</span>' + (s.cache_similarity != null ? " (similarity " + s.cache_similarity + ")" : "")
      : '<span class="warn">miss</span>';
    var redaction = "none";
    var keys = Object.keys(s.redactions || {{}});
    if (keys.length) {{
      redaction = keys.map(function (k) {{ return k + " × " + s.redactions[k]; }}).join(", ");
      if (s.provider_saw) redaction += " — provider saw: " + s.provider_saw;
    }}
    var attempts = (s.attempts && s.attempts.length)
      ? s.attempts.map(function (a) {{
          var cls = a.outcome === "ok" ? "ok" : "bad";
          return a.provider + ' <span class="' + cls + '">' + a.outcome + (a.detail ? " (" + a.detail + ")" : "") + "</span>";
        }}).join(" → ")
      : (s.cache_hit ? "none (served from cache)" : "—");
    var cost = money(s.cost_usd);
    if (s.saved_usd) cost += " (saved " + money(s.saved_usd) + ")";
    fields.innerHTML =
      "<dt>Route</dt><dd>" + esc(s.route) + " — " + esc(s.route_reason) + "</dd>" +
      "<dt>Cache</dt><dd>" + cacheLabel + "</dd>" +
      "<dt>Redaction</dt><dd>" + esc(redaction) + "</dd>" +
      "<dt>Cost</dt><dd>" + esc(cost) + " · " + s.prompt_tokens + " prompt + " + s.completion_tokens + " completion tokens</dd>" +
      "<dt>Attempts</dt><dd>" + attempts + "</dd>";
  }}
  buttons.forEach(function (b) {{
    b.addEventListener("click", function () {{ show(b.getAttribute("data-id")); }});
  }});
  show(data.scenarios[0].id);
}})();
</script>
"""

body = ""
body += section("plain", "In plain language", "<p>Companies that add AI features pay for every request, depend on outside AI providers that sometimes fail, and risk pasting customer data into prompts. This project sits in front of the providers: it sends easy questions to cheaper models, reuses answers to repeated questions, removes personal data before it leaves, and switches providers when one fails. On simulated providers with made-up prices, spend was 99.0% lower than sending everything to the large model, and requests succeeded 98.7% of the time during an outage instead of 8.2%. The savings come from a deliberately repetitive workload, so a real workload would save less.</p>")
body += section(
    "what",
    "What it does",
    "<p>One OpenAI-style endpoint between applications and model providers. It routes easy requests to cheap models, serves repeat questions from a semantic cache, "
    "redacts personal data before anything leaves the network, enforces per-tenant spend and rate limits, and keeps answering when a provider fails.</p>"
    "<p>The problems it targets, in the order teams usually meet them: the bill (every request goes to the biggest model and the same questions are answered thousands of times), "
    "data leaving the network (prompts carry emails, phone numbers and names), and a single provider outage taking the feature down.</p>",
)
body += section("arch", "Architecture", arch, "Each request passes the same gates in the same order; the cache sits after redaction so nothing sensitive is stored or shared between tenants.")
body += section(
    "try",
    "Try a request",
    replay_panel,
    "Four scenarios recorded from the gateway with mock providers. Numbers are copied from docs/request_traces.json.",
)
body += section(
    "results",
    "Results",
    hero
    + "<p>All providers are deterministic mocks with configured latency, prices and failure rates, and the workload is synthetic: 2,400 support-style prompts from 172 intents, "
    f"of which only {SS['workload']['distinct_prompts']} are distinct. It is repetitive by construction, so the cache savings are what a repetitive support workload earns; "
    "a workload with few repeats earns far less. Mock prices keep realistic tier ratios but are not any vendor's price list.</p>"
    + chart_card("Spend for the 2,400-request workload (mock prices)", cost_svg, f'The cache removed {C["cache_saving_pct"]}% of routed spend. Routing alone cut cost on misses by {C["routing_saving_pct_on_misses"]}% against sending them all to the large model.')
    + lat_tbl
    + f'<p>Saturation, one worker with 32 concurrent clients: {SAT["throughput_rps"]} req/s, p50 {SAT["latency_ms"]["p50"]:.0f} ms, p95 {SAT["latency_ms"]["p95"]:.0f} ms, {SAT["success_rate"]:.0%} success.</p>'
    + "<h3>Provider outage</h3>"
    + "<p>mock-small always errors, mock-medium errors 30% of calls, mock-large 5%. The cache is bypassed so every request reaches a provider. 600 requests.</p>"
    + chart_card("Request success rate during the outage", outage_svg)
    + out_tbl
    + "<h3>Provider hang</h3>"
    + f'<p>{HUNG["injected"]}. 300 requests. The breaker matters most here: without it every request waits out the timeout (p50 {hnb["latency_ms_p50"]:.0f} ms); with it p50 is {hf["latency_ms_p50"]:.0f} ms.</p>'
    + hung_tbl
    + f'<p>Recovery: with a {R["recovery"]["breaker_recovery_s_configured"]} s timer, mock-small was serving traffic again {R["recovery"]["seconds_until_mock_small_served_again"]} s after the faults cleared.</p>'
    + "<h3>Cache threshold sweep</h3>"
    + "<p>The same 2,400 prompts replayed in process. A hit is wrong when the answer it returned was produced for a different intent.</p>"
    + sweep_tbl
    + "<p>With the number and negation guards on, no wrong answer was served at any threshold. With them off at 0.88, 6.4% of hits answered a different question; at 0.7 it was 19.4%.</p>"
    + "<h3>PII</h3>"
    + f'<p>{PII["prompts_with_pii"]} of 2,400 prompts carried PII ({PII["distinct_pii_values_sent"]} distinct emails, phone numbers and names). The gateway redacted {PII["entities_redacted"]} entities. '
    f'Occurrences of those values in the server logs ({PII["request_log_lines"]:,} lines): <strong>{PII["occurrences_found_in_server_logs"]}</strong>; in /metrics: <strong>{PII["occurrences_found_in_metrics"]}</strong>.</p>'
    + pii_tbl
    + f'<p>Scored on {P["sentences"]} hand-labeled sentences ({P["gold_entities"]} entities). The set was written by the author of the rules, so recall is optimistic. The misses are listed rather than hidden:</p>'
    + f'<ul class="tight">{misses}</ul>'
    + "<p>For free-text names in high-stakes data, a trained NER model belongs behind the same interface; NER-lite is not a safety guarantee.</p>",
    "Everything here comes from the repo's own benchmark scripts, run on one shared 8-core machine, so absolute latencies are noisy. The numbers describe the gateway, not any vendor.",
    synthetic=True,
)
body += section(
    "run",
    "Run it",
    code(
        "git clone https://github.com/cdtalley/llm-gateway.git\n"
        "cd llm-gateway\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "python benchmarks/loadtest.py   # writes docs/loadtest_results.json\n"
        "python benchmarks/pii_eval.py   # scores the PII redactor"
    )
    + "<p>State lives in process memory (cache, budgets, rate limits, breaker), so replicas would need a shared store; streaming is not supported. Both limits are listed in the README.</p>",
)

html_text = page(
    repo="llm-gateway",
    title="llm-gateway: routing, semantic cache, PII redaction and fallbacks",
    tagline="One OpenAI-style endpoint that routes, caches, redacts and fails over",
    lede="An LLM gateway that sends easy requests to cheaper models, answers repeats from a semantic cache, redacts PII before prompts leave the network, enforces per-tenant budgets and rate limits, and falls back when a provider errors. Numbers below come from mock providers on a synthetic workload.",
    sections=body,
    desc="LLM gateway with routing, semantic cache, PII redaction and circuit-breaker fallbacks. Benchmarks on mock providers and synthetic data. By Drake Talley.",
    kicker="llm-gateway / live demo",
    extra_body=replay_js,
)
write_site(ROOT / "site", html_text)
print("wrote site/index.html", len(html_text), "bytes")
