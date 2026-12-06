## Steady state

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

### Cost (mock prices)

| | USD |
|---|---:|
| Actual spend | $0.0338 |
| Avoided by the cache | $0.3250 |
| Spend with routing but no cache | $0.3589 |
| Spend if every request went to `mock-large`, no cache | $3.5452 |

The cache removed 90.6% of routed spend. Routing alone cut cost on cache misses by 94.3% against sending them all to `mock-large` (same token counts). Together: 99.0% below the always-large baseline.

### Saturation (one worker, closed loop)

1,500 requests with 32 concurrent clients: **105.5 req/s**, p50 201.09 ms, p95 805.17 ms (queueing included), success 100.0%.

## Cache threshold sweep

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

## Provider outage (errors)

mock-small always errors, mock-medium errors 30% of calls, mock-large 5%. Cache bypassed so every request reaches a provider. 600 requests, 16 concurrent clients.

| Gateway config | Success | Served after fallback | Provider calls / request | Failed provider calls | Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Single attempt, no breaker | 8.2% | 0 | 0.082 | 0 | 316.09 / 733.73 ms |
| Fallback, no breaker | 98.2% | 544 | 2.137 | 693 | 329.44 / 873.19 ms |
| Fallback + breaker | 98.7% | 141 | 1.238 | 151 | 318.06 / 811.95 ms |

## Provider hang (timeouts)

mock-small adds 5000 ms latency; attempt timeout is 1500 ms. Cache bypassed so every request reaches a provider. 300 requests, 16 concurrent clients.

| Gateway config | Success | Served after fallback | Provider calls / request | Failed provider calls | Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Single attempt, no breaker | 14.3% | 0 | 0.143 | 0 | 305.0 / 720.05 ms |
| Fallback, no breaker | 100.0% | 257 | 1.857 | 257 | 1756.16 / 1819.16 ms |
| Fallback + breaker | 100.0% | 17 | 1.057 | 17 | 269.03 / 1749.39 ms |

## Recovery

After the error outage the faults were cleared. With a 5.0 s recovery timer, `mock-small` was serving traffic again 4.44 s later and every breaker was `closed`.

## PII

296 of 2,400 prompts carried PII (368 distinct emails, phone numbers and names). The gateway redacted 421 entities. Occurrences of those values in the server's 2,400 log lines: **0**; in `/metrics`: **0**.

