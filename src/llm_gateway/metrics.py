"""Tiny dependency-free metrics registry that renders the Prometheus text format."""

from __future__ import annotations

import threading
from collections import defaultdict

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _labels(names: tuple[str, ...], values: tuple[str, ...]) -> str:
    if not names:
        return ""
    pairs = ",".join(f'{n}="{v}"' for n, v in zip(names, values, strict=True))
    return "{" + pairs + "}"


class Counter:
    def __init__(self, name: str, help_text: str, labels: tuple[str, ...] = ()) -> None:
        self.name, self.help, self.label_names = name, help_text, labels
        self.values: dict[tuple[str, ...], float] = defaultdict(float)

    def inc(self, *label_values: str, amount: float = 1.0) -> None:
        self.values[label_values] += amount

    def total(self) -> float:
        return sum(self.values.values())

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        for values, number in sorted(self.values.items()):
            lines.append(f"{self.name}{_labels(self.label_names, values)} {number:g}")
        return lines


class Gauge(Counter):
    def set(self, *label_values: str, value: float) -> None:
        self.values[label_values] = value

    def render(self) -> list[str]:
        lines = super().render()
        lines[1] = f"# TYPE {self.name} gauge"
        return lines


class Histogram:
    def __init__(
        self,
        name: str,
        help_text: str,
        labels: tuple[str, ...] = (),
        buckets: tuple[float, ...] = LATENCY_BUCKETS,
    ) -> None:
        self.name, self.help, self.label_names, self.buckets = name, help_text, labels, buckets
        self._counts: dict[tuple[str, ...], list[int]] = {}
        self._sum: dict[tuple[str, ...], float] = defaultdict(float)

    def observe(self, value: float, *label_values: str) -> None:
        counts = self._counts.setdefault(label_values, [0] * (len(self.buckets) + 1))
        for index, bound in enumerate(self.buckets):
            if value <= bound:
                counts[index] += 1
        counts[-1] += 1
        self._sum[label_values] += value

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        for values, counts in sorted(self._counts.items()):
            for bound, count in zip(self.buckets, counts, strict=False):
                lab = _labels((*self.label_names, "le"), (*values, f"{bound:g}"))
                lines.append(f"{self.name}_bucket{lab} {count}")
            inf = _labels((*self.label_names, "le"), (*values, "+Inf"))
            lines.append(f"{self.name}_bucket{inf} {counts[-1]}")
            base = _labels(self.label_names, values)
            lines.append(f"{self.name}_sum{base} {self._sum[values]:g}")
            lines.append(f"{self.name}_count{base} {counts[-1]}")
        return lines


class Metrics:
    """All gateway metrics in one place."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests = Counter(
            "llm_gateway_requests_total", "Requests by outcome.", ("tenant", "status", "cached")
        )
        self.provider_calls = Counter(
            "llm_gateway_provider_calls_total", "Provider calls.", ("provider", "outcome")
        )
        self.fallbacks = Counter("llm_gateway_fallbacks_total", "Requests served after a fallback.")
        self.cost = Counter("llm_gateway_cost_usd_total", "Spend in USD.", ("tenant", "provider"))
        self.saved = Counter(
            "llm_gateway_saved_usd_total", "USD avoided by cache hits.", ("tenant",)
        )
        self.cache = Counter("llm_gateway_cache_lookups_total", "Cache lookups.", ("result",))
        self.pii = Counter("llm_gateway_pii_entities_total", "PII entities redacted.", ("type",))
        self.rejections = Counter("llm_gateway_rejections_total", "Rejected requests.", ("reason",))
        self.breaker_state = Gauge(
            "llm_gateway_breaker_open", "1 if a provider's breaker is open.", ("provider",)
        )
        self.latency = Histogram(
            "llm_gateway_request_seconds", "End-to-end request latency.", ("cached",)
        )
        self.provider_latency = Histogram(
            "llm_gateway_provider_seconds", "Provider call latency.", ("provider",)
        )

    def render(self) -> str:
        lines: list[str] = []
        for metric in (
            self.requests, self.provider_calls, self.fallbacks, self.cost, self.saved, self.cache,
            self.pii, self.rejections, self.breaker_state, self.latency, self.provider_latency,
        ):  # fmt: skip
            lines.extend(metric.render())
        return "\n".join(lines) + "\n"
