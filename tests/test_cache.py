from __future__ import annotations

from llm_gateway.cache import CacheEntry, SemanticCache
from llm_gateway.embeddings import (
    HashingEmbedder,
    SentenceTransformerEmbedder,
    normalize_tokens,
)


def entry(text: str = "answer", created: float = 0.0, cost: float = 0.01) -> CacheEntry:
    return CacheEntry(text, "small", 10, 20, cost, created)


def make(threshold: float = 0.8, **kwargs) -> SemanticCache:
    kwargs.setdefault("clock", lambda: 0.0)  # entries are created at t=0 and never expire
    return SemanticCache(HashingEmbedder(), threshold=threshold, **kwargs)


def test_embedding_is_unit_length_and_deterministic() -> None:
    e = HashingEmbedder()
    a, b = e.embed("reset my password"), e.embed("reset my password")
    assert (a == b).all()
    assert abs(float(a @ a) - 1.0) < 1e-5


def test_normalize_tokens_drops_stopwords_and_suffixes() -> None:
    assert normalize_tokens("How do I reset my passwords?") == ["how", "reset", "password"]


def test_exact_hit_after_normalization() -> None:
    cache = make()
    cache.store("ns", "How do I reset my password?", entry())
    hit = cache.lookup("ns", "  how do i RESET my password?  ")
    assert hit is not None and hit.exact and hit.similarity == 1.0


def test_semantic_hit_for_close_paraphrase() -> None:
    cache = make(threshold=0.7)
    cache.store("ns", "How do I reset my password?", entry())
    hit = cache.lookup("ns", "How can I reset my password")
    assert hit is not None and hit.similarity >= 0.7


def test_unrelated_prompt_misses() -> None:
    cache = make()
    cache.store("ns", "How do I reset my password?", entry())
    assert cache.lookup("ns", "What is the refund window for annual plans?") is None


def test_number_guard_blocks_near_identical_prompts() -> None:
    cache = make(threshold=0.5)
    cache.store("ns", "What is the status of order 1234?", entry())
    assert cache.lookup("ns", "What is the status of order 1235?") is None
    assert cache.stats.guard_rejections == 1


def test_guards_can_be_disabled_to_measure_their_effect() -> None:
    cache = make(threshold=0.5, guards=False)
    cache.store("ns", "What is the status of order 1234?", entry())
    assert cache.lookup("ns", "What is the status of order 1235?") is not None  # the wrong answer


def test_negation_guard() -> None:
    cache = make(threshold=0.5)
    cache.store("ns", "Can I cancel my subscription today?", entry())
    assert cache.lookup("ns", "Can I not cancel my subscription today?") is None


def test_namespaces_are_isolated() -> None:
    cache = make()
    cache.store("tenant-a", "reset my password", entry())
    assert cache.lookup("tenant-b", "reset my password") is None


def test_ttl_expiry() -> None:
    now = [100.0]
    cache = make(ttl_s=60, clock=lambda: now[0])
    cache.store("ns", "reset my password", entry(created=now[0]))
    assert cache.lookup("ns", "reset my password") is not None
    now[0] += 61
    assert cache.lookup("ns", "reset my password") is None


def test_lru_eviction_keeps_recently_used() -> None:
    cache = make(max_entries_per_namespace=3)
    for word in ("alpha", "bravo", "charlie"):
        cache.store("ns", f"unique topic {word}", entry(word))
    assert cache.lookup("ns", "unique topic alpha") is not None  # touch alpha
    cache.store("ns", "unique topic delta", entry("delta"))  # evicts bravo
    assert len(cache) == 3
    assert cache.lookup("ns", "unique topic bravo") is None
    assert cache.lookup("ns", "unique topic alpha") is not None


def test_matrix_grows_past_initial_capacity() -> None:
    cache = make(max_entries_per_namespace=500)
    for i in range(150):
        cache.store("ns", f"distinct prompt number {i} about topic {i * 7}", entry(str(i)))
    assert len(cache) == 150
    hit = cache.lookup("ns", "distinct prompt number 149 about topic 1043")
    assert hit is not None and hit.entry.text == "149"


def test_stats_hit_rate() -> None:
    cache = make()
    cache.store("ns", "reset my password", entry())
    cache.lookup("ns", "reset my password")
    cache.lookup("ns", "something completely different here")
    assert cache.stats.lookups == 2 and cache.stats.hit_rate == 0.5


def test_sentence_transformer_adapter_with_injected_model() -> None:
    class Fake:
        def get_sentence_embedding_dimension(self) -> int:
            return 4

        def encode(self, text: str):
            return [3.0, 4.0, 0.0, 0.0]

    emb = SentenceTransformerEmbedder(model=Fake())
    vec = emb.embed("anything")
    assert emb.dim == 4 and abs(float(vec @ vec) - 1.0) < 1e-6
