from __future__ import annotations

from pathlib import Path

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.db import AnalysisRun, Repo
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.qdrant_index import QdrantIndexResult, SearchMode, SemanticSearchResult, index_repo_chunks, search_semantic


async def latest_succeeded_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
    result = await session.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.repo_id == repo_id,
            AnalysisRun.kind == "analysis",
            AnalysisRun.status == "succeeded",
        )
        .order_by(AnalysisRun.updated_at.desc())
        .limit(1)
    )
    return result.first()


async def index_repo(
    *,
    session: AsyncSession,
    client: QdrantClient,
    embedding_provider: EmbeddingProvider,
    repo: Repo,
    collection_prefix: str,
) -> QdrantIndexResult:
    latest_run = await latest_succeeded_run(session, repo.repo_id)
    return index_repo_chunks(
        client=client,
        embedding_provider=embedding_provider,
        repo_id=repo.repo_id,
        repo_path=Path(repo.local_path),
        run_id=latest_run.run_id if latest_run else None,
        collection_prefix=collection_prefix,
    )


def search_repo(
    *,
    client: QdrantClient,
    embedding_provider: EmbeddingProvider,
    repo_id: str,
    query: str,
    mode: SearchMode,
    limit: int,
    entity_type: str | None = None,
    chunk_type: str | None = None,
    collection_prefix: str,
) -> list[SemanticSearchResult]:
    return search_semantic(
        client=client,
        embedding_provider=embedding_provider,
        repo_id=repo_id,
        query=query,
        mode=mode,
        limit=limit,
        entity_type=entity_type,
        chunk_type=chunk_type,
        collection_prefix=collection_prefix,
    )
