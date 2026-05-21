from __future__ import annotations

from tests.support.embeddings import DeterministicEmbeddingProvider


def _dot(left: list[float], right: list[float]) -> float:
    return sum(left_value * right_value for left_value, right_value in zip(left, right, strict=True))


def test_test_embedding_expands_harness_synonyms() -> None:
    provider = DeterministicEmbeddingProvider(dimension=256)
    query = provider.embed_query("subagent delegation")
    related = provider.embed_query("worker agent delegate workflow")
    unrelated = provider.embed_query("translated quickstart install notes")

    assert _dot(query, related) > _dot(query, unrelated)
