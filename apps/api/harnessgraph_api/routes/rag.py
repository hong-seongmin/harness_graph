from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_embedding_provider,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
)
from apps.api.harnessgraph_api.schemas.rag import GraphRagRequest, GraphRagResponse
from apps.api.harnessgraph_api.services.rag import retrieve_graph_rag
from apps.api.harnessgraph_api.services.repos import get_repo as get_repo_record
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient

router = APIRouter(prefix="/api/rag", tags=["rag"])


def _mark_deprecated(response: Response) -> None:
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = '</api/search/investigate>; rel="successor-version"'
    response.headers["X-HarnessGraph-Deprecated"] = "use /api/search/investigate"


@router.post("/retrieve", response_model=GraphRagResponse)
async def retrieve_rag(
    request: GraphRagRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> GraphRagResponse:
    _mark_deprecated(response)
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    semantic_hits, graph_paths, errors = retrieve_graph_rag(
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=neo4j_client,
        repo_id=request.repo_id,
        query=request.query,
        collection_prefix=settings.qdrant_collection_prefix,
        semantic_mode=request.semantic_mode,
        limit=request.limit,
        entity_type=request.entity_type,
        chunk_type=request.chunk_type,
        path_limit=request.path_limit,
    )
    evidence_ids = list(
        dict.fromkeys(
            [
                *[hit.evidence_id for hit in semantic_hits if hit.evidence_id],
                *[evidence_id for path in graph_paths for evidence_id in path.evidence_ids],
            ]
        )
    )
    return GraphRagResponse(
        repo_id=request.repo_id,
        query=request.query,
        semantic_hits=semantic_hits,
        graph_paths=graph_paths,
        evidence_ids=evidence_ids,
        errors=errors,
    )
