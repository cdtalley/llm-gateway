"""Semantic cache with exact-match fast path, similarity threshold and safety guards.

Lookup order inside a namespace (tenant + pinned model + conversation context):

1. exact match on the normalized final user message (a dict lookup),
2. nearest neighbour by cosine similarity, accepted only if it clears the threshold *and*
   passes two guards that embeddings are known to get wrong: the numbers in the two prompts
   must be identical, and so must the negation words ("order 1234" vs "order 1235",
   "can I cancel" vs "can I not cancel" are near-identical to an embedder and opposite in
   meaning).

Entries are evicted by TTL and, past the per-namespace cap, least recently used. Namespaces
never share entries, so one tenant can never be served another tenant's answer.
"""

from __future__ import annotations

import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from llm_gateway.embeddings import Embedder

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NEGATION = re.compile(r"\b(?:not|no|never|none|without|cannot|can't|don't|won't|isn't)\b", re.I)
_WS = re.compile(r"\s+")


def exact_key(text: str) -> str:
    return _WS.sub(" ", text.strip().lower())


def _signature(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    numbers = tuple(sorted(_NUMBER.findall(text)))
    negations = tuple(sorted(m.lower() for m in _NEGATION.findall(text)))
    return numbers, negations


@dataclass
class CacheEntry:
    text: str  # response text (redacted-tag form)
    provider: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float  # what the original call cost: the saving on every later hit
    created_at: float


@dataclass(frozen=True)
class CacheHit:
    entry: CacheEntry
    similarity: float
    exact: bool


@dataclass
class _Slot:
    entry: CacheEntry
    key: str
    signature: tuple[tuple[str, ...], tuple[str, ...]]
    row: int


class _Namespace:
    def __init__(self, dim: int, max_entries: int) -> None:
        self.max_entries = max_entries
        self.matrix = np.zeros((min(64, max_entries), dim), dtype=np.float32)
        self.slots: OrderedDict[str, _Slot] = OrderedDict()  # key -> slot, in LRU order
        self.row_to_key: dict[int, str] = {}
        self.free_rows: list[int] = list(range(self.matrix.shape[0] - 1, -1, -1))

    def _grow(self) -> None:
        old = self.matrix.shape[0]
        new = min(old * 2, self.max_entries)
        extra = np.zeros((new - old, self.matrix.shape[1]), dtype=np.float32)
        self.matrix = np.vstack([self.matrix, extra])
        self.free_rows.extend(range(new - 1, old - 1, -1))

    def remove(self, key: str) -> None:
        slot = self.slots.pop(key)
        self.matrix[slot.row] = 0.0
        del self.row_to_key[slot.row]
        self.free_rows.append(slot.row)

    def add(self, key: str, vector: np.ndarray, entry: CacheEntry, signature) -> None:
        if key in self.slots:
            self.remove(key)
        while len(self.slots) >= self.max_entries:
            oldest = next(iter(self.slots))
            self.remove(oldest)
        if not self.free_rows:
            self._grow()
        row = self.free_rows.pop()
        self.matrix[row] = vector
        self.slots[key] = _Slot(entry, key, signature, row)
        self.row_to_key[row] = key


@dataclass
class CacheStats:
    lookups: int = 0
    exact_hits: int = 0
    semantic_hits: int = 0
    guard_rejections: int = 0  # near neighbours rejected by the number / negation guards
    stores: int = 0

    @property
    def hit_rate(self) -> float:
        return (self.exact_hits + self.semantic_hits) / self.lookups if self.lookups else 0.0


class SemanticCache:
    def __init__(
        self,
        embedder: Embedder,
        *,
        threshold: float = 0.88,
        max_entries_per_namespace: int = 2000,
        ttl_s: float = 3600.0,
        guards: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.embedder = embedder
        self.threshold = threshold
        self.max_entries = max_entries_per_namespace
        self.ttl_s = ttl_s
        self.guards = guards  # number/negation guards; only turn off to measure their effect
        self._clock = clock
        self._spaces: dict[str, _Namespace] = {}
        self.stats = CacheStats()

    def __len__(self) -> int:
        return sum(len(space.slots) for space in self._spaces.values())

    def clear(self) -> None:
        self._spaces.clear()

    def lookup(self, namespace: str, text: str) -> CacheHit | None:
        self.stats.lookups += 1
        space = self._spaces.get(namespace)
        if space is None or not space.slots:
            return None
        key = exact_key(text)
        slot = space.slots.get(key)
        if slot is not None and not self._expired(slot):
            space.slots.move_to_end(key)
            self.stats.exact_hits += 1
            return CacheHit(slot.entry, 1.0, exact=True)

        vector = self.embedder.embed(text)
        scores = space.matrix @ vector
        signature = _signature(text)
        # Walk candidates best-first so a guard rejection falls through to the next one.
        for row in np.argsort(-scores)[:5]:
            score = float(scores[row])
            if score < self.threshold:
                break
            candidate = space.slots[space.row_to_key[int(row)]]
            if self._expired(candidate):
                continue
            if self.guards and candidate.signature != signature:
                self.stats.guard_rejections += 1
                continue
            space.slots.move_to_end(candidate.key)
            self.stats.semantic_hits += 1
            return CacheHit(candidate.entry, score, exact=False)
        return None

    def store(self, namespace: str, text: str, entry: CacheEntry) -> None:
        space = self._spaces.get(namespace)
        if space is None:
            space = self._spaces[namespace] = _Namespace(self.embedder.dim, self.max_entries)
        key = exact_key(text)
        space.add(key, self.embedder.embed(text), entry, _signature(text))
        self.stats.stores += 1

    def _expired(self, slot: _Slot) -> bool:
        return self._clock() - slot.entry.created_at > self.ttl_s
