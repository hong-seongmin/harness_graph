from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import HTTPException, Request, status
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_artifact_store(request: Request) -> ArtifactStore:
    return request.app.state.artifact_store


def get_sessionmaker(request: Request) -> async_sessionmaker:
    return request.app.state.sessionmaker


def get_qdrant_client(request: Request) -> QdrantClient:
    return request.app.state.qdrant_client


def get_embedding_provider(request: Request) -> EmbeddingProvider:
    provider = getattr(request.app.state, "embedding_provider", None)
    if provider is None:
        detail = getattr(request.app.state, "embedding_provider_error", None) or "Embedding provider is not configured."
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"OpenAI-backed semantic features are unavailable: {detail}",
        )
    return provider


def get_embedding_provider_optional(request: Request) -> EmbeddingProvider | None:
    return getattr(request.app.state, "embedding_provider", None)


def get_neo4j_client(request: Request) -> GraphClient:
    return request.app.state.neo4j_client


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_report_agent_runner(request: Request):
    return getattr(request.app.state, "report_agent_runner", None)
