"""Text embedders for the semantic cache.

``HashingEmbedder`` needs no model download: it hashes word unigrams and bigrams into a fixed
dimension (signed feature hashing) and L2-normalizes. It captures *lexical* overlap, so it
catches rephrasings that reuse most of the same content words but not true synonyms. For
synonym-level matching plug in ``SentenceTransformerEmbedder`` (``pip install .[semantic]``)
or any object with the same ``embed`` method.
"""

from __future__ import annotations

import hashlib
import re
from itertools import pairwise
from typing import Protocol

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOPWORDS = frozenset(
    """
    a an the is are was were be been am do does did to of in on at for with and or my your
    our i you we it its this that these those can could would should will please me us
    """.split()  # noqa: SIM905
)


def normalize_tokens(text: str) -> list[str]:
    """Lowercase, split, drop stopwords and strip simple plural / -ing / -ed endings."""
    tokens: list[str] = []
    for raw in _TOKEN.findall(text.lower()):
        if raw in _STOPWORDS:
            continue
        token = raw
        for suffix in ("ing", "ed", "es", "s"):
            if token.endswith(suffix) and len(token) - len(suffix) >= 3:
                token = token[: -len(suffix)]
                break
        tokens.append(token)
    return tokens


class Embedder(Protocol):
    dim: int

    def embed(self, text: str) -> np.ndarray:
        """Return a unit-length float32 vector of length ``dim``."""
        ...


def _hash(token: str) -> int:
    return int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "little")


class HashingEmbedder:
    def __init__(self, dim: int = 512, bigram_weight: float = 0.6) -> None:
        self.dim = dim
        self.bigram_weight = bigram_weight

    def embed(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dim, dtype=np.float32)
        tokens = normalize_tokens(text)
        features = [(t, 1.0) for t in tokens]
        features += [(f"{a}_{b}", self.bigram_weight) for a, b in pairwise(tokens)]
        for feature, weight in features:
            h = _hash(feature)
            sign = 1.0 if (h >> 40) & 1 else -1.0
            vector[h % self.dim] += sign * weight
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector /= norm
        return vector


class SentenceTransformerEmbedder:
    """Wraps a sentence-transformers model. Pass ``model`` to inject one (used by tests)."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2", model=None):
        if model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:  # pragma: no cover - depends on optional extra
                raise RuntimeError(
                    "install the extra: pip install 'llm-gateway[semantic]'"
                ) from exc
            model = SentenceTransformer(model_name)
        self._model = model
        self.dim = int(model.get_sentence_embedding_dimension())

    def embed(self, text: str) -> np.ndarray:
        vector = np.asarray(self._model.encode(text), dtype=np.float32)
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm > 0 else vector


def build_embedder(kind: str, *, dim: int, st_model: str) -> Embedder:
    if kind == "hashing":
        return HashingEmbedder(dim=dim)
    if kind == "sentence-transformers":
        return SentenceTransformerEmbedder(st_model)
    raise ValueError(f"unknown embedder {kind!r}")
