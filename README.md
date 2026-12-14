# llm-gateway

**[Live demo: https://llm-gateway-dusky.vercel.app](https://llm-gateway-dusky.vercel.app)** (results from this repo's committed synthetic-data run)

[![Live demo page: top of the page, desktop](docs/demo-screenshot.png)](https://llm-gateway-dusky.vercel.app)

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**A production-minded LLM gateway: model routing, a semantic cache, per-tenant budgets, PII redaction and circuit-breaker fallbacks behind one OpenAI-style endpoint.**

Put it between your applications and your model providers. Applications make one call to one URL. The gateway decides which model should answer, serves repeat questions from cache, strips personal data before anything leaves your network, enforces each team's spend and rate limits, and keeps answering when a provider falls over.

### Client story (illustrative scenario · not a named client)

1. **The situation:** A company with about ten product teams calling LLM APIs wants one shared OpenAI-compatible endpoint, so every app does not wire its own provider path.
2. **What breaks:** Spend climbs when every request goes to the largest model and the same FAQs are answered thousands of times; customer emails leave in provider prompts; one provider 5xx takes the feature down.
3. **What I built:** Drake Talley built an OpenAI-compatible LLM gateway with cost routing, a semantic cache, PII redaction, per-tenant budgets, and circuit-breaker failover.
4. **How you know it works:** On this repo's synthetic mock-provider run: spend Δ vs always-large 99.0%; cache hit rate 83.8% with 0 false hits; outage success rate 8.2% → 98.7% with fallback + breaker.

**Roles this maps to:** Forward Deployed Engineer, AI Engineer, ML Engineer, Platform Engineer, Data Scientist.

## In plain language

Companies that add AI features pay for every request, depend on outside AI providers that sometimes fail, and risk pasting customer data into prompts. This project sits in front of the providers: it sends easy questions to cheaper models, reuses answers to repeated questions, removes personal data before it leaves, and switches providers when one fails. On simulated providers with made-up prices, spend was 99.0% lower than sending everything to the large model, and requests succeeded 98.7% of the time during an outage instead of 8.2%. The savings come from a deliberately repetitive workload, so a real workload would save less.

## The problem

Teams that move LLM features from a demo to production hit three problems, usually in this order.

| Problem | What it looks like | What the gateway does |
|---|---|---|
| **The bill** | Every request goes to the biggest model, and the same ten questions are answered thousands of times. One runaway job or one leaked key spends a month of budget overnight. | Routes easy requests to cheap models, caches repeats, enforces a hard spend cap per tenant that degrades to the cheapest policy as the budget runs low. |
| **Outages** | A provider slows down or starts returning 5xx. Without a breaker every request waits out the timeout before failing; without fallbacks the feature is simply down. | Per-provider circuit breakers, ordered fallbacks, per-attempt timeouts, and a last-resort probe so a request is not failed while a healthy provider is still available. |
| **Data leaks** | Customer emails, phone numbers, card numbers and API keys are pasted into prompts and end up in a third party's logs, in your own logs, and in a shared cache. | Redacts PII before the cache and before any provider sees it, restores it only in the response to the caller who sent it, and never writes prompts or responses to logs. |

## Who it is for

- **Platform and ML engineering teams** that own the path from internal apps to model providers and need cost control, reliability and an audit trail in one place.
- **Product teams in regulated or data-sensitive settings** (support, finance, health, HR) that must keep identifiers out of third-party prompts.
- **Anyone running several LLM features with different budgets**, where one team's bad deploy must not drain another team's allowance.

## Production context

Drake Talley built RAG document search for Morgan Stanley (LangChain, GPT and BigQuery over millions of financial documents) and shipped PII redaction as part of a higher-education client's churn pipeline. This gateway is an open-source build around the same concerns: keeping personal data out of third-party prompts, controlling model cost, and surviving a provider outage.

No client code or data is in this repository. Everything in [Results](#results-synthetic-data) comes from mock providers and synthetic load.

## What is in the box

| Component | What it does | Code |
|---|---|---|
| FastAPI service | OpenAI-style `POST /v1/chat/completions`, plus `/healthz`, `/metrics` and an admin API. Fully typed. | `app.py` |
| Provider interface | One async method, `complete()`. Deterministic **mock providers** with configurable latency, jitter and failure rate; an optional **OpenAI-compatible adapter** (OpenAI, vLLM, Ollama, ...). | `providers/` |
| Router | Estimates request complexity, converts it to a minimum quality, then orders eligible providers by a `cost`, `quality` or `balanced` policy. Per-request cost and latency budgets. Pin a model with `"model": "mock-large"`. | `router.py` |
| Semantic cache | Exact-match fast path, then cosine similarity over embeddings with a threshold. Number and negation guards, TTL, LRU, per-tenant isolation. Hashing embedder with no model download; sentence-transformers adapter included. | `cache.py`, `embeddings.py` |
| Budgets and limits | Token-bucket rate limit and a windowed spend cap per tenant. Worst-case cost is reserved before a call and settled after, so concurrent requests cannot overshoot the cap. | `limits.py` |
| PII redaction | Regexes for emails, phones, SSNs, Luhn-checked card numbers, IPs, API keys, JWTs, passwords, dates of birth and street addresses, plus a rule-based NER-lite for people and organizations. `redact`, `block` or `off` per tenant. | `pii.py` |
| Circuit breaker | Closed, open and half-open states per provider; trips on consecutive failures or a rolling failure rate. | `breaker.py` |
| Observability | One structured JSON log line per request (ids, counts, costs and timings, never text) and Prometheus metrics. | `logging_setup.py`, `metrics.py` |

## Architecture

```mermaid
flowchart LR
    client["Client app<br/>Bearer API key"] --> api["FastAPI<br/>/v1/chat/completions"]
    api --> rl{"Rate limit<br/>token bucket"}
    rl -->|"429"| rej["Error response"]
    rl --> pii["PII redactor<br/>regex + NER-lite"]
    pii -->|"block mode and secret found: 422"| rej
    pii --> cache{"Semantic cache<br/>exact, then cosine<br/>number and negation guards"}
    cache -->|hit| restore
    cache -->|miss| router["Router<br/>complexity to min quality<br/>cost, quality or balanced"]
    router --> budget{"Budget<br/>reserve worst-case cost"}
    budget -->|"402"| rej
    budget --> breaker{"Circuit breaker<br/>per provider"}
    breaker --> small["mock-small"]
    breaker --> medium["mock-medium"]
    breaker --> large["mock-large"]
    breaker --> oai["OpenAI-compatible<br/>adapter"]
    small --> settle["Settle budget<br/>store redacted answer in cache"]
    medium --> settle
    large --> settle
    oai --> settle
    settle --> restore["Restore PII for<br/>this caller only"]
    restore --> out["Response<br/>cost, savings, attempts"]
    api -.-> obs[("JSON logs<br/>Prometheus metrics")]
```

A failed provider call releases its budget reservation and moves to the next candidate. Candidates are tried in router order, up to `max_attempts`; providers skipped because their breaker is open are queued again at the end as a last resort.

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: 5 consecutive failures or half of the last 20 calls failed
    Open --> HalfOpen: recovery timer elapsed
    HalfOpen --> Closed: probe succeeds
    HalfOpen --> Open: probe fails
```

### How the pieces interact

- **PII is redacted before the cache.** Cache keys and cached answers contain redaction tags such as `[EMAIL_1]`, never raw values. Two customers asking the same question with different email addresses share one cache entry, and each gets their own address back in the response.
- **The cache is namespaced** by tenant, pinned model, `max_tokens` and an exact hash of the conversation before the final user message. Similarity is only computed on the final user turn.
- **Two guards sit behind the similarity score.** Embeddings treat "order 1234" and "order 1235", or "can I cancel" and "can I not cancel", as near-identical. A semantic hit is rejected unless both prompts contain the same numbers and the same negation words. The results below measure what they prevent.
- **Budgets are reserved at worst case** (prompt plus `max_tokens` at the provider's price) and settled to the real cost after the call.
- **Sampled requests are not cached.** Requests with `temperature` above 0.3 (configurable) bypass the cache, as does `"gateway": {"bypass_cache": true}`.

## Results (synthetic data)

Everything below was produced by `python benchmarks/loadtest.py` on this repository's code. **All providers are deterministic mocks with configured latency, prices and failure rates, and the workload is synthetic.** The numbers describe how the gateway behaves. They say nothing about what a real vendor costs, how fast one answers, or how often one fails. Mock prices keep realistic ratios between tiers (small $0.15 / $0.60, medium $0.80 / $3.20, large $5 / $15 per million input / output tokens) but are not any vendor's price list.

Measured on Python 3.13 on a shared 8-core machine that was running other heavy jobs at the same time, so absolute latencies are noisy and a rerun will differ in the decimals. Raw data: [`docs/loadtest_results.json`](docs/loadtest_results.json). Tables: [`docs/loadtest_report.md`](docs/loadtest_report.md).

**How to read the workload.** It is 2,400 support-style prompts drawn from 172 intents with a Zipf popularity curve: 50% FAQ questions with four phrasings each, 12% long reasoning or coding tasks, 26% order-number lookups (different numbers are different intents), and 12% prompts carrying emails, phone numbers or names. Only 579 of the 2,400 prompts are distinct, so it is **repetitive by construction**, and the cache savings below are what a repetitive support workload earns. A workload with few repeats earns far less. The paraphrases were written by hand, not tuned against the cache.

### Steady state

2,400 requests, open loop, Poisson arrivals at 40 req/s, against a real `uvicorn` process (one worker). Workload: 579 distinct prompts expressing 172 intents. All providers are mocks.

| Metric | Value |
|---|---:|
| Success rate | 100.0% |
| Latency p50 / p95 / p99, all requests | 6.35 / 100.14 / 120.84 ms |
| Latency p50 / p95, cache hit | 5.29 / 16.59 ms |
| Latency p50 / p95, cache miss (mock provider time included) | 92.47 / 135.47 ms |
| Gateway overhead on a miss, p50 / p95 (server time minus provider time) | 0.42 / 0.66 ms |
| Cache hit rate | 83.8% (2,011 of 2,400) |
| Wrong answers served from cache | 0 |
| Misses served by small / medium / large | 371 / 14 / 4 |

#### Cost (mock prices)

| | USD |
|---|---:|
| Actual spend | $0.0338 |
| Avoided by the cache | $0.3250 |
| Spend with routing but no cache | $0.3589 |
| Spend if every request went to `mock-large`, no cache | $3.5452 |

The cache removed 90.6% of routed spend. Routing alone cut cost on cache misses by 94.3% against sending them all to `mock-large` (same token counts). Together: 99.0% below the always-large baseline.

#### Saturation (one worker, closed loop)

1,500 requests with 32 concurrent clients: **105.5 req/s**, p50 201.09 ms, p95 805.17 ms (queueing included), success 100.0%.

### Cache threshold sweep

Same 2,400 prompts replayed in process with zero-latency providers. A hit is *wrong* when the answer it returned was produced for a different intent.

| Similarity threshold | Number/negation guards | Hit rate | Exact hits | Semantic hits | Wrong hits | Wrong share of hits |
|---|:-:|---:|---:|---:|---:|---:|
| 0.7 | on | 86.0% | 1,602 | 463 | 0 | 0.0% |
| 0.8 | on | 85.4% | 1,803 | 247 | 0 | 0.0% |
| 0.88 | on | 83.8% | 1,917 | 95 | 0 | 0.0% |
| 0.95 | on | 83.5% | 1,973 | 31 | 0 | 0.0% |
| exact only | on | 83.4% | 2,001 | 0 | 0 | 0.0% |
| 0.7 | off | 93.2% | 1,342 | 894 | 433 | 19.4% |
| 0.88 | off | 86.2% | 1,840 | 228 | 133 | 6.4% |

### Provider outage (errors)

mock-small always errors, mock-medium errors 30% of calls, mock-large 5%. Cache bypassed so every request reaches a provider. 600 requests, 16 concurrent clients.

| Gateway config | Success | Served after fallback | Provider calls / request | Failed provider calls | Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Single attempt, no breaker | 8.2% | 0 | 0.082 | 0 | 316.09 / 733.73 ms |
| Fallback, no breaker | 98.2% | 544 | 2.137 | 693 | 329.44 / 873.19 ms |
| Fallback + breaker | 98.7% | 141 | 1.238 | 151 | 318.06 / 811.95 ms |

### Provider hang (timeouts)

mock-small adds 5000 ms latency; attempt timeout is 1500 ms. Cache bypassed so every request reaches a provider. 300 requests, 16 concurrent clients.

| Gateway config | Success | Served after fallback | Provider calls / request | Failed provider calls | Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Single attempt, no breaker | 14.3% | 0 | 0.143 | 0 | 305.0 / 720.05 ms |
| Fallback, no breaker | 100.0% | 257 | 1.857 | 257 | 1756.16 / 1819.16 ms |
| Fallback + breaker | 100.0% | 17 | 1.057 | 17 | 269.03 / 1749.39 ms |

### Recovery

After the error outage the faults were cleared. With a 5.0 s recovery timer, `mock-small` was serving traffic again 4.44 s later and every breaker was `closed`.

### PII

296 of 2,400 prompts carried PII (368 distinct emails, phone numbers and names). The gateway redacted 421 entities. Occurrences of those values in the server's 2,400 log lines: **0**; in `/metrics`: **0**.


## What the results say

- **The gateway itself is cheap.** On a cache miss it adds about 0.4 ms (p50) to the provider's own time. A cache hit answers in about 5 ms (p50) versus about 92 ms for a mock small-model miss.
- **Most of the saving here comes from exact repeats and routing, not from fuzzy matching.** Exact-match alone gives an 83.4% hit rate on this workload; semantic matching at the default 0.88 threshold adds 0.4 points, and 2.6 points at 0.7. The hashing embedder only sees word overlap, so it catches rephrasings that reuse the same content words, not true synonyms. Plug in sentence embeddings (see [Quickstart](#quickstart)) if your traffic paraphrases heavily.
- **The guards are what make a lower threshold safe.** With them on, the cache served no wrong answer at any threshold. With them off at 0.88, 6.4% of hits were answers to a different question, and at 0.7 it was 19.4%. The guards rejected 217 near-matches at 0.88, which is the price of that safety.
- **Fallback is the difference between degraded and down.** With three mock providers failing at 100%, 30% and 5%, a single-attempt gateway succeeded on 8.2% of requests. Fallback raised that to 98.2%, and 98.7% with the breaker. The remaining failures are requests where every tried provider failed.
- **The breaker's value shows up as fewer wasted calls and, for hung providers, latency.** In the error outage it cut failed provider calls from 693 to 151 at similar latency. When `mock-small` hung past the timeout, the no-breaker gateway made every request wait out the timeout (p50 1,756 ms); the breaker tripped after a handful of timeouts and p50 fell to 269 ms.
- **PII stayed out of the logs.** Across 296 prompts with PII, none of the 368 distinct values appeared in the server's logs or metrics.

### PII redactor accuracy

`python benchmarks/pii_eval.py` scores the redactor on 59 hand-labeled sentences (47 PII entities, 18 sentences with none). The set was written by the author of the rules, so **treat recall as optimistic**; it includes deliberately hard cases so the misses are visible.

| Type group | Precision | Recall |
|---|---:|---:|
| Structured identifiers (email, phone, SSN, card, IP, key, password, DOB, address) | 0.968 | 0.938 |
| Names and organizations (NER-lite) | 0.909 | 0.667 |
| All | 0.952 | 0.851 |

Known limits, all in the eval output: names with no cue word and uncommon first names are missed (`Please forward this to Rodrigo Alvarez`), a space-separated SSN is missed, non-US street formats are missed, and a dotted version string (`2.4.1.3`) is flagged as an IP address. For free-text names in high-stakes data, put a trained NER model behind the same interface. Unlike the regex layer, NER-lite is not a safety guarantee.

## Tradeoffs and limits

| Decision | Why | What it costs |
|---|---|---|
| **Hashing embedder by default** | No model download, no GPU, deterministic, microseconds per prompt. | Lexical only. A `SentenceTransformerEmbedder` adapter is included (`pip install ".[semantic]"`); its logic is tested with an injected model, but this repo's CI and the numbers above do not run a real sentence-transformers model. |
| **Number and negation guards** | Embeddings cannot tell "order 1234" from "order 1235". | Some true paraphrases are rejected (217 near-matches at 0.88 here). It is a heuristic: it does not understand other meaning-flipping edits. |
| **Redact before caching** | Nothing sensitive reaches a provider or sits in the cache, and different customers can share answers. | The model sees `[EMAIL_1]` instead of the address, which can hurt tasks that need the real value. Use `pii_mode = "off"` for those tenants, or `block` to refuse. |
| **Worst-case budget reservation** | Concurrent requests cannot jointly overshoot a cap. | A request can be refused while its real cost would have fit. Token counts are estimated at about four characters per token before the call; real cost uses the provider's reported usage. |
| **Complexity heuristic in the router** | Cheap, readable and easy to test. | It is a keyword and length score, not a classifier. Pass your own `complexity_fn` to `Router` to replace it. |
| **Breaker plus last-resort probe** | A tripped breaker should not fail a request while a recovering provider could still answer it. | Last-resort calls to an open provider can add latency during an incident. Set `last_resort = false` to fail fast instead. |
| **State lives in process memory** | Zero dependencies and no network hops on the hot path. | Cache, budgets, rate limits and breaker state reset on restart and are not shared between replicas. Running several replicas needs a shared store (for example Redis) behind `SemanticCache`, `SpendBudget` and `TokenBucket`; that is not built here. |
| **No streaming** | Streaming makes caching, redaction and fallback much harder to do correctly. | Responses return whole. |

## Quickstart

Python 3.11 or newer.

```bash
git clone https://github.com/cdtalley/llm-gateway.git
cd llm-gateway
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest                                   # 125 tests
ruff check . && ruff format --check .

llm-gateway serve --config examples/gateway.toml --port 8080
```

In another terminal:

```bash
KEY="Authorization: Bearer sk-support-demo"

# 1. A routed, billed call. The response carries cost, provider and attempts.
curl -s localhost:8080/v1/chat/completions -H "$KEY" -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"How do I reset my password?"}]}'

# 2. A rephrasing is served from the semantic cache (see the x-gateway-cache header).
curl -si localhost:8080/v1/chat/completions -H "$KEY" -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"How can I reset my password"}]}' | grep -i x-gateway

# 3. PII is redacted before the provider sees it; the response reports what was found.
curl -s localhost:8080/v1/chat/completions -H "$KEY" -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"Email the invoice to dana@acme.com"}]}' \
  | python -m json.tool | grep -A1 redactions

# 4. A tenant in block mode refuses requests that carry secrets or identifiers.
curl -s localhost:8080/v1/chat/completions -H 'Authorization: Bearer sk-finance-demo' \
  -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"my ssn is 123-45-6789"}]}'

# 5. Break a provider and watch fallback and the circuit breaker take over.
curl -s -X POST localhost:8080/v1/admin/providers/mock-small/fault \
  -H 'x-admin-key: change-me-admin' -H 'content-type: application/json' -d '{"failure_rate":1.0}'
curl -s localhost:8080/healthz
curl -s localhost:8080/metrics | grep llm_gateway_fallbacks
```

Run the load test and the redactor evaluation yourself:

```bash
python benchmarks/loadtest.py --out docs      # about 8 minutes, or: make loadtest
python benchmarks/report.py docs/loadtest_results.json > docs/loadtest_report.md
python benchmarks/pii_eval.py                 # or: make pii-eval
```

### Request options

```json
{
  "model": "auto",
  "messages": [{"role": "user", "content": "..."}],
  "max_tokens": 256,
  "temperature": 0.0,
  "gateway": {
    "policy": "cost",
    "min_quality": 0.7,
    "max_cost_usd": 0.01,
    "latency_budget_ms": 800,
    "bypass_cache": false
  }
}
```

`model` is `auto` (route) or a provider name (pin it first, with better providers as fallbacks). Errors use one shape, `{"error": {"message", "type"}}`: 401 bad key, 402 budget exhausted, 422 PII blocked, 429 rate limited (with `Retry-After`), 502 every provider failed, 503 none available.

### Use a real provider

Add an OpenAI-compatible endpoint (OpenAI, vLLM, Ollama, ...) next to or instead of the mocks. See [`examples/with_upstream.toml`](examples/with_upstream.toml):

```toml
[[providers]]
name = "upstream-chat"
type = "openai_compatible"
base_url = "http://localhost:11434/v1"
api_key_env = "UPSTREAM_API_KEY"   # name of the environment variable holding the key
model = "llama3.1"
quality = 0.80
input_per_mtok = 0.0
output_per_mtok = 0.0
latency_ms = 900
```

The adapter is tested against an in-process mock transport for success, 429 and 5xx (fall back), 4xx (do not fall back), timeouts and malformed bodies. It has not been run against a live vendor from this repository.

### Use sentence embeddings

```toml
[cache]
embedder = "sentence-transformers"   # after: pip install ".[semantic]"
threshold = 0.85
```

Or implement the two-line `Embedder` protocol (`dim` and `embed(text) -> np.ndarray`) and pass it to `SemanticCache`.

## Project structure

```
llm-gateway/
├── src/llm_gateway/
│   ├── app.py            # FastAPI routes, request/response models, error mapping
│   ├── gateway.py        # the request pipeline: limit, redact, cache, route, call, fall back
│   ├── router.py         # complexity estimate and cost / quality / balanced policies
│   ├── cache.py          # semantic cache with guards, TTL and LRU
│   ├── embeddings.py     # hashing embedder and sentence-transformers adapter
│   ├── pii.py            # regex detectors, NER-lite, redaction tags and restore
│   ├── breaker.py        # circuit breaker
│   ├── limits.py         # token bucket and spend budget
│   ├── metrics.py        # Prometheus-format metrics
│   ├── logging_setup.py  # structured JSON logs
│   ├── config.py         # dataclass config, TOML loading and validation
│   └── providers/        # base interface, mock provider, OpenAI-compatible adapter
├── tests/                # 125 tests: unit, pipeline, HTTP and config
├── benchmarks/           # load test, synthetic workload, PII evaluation, report renderer
├── examples/             # gateway.toml and with_upstream.toml
├── docs/                 # measured results (JSON and Markdown)
├── Makefile
└── pyproject.toml
```

## Development

```bash
make test      # pytest
make lint      # ruff check and ruff format --check
```

The tests cover each component in isolation (PII detectors and false positives, cache guards, TTL and LRU, router policies, breaker transitions, budget reservation, token bucket) and the full pipeline: PII never reaches a provider or the logs, cache hits are free and report their savings, fallback and breaker recovery, budget exhaustion, per-tenant isolation, and the HTTP error mapping.

## License

MIT. Built by [Drake Talley](https://github.com/cdtalley).
