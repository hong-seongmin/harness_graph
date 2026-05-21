from __future__ import annotations

import hashlib
import math
import re

from harnessgraph.analysis_policy import query_expansions

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+")
QUERY_SYNONYMS = query_expansions()


class DeterministicEmbeddingProvider:
    """Deterministic test-only embeddings.

    Product/runtime code must use real embedding providers. This class lives in
    tests/support so deterministic vectors cannot be selected by CLI, Docker, or API config.
    """

    provider_name = "test"
    model = "deterministic-test"

    def __init__(self, dimension: int = 256) -> None:
        self.dimension = dimension

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        tokens = _expanded_tokens(text) or [text.lower()]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        return vector if norm == 0 else [value / norm for value in vector]


def _expanded_tokens(text: str) -> list[str]:
    tokens = TOKEN_PATTERN.findall(text.lower())
    expanded: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        for candidate in QUERY_SYNONYMS.get(token, {token}):
            if candidate in seen:
                continue
            seen.add(candidate)
            expanded.append(candidate)
    return expanded
