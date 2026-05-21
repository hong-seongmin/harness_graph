from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from qdrant_client import QdrantClient
from qdrant_client.http import models

from harnessgraph.analysis_policy import policy_dict, query_expansions
from harnessgraph.chunks import SourceChunk, build_chunks
from harnessgraph.embedding_cache import EmbeddingCache, cache_key, text_hash
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.file_index import build_file_index

SearchMode = Literal["dense", "hybrid"]
UPSERT_BATCH_SIZE = 64
QUERY_SYNONYMS = query_expansions()
HYBRID_POLICY = policy_dict("retrieval.hybrid")


class QdrantUnavailableError(RuntimeError):
    pass


class QdrantCollectionMissingError(QdrantUnavailableError):
    def __init__(self, collection_name: str, repo_id: str) -> None:
        self.collection_name = collection_name
        self.repo_id = repo_id
        super().__init__(f"Semantic index collection {collection_name!r} does not exist for repo {repo_id!r}.")


@dataclass(frozen=True)
class QdrantIndexResult:
    collection_name: str
    repo_id: str
    run_id: str | None
    chunk_count: int


@dataclass(frozen=True)
class SemanticSearchResult:
    score: float
    payload: dict[str, Any]


def create_qdrant_client(*, url: str | None = None, path: str | Path | None = None) -> QdrantClient:
    if path is not None:
        return QdrantClient(path=str(path))
    if url == ":memory:":
        return QdrantClient(location=":memory:")
    return QdrantClient(url=url or "http://localhost:6333", check_compatibility=False)


def collection_name_for_repo(repo_id: str, *, prefix: str = "harnessgraph") -> str:
    safe_repo = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in repo_id)
    return f"{prefix}_{safe_repo}_chunks"


def index_repo_chunks(
    *,
    client: QdrantClient,
    embedding_provider: EmbeddingProvider,
    repo_id: str,
    repo_path: Path,
    run_id: str | None = None,
    collection_name: str | None = None,
    collection_prefix: str = "harnessgraph",
    replace_existing: bool = True,
) -> QdrantIndexResult:
    resolved_collection = collection_name or collection_name_for_repo(repo_id, prefix=collection_prefix)
    file_index = build_file_index(repo_id, repo_path)
    chunks = build_chunks(repo_id, repo_path, file_index, run_id=run_id)
    ensure_collection(client, resolved_collection, embedding_provider.dimension)
    if replace_existing:
        clear_repo_chunks(client, resolved_collection, repo_id)

    if chunks:
        vectors = _embed_chunks_with_cache(embedding_provider, chunks)
        for batch in _point_batches(resolved_collection, chunks, vectors, batch_size=UPSERT_BATCH_SIZE):
            try:
                client.upsert(collection_name=resolved_collection, points=batch, wait=True)
            except Exception as exc:
                raise QdrantUnavailableError(f"Qdrant upsert failed: {exc}") from exc

    return QdrantIndexResult(
        collection_name=resolved_collection,
        repo_id=repo_id,
        run_id=run_id,
        chunk_count=len(chunks),
    )


def _point_batches(
    collection_name: str,
    chunks: list[SourceChunk],
    vectors: list[list[float]],
    *,
    batch_size: int,
) -> list[list[models.PointStruct]]:
    points = [
        models.PointStruct(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{collection_name}:{chunk.payload['chunk_hash']}")),
            vector=vector,
            payload=chunk.payload,
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    return [points[index : index + batch_size] for index in range(0, len(points), batch_size)]


def search_semantic(
    *,
    client: QdrantClient,
    embedding_provider: EmbeddingProvider,
    repo_id: str,
    query: str,
    mode: SearchMode = "dense",
    limit: int = 10,
    entity_type: str | None = None,
    chunk_type: str | None = None,
    collection_name: str | None = None,
    collection_prefix: str = "harnessgraph",
) -> list[SemanticSearchResult]:
    if mode not in {"dense", "hybrid"}:
        raise ValueError(f"Unsupported semantic search mode: {mode}")

    resolved_collection = collection_name or collection_name_for_repo(repo_id, prefix=collection_prefix)
    try:
        exists = client.collection_exists(resolved_collection)
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant collection check failed: {exc}") from exc
    if not exists:
        raise QdrantCollectionMissingError(resolved_collection, repo_id)

    vector = _embed_query_with_cache(embedding_provider, query)
    query_filter = _payload_filter(repo_id=repo_id, entity_type=entity_type, chunk_type=chunk_type)
    query_limit = max(limit * 3, limit) if mode == "hybrid" else limit
    try:
        response = client.query_points(
            collection_name=resolved_collection,
            query=vector,
            query_filter=query_filter,
            limit=query_limit,
            with_payload=True,
        )
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant semantic search failed: {exc}") from exc

    results = [
        SemanticSearchResult(score=float(point.score), payload=dict(point.payload or {}))
        for point in response.points
    ]
    if mode == "hybrid":
        results = _rerank_hybrid(results, query)
    return results[:limit]


def _embed_chunks_with_cache(embedding_provider: EmbeddingProvider, chunks: list[SourceChunk]) -> list[list[float]]:
    cache = EmbeddingCache()
    vectors: list[list[float] | None] = []
    misses: list[tuple[int, SourceChunk, str]] = []
    for index, chunk in enumerate(chunks):
        chunk_text_hash = str(chunk.payload.get("text_hash") or text_hash(chunk.text))
        key = cache_key(provider=embedding_provider, text_hash=chunk_text_hash, purpose="document")
        cached = cache.get(key)
        vectors.append(cached)
        if cached is None:
            misses.append((index, chunk, key))

    if misses:
        embedded = embedding_provider.embed_documents([chunk.text for _, chunk, _ in misses])
        for (index, chunk, key), vector in zip(misses, embedded, strict=True):
            chunk_text_hash = str(chunk.payload.get("text_hash") or text_hash(chunk.text))
            cache.set(
                key,
                vector,
                {
                    "purpose": "document",
                    "provider": str(getattr(embedding_provider, "provider_name", embedding_provider.__class__.__name__)),
                    "model": str(getattr(embedding_provider, "model", embedding_provider.__class__.__name__)),
                    "dimension": embedding_provider.dimension,
                    "text_hash": chunk_text_hash,
                },
            )
            vectors[index] = vector

    return [vector if vector is not None else [] for vector in vectors]


def _embed_query_with_cache(embedding_provider: EmbeddingProvider, query: str) -> list[float]:
    cache = EmbeddingCache()
    query_hash = text_hash(query)
    key = cache_key(provider=embedding_provider, text_hash=query_hash, purpose="query")
    cached = cache.get(key)
    if cached is not None:
        return cached
    vector = embedding_provider.embed_query(query)
    cache.set(
        key,
        vector,
        {
            "purpose": "query",
            "provider": str(getattr(embedding_provider, "provider_name", embedding_provider.__class__.__name__)),
            "model": str(getattr(embedding_provider, "model", embedding_provider.__class__.__name__)),
            "dimension": embedding_provider.dimension,
            "text_hash": query_hash,
        },
    )
    return vector


def ensure_collection(client: QdrantClient, collection_name: str, dimension: int) -> None:
    try:
        exists = client.collection_exists(collection_name)
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant collection check failed: {exc}") from exc

    if exists:
        existing_dimension = _collection_vector_dimension(client, collection_name)
        if existing_dimension == dimension:
            return
        if existing_dimension is None:
            raise QdrantUnavailableError(
                f"Qdrant collection {collection_name!r} uses an unsupported vector configuration."
            )
        try:
            client.delete_collection(collection_name=collection_name)
        except Exception as exc:
            raise QdrantUnavailableError(
                f"Qdrant collection recreation failed for {collection_name!r}: {exc}"
            ) from exc

    try:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE),
        )
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant collection creation failed: {exc}") from exc


def _collection_vector_dimension(client: QdrantClient, collection_name: str) -> int | None:
    try:
        collection = client.get_collection(collection_name)
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant collection inspection failed: {exc}") from exc

    vectors = collection.config.params.vectors
    size = getattr(vectors, "size", None)
    if isinstance(size, int):
        return size
    if isinstance(vectors, dict):
        sizes = {getattr(vector_params, "size", None) for vector_params in vectors.values()}
        if len(sizes) == 1:
            only_size = next(iter(sizes))
            return only_size if isinstance(only_size, int) else None
    return None


def clear_repo_chunks(client: QdrantClient, collection_name: str, repo_id: str) -> None:
    try:
        client.delete(
            collection_name=collection_name,
            points_selector=models.FilterSelector(filter=_payload_filter(repo_id=repo_id, entity_type=None, chunk_type=None)),
            wait=True,
        )
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant repo chunk cleanup failed: {exc}") from exc


def _rerank_hybrid(results: list[SemanticSearchResult], query: str) -> list[SemanticSearchResult]:
    query_terms = _expanded_query_terms(query)
    if not query_terms:
        return results

    rescored = []
    for result in results:
        heading_path = " ".join(str(part) for part in result.payload.get("heading_path", []) if isinstance(part, str))
        preview = (
            f"{result.payload.get('path', '')} "
            f"{heading_path} "
            f"{result.payload.get('entity_name', '')} "
            f"{result.payload.get('chunk_type', '')} "
            f"{result.payload.get('entity_type', '')} "
            f"{result.payload.get('text_preview', '')}"
        ).lower()
        lexical_hits = sum(1 for term in query_terms if term in preview)
        phrase_bonus = _hybrid_float("phrase_bonus", 2.0) if query.strip().lower() in preview else 0.0
        signal_bonus = min(float(result.payload.get("harness_signal_score") or 0), 100.0) / 100.0
        signal_bonus = min(signal_bonus, _hybrid_float("max_signal_bonus", 1.0))
        score = result.score + phrase_bonus + (_hybrid_float("lexical_hit_weight", 0.45) * lexical_hits) + signal_bonus
        payload = {
            **result.payload,
            "score_reason": {
                "dense_score": result.score,
                "lexical_hits": lexical_hits,
                "phrase_bonus": phrase_bonus,
                "harness_signal_bonus": signal_bonus,
            },
        }
        rescored.append(SemanticSearchResult(score=score, payload=payload))
    return sorted(rescored, key=lambda result: result.score, reverse=True)


def _expanded_query_terms(query: str) -> set[str]:
    terms = {term.lower().strip("-_./:#") for term in query.split() if term.strip("-_./:#")}
    expanded = set(terms)
    for term in terms:
        expanded.update(QUERY_SYNONYMS.get(term, set()))
    return {term for term in expanded if len(term) >= 2}


def _hybrid_float(key: str, default: float) -> float:
    value = HYBRID_POLICY.get(key)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def _payload_filter(repo_id: str, entity_type: str | None, chunk_type: str | None) -> models.Filter:
    conditions: list[models.Condition] = [
        models.FieldCondition(
            key="repo_id",
            match=models.MatchValue(value=repo_id),
        )
    ]
    if entity_type:
        conditions.append(
            models.FieldCondition(
                key="entity_type",
                match=models.MatchValue(value=entity_type),
            )
        )
    if chunk_type:
        conditions.append(
            models.FieldCondition(
                key="chunk_type",
                match=models.MatchValue(value=chunk_type),
            )
        )
    return models.Filter(must=conditions)


def chunks_for_repo(repo_id: str, repo_path: Path, *, run_id: str | None = None) -> list[SourceChunk]:
    file_index = build_file_index(repo_id, repo_path)
    return build_chunks(repo_id, repo_path, file_index, run_id=run_id)
