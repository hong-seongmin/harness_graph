from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import async_sessionmaker
from typing_extensions import TypedDict

from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import normalize_database_url
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient


@dataclass(frozen=True)
class QdrantWorkflowService:
    client: QdrantClient
    embedding_provider: EmbeddingProvider
    collection_prefix: str = "harnessgraph"


@dataclass(frozen=True)
class Neo4jWorkflowService:
    client: GraphClient


class RuntimeContext(TypedDict):
    db_session_factory: async_sessionmaker
    artifact_store: ArtifactStore
    qdrant_service: QdrantWorkflowService | None
    neo4j_service: Neo4jWorkflowService | None
    repo_cache_root: Path
    reports_root: Path
    model_settings: dict[str, Any]


def make_runtime_context(
    *,
    db_session_factory: async_sessionmaker,
    artifact_store: ArtifactStore,
    repo_cache_root: str | Path,
    reports_root: str | Path,
    model_settings: dict[str, Any] | None = None,
    qdrant_service: QdrantWorkflowService | None = None,
    neo4j_service: Neo4jWorkflowService | None = None,
) -> RuntimeContext:
    return {
        "db_session_factory": db_session_factory,
        "artifact_store": artifact_store,
        "qdrant_service": qdrant_service,
        "neo4j_service": neo4j_service,
        "repo_cache_root": Path(repo_cache_root).expanduser().resolve(),
        "reports_root": Path(reports_root).expanduser().resolve(),
        "model_settings": dict(model_settings or {}),
    }


@asynccontextmanager
async def workflow_checkpointer(database_url: str | None) -> AsyncIterator[Any]:
    normalized_url = normalize_database_url(database_url or "")
    if normalized_url.startswith("postgresql+asyncpg://"):
        normalized_url = normalized_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    if normalized_url.startswith("postgresql://"):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(normalized_url) as saver:
            await saver.setup()
            yield saver
        return

    yield InMemorySaver()
