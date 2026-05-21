from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from apps.api.harnessgraph_api.config import get_settings
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import create_engine, create_sessionmaker
from harnessgraph.embeddings import EmbeddingProviderUnavailableError, create_embedding_provider
from harnessgraph.neo4j_graph import create_neo4j_client
from harnessgraph.qdrant_index import create_qdrant_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = getattr(app.state, "settings", None) or get_settings()
    app.state.engine = create_engine(app.state.settings.database_url)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.artifact_store = ArtifactStore(app.state.settings.artifact_root)
    try:
        app.state.embedding_provider = create_embedding_provider(
            app.state.settings.embedding_provider,
            dimension=app.state.settings.embedding_dimension,
            openai_model=app.state.settings.openai_embedding_model,
        )
        app.state.embedding_provider_error = None
    except EmbeddingProviderUnavailableError as exc:
        app.state.embedding_provider = None
        app.state.embedding_provider_error = str(exc)
    app.state.qdrant_client = create_qdrant_client(
        url=app.state.settings.qdrant_url,
        path=app.state.settings.qdrant_path,
    )
    app.state.neo4j_client = create_neo4j_client(
        app.state.settings.neo4j_uri,
        app.state.settings.neo4j_user,
        app.state.settings.neo4j_password,
    )
    app.state.started = True
    try:
        yield
    finally:
        app.state.started = False
        app.state.neo4j_client.close()
        await app.state.engine.dispose()
