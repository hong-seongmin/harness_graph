from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, cast

from qdrant_client import QdrantClient
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.schemas.repos import (
    RepoArtifactReadiness,
    RepoLatestRunReadiness,
    RepoNeo4jReadiness,
    RepoQdrantReadiness,
    RepoReadinessResponse,
    RepoSearchModeReadiness,
)
from harnessgraph.db import AnalysisRun, Artifact, Repo
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError
from harnessgraph.qdrant_index import collection_name_for_repo


async def repo_readiness(
    *,
    session: AsyncSession,
    repo: Repo,
    qdrant_client: QdrantClient,
    neo4j_client: GraphClient,
    collection_prefix: str,
    embedding_provider_available: bool,
) -> RepoReadinessResponse:
    analysis = await _latest_analysis(session, repo.repo_id)
    artifacts = await _artifact_readiness(session, repo.repo_id)
    qdrant = _qdrant_readiness(qdrant_client, repo.repo_id, collection_prefix=collection_prefix)
    neo4j = _neo4j_readiness(neo4j_client, repo.repo_id)
    repo_path_exists = Path(repo.local_path).exists()
    semantic_reason = _semantic_reason(qdrant, embedding_provider_available)
    graph_reason = _graph_reason(neo4j)
    search_modes = {
        "exact": RepoSearchModeReadiness(
            enabled=repo_path_exists,
            reason=None if repo_path_exists else "repo_path_missing",
        ),
        "semantic": RepoSearchModeReadiness(
            enabled=semantic_reason is None,
            reason=semantic_reason,
        ),
        "graph": RepoSearchModeReadiness(
            enabled=graph_reason is None,
            reason=graph_reason,
        ),
        "graphrag": RepoSearchModeReadiness(
            enabled=semantic_reason is None and graph_reason is None,
            reason=semantic_reason or graph_reason,
        ),
    }
    return RepoReadinessResponse(
        repo_id=repo.repo_id,
        registered=True,
        repo_path_exists=repo_path_exists,
        analysis=analysis,
        artifacts=artifacts,
        qdrant=qdrant,
        neo4j=neo4j,
        search_modes=search_modes,
    )


async def _latest_analysis(session: AsyncSession, repo_id: str) -> RepoLatestRunReadiness:
    result = await session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.repo_id == repo_id, AnalysisRun.kind == "analysis")
        .order_by(desc(AnalysisRun.updated_at))
        .limit(1)
    )
    run = result.first()
    if run is None:
        return RepoLatestRunReadiness(status="not_started")
    status = cast(
        Literal["queued", "running", "succeeded", "failed", "canceled", "unknown"],
        run.status if run.status in {"queued", "running", "succeeded", "failed", "canceled"} else "unknown",
    )
    return RepoLatestRunReadiness(status=status, run_id=run.run_id, updated_at=run.updated_at)


async def _artifact_readiness(session: AsyncSession, repo_id: str) -> RepoArtifactReadiness:
    rows = await session.execute(
        select(Artifact.kind, func.count(Artifact.artifact_id))
        .where(Artifact.repo_id == repo_id)
        .group_by(Artifact.kind)
    )
    counts = {str(kind): int(count) for kind, count in rows.all()}
    return RepoArtifactReadiness(
        file_index=counts.get("file-index", 0) > 0,
        entity_index=counts.get("entity-index", 0) > 0,
        operation_index=counts.get("operation-index", 0) > 0,
        operation_projection=counts.get("operation-projection", 0) > 0,
        evolution_index=counts.get("evolution-index", 0) > 0,
        document_chunks=counts.get("document-chunks", 0) > 0,
        report_index=counts.get("report-index", 0) > 0,
        counts=counts,
    )


def _qdrant_readiness(
    client: QdrantClient,
    repo_id: str,
    *,
    collection_prefix: str,
) -> RepoQdrantReadiness:
    collection_name = collection_name_for_repo(repo_id, prefix=collection_prefix)
    try:
        if not client.collection_exists(collection_name):
            return RepoQdrantReadiness(status="missing", collection_name=collection_name)
        collection = client.get_collection(collection_name)
        point_count = _int_value(getattr(collection, "points_count", None))
        dimension = _embedding_dimension(collection)
        return RepoQdrantReadiness(
            status="ready",
            collection_name=collection_name,
            point_count=point_count,
            embedding_dimension=dimension,
        )
    except Exception as exc:
        return RepoQdrantReadiness(
            status="unavailable",
            collection_name=collection_name,
            detail=f"Qdrant readiness check failed: {exc}",
        )


def _neo4j_readiness(client: GraphClient, repo_id: str) -> RepoNeo4jReadiness:
    try:
        rows = client.run(
            """
MATCH (n:HarnessGraphNode {repo_id: $repo_id})
OPTIONAL MATCH (n)-[rel]->(m:HarnessGraphNode {repo_id: $repo_id})
RETURN count(DISTINCT n) AS node_count, count(DISTINCT rel) AS edge_count
""".strip(),
            repo_id=repo_id,
        )
        first = rows[0] if rows else {}
        node_count = _int_value(first.get("node_count"))
        edge_count = _int_value(first.get("edge_count"))
        return RepoNeo4jReadiness(
            status="ready" if node_count > 0 else "missing",
            node_count=node_count,
            edge_count=edge_count,
        )
    except Neo4jUnavailableError as exc:
        return RepoNeo4jReadiness(status="unavailable", detail=str(exc))
    except Exception as exc:
        return RepoNeo4jReadiness(status="unavailable", detail=f"Neo4j readiness check failed: {exc}")


def _semantic_reason(qdrant: RepoQdrantReadiness, embedding_provider_available: bool) -> str | None:
    if qdrant.status == "missing":
        return "semantic_index_missing"
    if qdrant.status == "dimension_mismatch":
        return "semantic_index_dimension_mismatch"
    if qdrant.status == "unavailable":
        return "qdrant_unavailable"
    if not embedding_provider_available:
        return "embedding_provider_unavailable"
    return None


def _graph_reason(neo4j: RepoNeo4jReadiness) -> str | None:
    if neo4j.status == "missing":
        return "graph_index_missing"
    if neo4j.status == "unavailable":
        return "neo4j_unavailable"
    return None


def _int_value(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return 0


def _embedding_dimension(collection: Any) -> int | None:
    vectors = getattr(getattr(collection, "config", None), "params", None)
    vectors = getattr(vectors, "vectors", None)
    size = getattr(vectors, "size", None)
    if isinstance(size, int):
        return size
    if isinstance(vectors, dict):
        sizes = {getattr(vector_params, "size", None) for vector_params in vectors.values()}
        if len(sizes) == 1:
            only_size = next(iter(sizes))
            return only_size if isinstance(only_size, int) else None
    return None
