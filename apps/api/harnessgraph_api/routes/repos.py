from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from qdrant_client import QdrantClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_artifact_store,
    get_embedding_provider,
    get_embedding_provider_optional,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
)
from apps.api.harnessgraph_api.schemas.graph import (
    AnalystBriefResponse,
    EvidenceTraceResponse,
    EvolutionLaneCommitsResponse,
    EvolutionLaneEventsResponse,
    EvolutionLanesResponse,
    EvolutionSnippetResponse,
    EvolutionStagesResponse,
    EvolutionThemesResponse,
    GraphImportResponse,
    GraphProjectionResponse,
    GraphResponse,
    HarnessMapResponse,
    OperationCanvasResponse,
    OperationMapResponse,
    OperationProjectionResponse,
    StartMapResponse,
    SystemMapResponse,
    WorkflowSequencesResponse,
)
from apps.api.harnessgraph_api.schemas.qdrant import QdrantIndexResponse
from apps.api.harnessgraph_api.schemas.rag import GraphRagPathsResponse, SemanticMapResponse
from apps.api.harnessgraph_api.schemas.repos import RepoCreate, RepoReadinessResponse, RepoResponse
from apps.api.harnessgraph_api.schemas.runs import AnalysisRunResponse
from apps.api.harnessgraph_api.services.analyst import (
    repo_analyst_brief,
    repo_evolution_themes,
    repo_workflow_sequences,
)
from apps.api.harnessgraph_api.services.analyst_views import (
    repo_evidence_trace,
    repo_evolution_stages,
    repo_operation_canvas,
    repo_start_map,
    repo_system_map,
)
from apps.api.harnessgraph_api.services.evolution_lanes import (
    repo_evolution_commits,
    repo_evolution_events,
    repo_evolution_lanes,
    repo_evolution_snippet,
)
from apps.api.harnessgraph_api.services.graph_projection import repo_graph_projection
from apps.api.harnessgraph_api.services.harness_map import repo_harness_map
from apps.api.harnessgraph_api.services.neo4j import index_repo_graph, repo_graph, repo_timeline
from apps.api.harnessgraph_api.services.operation_map import repo_operation_map
from apps.api.harnessgraph_api.services.operation_projection import repo_operation_projection
from apps.api.harnessgraph_api.services.qdrant import index_repo
from apps.api.harnessgraph_api.services.rag import graph_rag_paths, semantic_map
from apps.api.harnessgraph_api.services.readiness import repo_readiness
from apps.api.harnessgraph_api.services.repos import RepoCloneError, RepoConflictError, RepoValidationError
from apps.api.harnessgraph_api.services.repos import create_repo as create_repo_record
from apps.api.harnessgraph_api.services.repos import get_repo as get_repo_record
from apps.api.harnessgraph_api.services.repos import list_repos as list_repo_records
from harnessgraph.analysis import queue_analysis_run
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError
from harnessgraph.qdrant_index import QdrantUnavailableError

router = APIRouter(prefix="/api/repos", tags=["repos"])


@router.get("", response_model=list[RepoResponse])
async def list_repos(session: AsyncSession = Depends(get_session)) -> list[RepoResponse]:
    repos = await list_repo_records(session)
    return [RepoResponse.model_validate(repo) for repo in repos]


@router.post("", response_model=RepoResponse, status_code=status.HTTP_201_CREATED)
async def create_repo(
    request: RepoCreate,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RepoResponse:
    try:
        repo = await create_repo_record(session, request, settings=settings)
    except RepoValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RepoConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RepoCloneError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Repository already exists.") from exc
    return RepoResponse.model_validate(repo)


@router.get("/{repo_id}/readiness", response_model=RepoReadinessResponse)
async def get_repo_readiness(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
    embedding_provider: EmbeddingProvider | None = Depends(get_embedding_provider_optional),
) -> RepoReadinessResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return await repo_readiness(
        session=session,
        repo=repo,
        qdrant_client=qdrant_client,
        neo4j_client=neo4j_client,
        collection_prefix=settings.qdrant_collection_prefix,
        embedding_provider_available=embedding_provider is not None,
    )


@router.post("/{repo_id}/analyze", response_model=AnalysisRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def analyze_repo(repo_id: str, session: AsyncSession = Depends(get_session)) -> AnalysisRunResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    run = await queue_analysis_run(session, repo)
    return AnalysisRunResponse.model_validate(run)


@router.post("/{repo_id}/index/qdrant", response_model=QdrantIndexResponse)
async def index_repo_qdrant(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    settings: Settings = Depends(get_app_settings),
) -> QdrantIndexResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        result = await index_repo(
            session=session,
            client=client,
            embedding_provider=embedding_provider,
            repo=repo,
            collection_prefix=settings.qdrant_collection_prefix,
        )
    except QdrantUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return QdrantIndexResponse(
        status="indexed",
        repo_id=result.repo_id,
        run_id=result.run_id,
        collection_name=result.collection_name,
        chunk_count=result.chunk_count,
    )


@router.post("/{repo_id}/index/neo4j", response_model=GraphImportResponse)
async def index_repo_neo4j(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphImportResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        result = await index_repo_graph(session=session, client=client, repo=repo)
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return GraphImportResponse(
        status="indexed",
        repo_id=result.repo_id,
        node_count=result.node_count,
        edge_count=result.edge_count,
    )


@router.get("/{repo_id}/graph", response_model=GraphResponse)
async def get_repo_graph(
    repo_id: str,
    view: Literal["overview", "workflow", "skill_command", "evolution", "operation"] = "overview",
    session: AsyncSession = Depends(get_session),
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        graph = repo_graph(client=client, repo_id=repo_id, view=view)
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return GraphResponse(**graph.to_dict())


@router.get("/{repo_id}/semantic-map", response_model=SemanticMapResponse)
async def get_repo_semantic_map(
    repo_id: str,
    limit: int = 5000,
    session: AsyncSession = Depends(get_session),
    client: QdrantClient = Depends(get_qdrant_client),
    settings: Settings = Depends(get_app_settings),
) -> SemanticMapResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        return semantic_map(
            client=client,
            repo_id=repo_id,
            collection_prefix=settings.qdrant_collection_prefix,
            limit=max(1, min(limit, 10_000)),
        )
    except QdrantUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.get("/{repo_id}/graph/rag-paths", response_model=GraphRagPathsResponse)
async def get_repo_graph_rag_paths(
    repo_id: str,
    evidence_id: list[str] | None = Query(default=None),
    entity_id: list[str] | None = Query(default=None),
    limit: int = 20,
    session: AsyncSession = Depends(get_session),
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphRagPathsResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    evidence_ids = evidence_id or []
    entity_ids = entity_id or []
    try:
        paths = graph_rag_paths(
            client=client,
            repo_id=repo_id,
            evidence_ids=evidence_ids,
            entity_ids=entity_ids,
            path_ranges=None,
            limit=max(1, min(limit, 100)),
        )
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return GraphRagPathsResponse(
        repo_id=repo_id,
        seed_evidence_ids=evidence_ids,
        seed_entity_ids=entity_ids,
        graph_paths=paths,
    )


@router.get("/{repo_id}/harness-map", response_model=HarnessMapResponse)
async def get_repo_harness_map(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> HarnessMapResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return HarnessMapResponse(**await repo_harness_map(session, store, repo))


@router.get("/{repo_id}/operation-map", response_model=OperationMapResponse)
async def get_repo_operation_map(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> OperationMapResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return OperationMapResponse(**await repo_operation_map(session, store, repo))


@router.get("/{repo_id}/operation-projection", response_model=OperationProjectionResponse)
async def get_repo_operation_projection(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> OperationProjectionResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return OperationProjectionResponse(**await repo_operation_projection(session, store, repo))


@router.get("/{repo_id}/start-map", response_model=StartMapResponse)
async def get_repo_start_map(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> StartMapResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return StartMapResponse(**await repo_start_map(session, store, repo))


@router.get("/{repo_id}/system-map", response_model=SystemMapResponse)
async def get_repo_system_map(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> SystemMapResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return SystemMapResponse(**await repo_system_map(session, store, repo))


@router.get("/{repo_id}/operation-canvas", response_model=OperationCanvasResponse)
async def get_repo_operation_canvas(
    repo_id: str,
    operation_id: str | None = None,
    depth: int = 1,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> OperationCanvasResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    normalized_depth = 2 if depth >= 2 else 1
    return OperationCanvasResponse(
        **await repo_operation_canvas(session, store, repo, operation_id=operation_id, depth=normalized_depth)
    )


@router.get("/{repo_id}/evidence-trace", response_model=EvidenceTraceResponse)
async def get_repo_evidence_trace(
    repo_id: str,
    operation_id: str | None = None,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvidenceTraceResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvidenceTraceResponse(**await repo_evidence_trace(session, store, repo, operation_id=operation_id))


@router.get("/{repo_id}/analyst-brief", response_model=AnalystBriefResponse)
async def get_repo_analyst_brief(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> AnalystBriefResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return AnalystBriefResponse(**await repo_analyst_brief(session, store, repo))


@router.get("/{repo_id}/workflow-sequences", response_model=WorkflowSequencesResponse)
async def get_repo_workflow_sequences(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> WorkflowSequencesResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return WorkflowSequencesResponse(**await repo_workflow_sequences(session, store, repo))


@router.get("/{repo_id}/evolution-themes", response_model=EvolutionThemesResponse)
async def get_repo_evolution_themes(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvolutionThemesResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionThemesResponse(**await repo_evolution_themes(session, store, repo))


@router.get("/{repo_id}/evolution-stages", response_model=EvolutionStagesResponse)
async def get_repo_evolution_stages(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvolutionStagesResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionStagesResponse(**await repo_evolution_stages(session, store, repo))


@router.get("/{repo_id}/evolution-lanes", response_model=EvolutionLanesResponse)
async def get_repo_evolution_lanes(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvolutionLanesResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionLanesResponse(**await repo_evolution_lanes(session, store, repo))


@router.get("/{repo_id}/evolution-events", response_model=EvolutionLaneEventsResponse)
async def get_repo_evolution_events(
    repo_id: str,
    stage_id: str | None = None,
    track_id: str | None = None,
    bucket_id: str | None = None,
    page: int = 1,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvolutionLaneEventsResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionLaneEventsResponse(
        **await repo_evolution_events(
            session,
            store,
            repo,
            stage_id=stage_id,
            track_id=track_id,
            bucket_id=bucket_id,
            page=page,
            limit=limit,
        )
    )


@router.get("/{repo_id}/evolution-commits", response_model=EvolutionLaneCommitsResponse)
async def get_repo_evolution_commits(
    repo_id: str,
    stage_id: str | None = None,
    page: int = 1,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvolutionLaneCommitsResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionLaneCommitsResponse(
        **await repo_evolution_commits(
            session,
            store,
            repo,
            stage_id=stage_id,
            page=page,
            limit=limit,
        )
    )


@router.get("/{repo_id}/evolution-snippet", response_model=EvolutionSnippetResponse)
async def get_repo_evolution_snippet(
    repo_id: str,
    commit_sha: str,
    path: str,
    change_status: str | None = Query(default=None, alias="status"),
    session: AsyncSession = Depends(get_session),
) -> EvolutionSnippetResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return EvolutionSnippetResponse(
        **repo_evolution_snippet(repo, commit_sha=commit_sha, path=path, status=change_status)
    )


@router.get("/{repo_id}/graph/projection", response_model=GraphProjectionResponse)
async def get_repo_graph_projection(
    repo_id: str,
    view: Literal["overview", "workflow", "skill_command", "evolution"] = "overview",
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> GraphProjectionResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return GraphProjectionResponse(**await repo_graph_projection(session, store, repo, view=view))


@router.get("/{repo_id}/timeline", response_model=GraphResponse)
async def get_repo_timeline(
    repo_id: str,
    session: AsyncSession = Depends(get_session),
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        graph = repo_timeline(client=client, repo_id=repo_id)
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return GraphResponse(**graph.to_dict())


@router.get("/{repo_id}", response_model=RepoResponse)
async def get_repo(repo_id: str, session: AsyncSession = Depends(get_session)) -> RepoResponse:
    repo = await get_repo_record(session, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    return RepoResponse.model_validate(repo)
