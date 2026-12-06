"""Token estimation. Deliberately crude (about 4 characters per token) and provider-agnostic."""

from __future__ import annotations

import math


def estimate_tokens(text: str) -> int:
    """Estimate the token count of ``text`` without a tokenizer dependency."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))
