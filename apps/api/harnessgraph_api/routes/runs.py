from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_artifact_store,
    get_embedding_provider_optional,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
    get_sessionmaker,
)
from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse
from apps.api.harnessgraph_api.schemas.runs import (
    AnalysisEventResponse,
    AnalysisRunResponse,
    AnalysisRunSummaryResponse,
    WorkflowStateResponse,
)
from apps.api.harnessgraph_api.services.placeholders import placeholder
from apps.api.harnessgraph_api.services.runs import get_run as get_run_record
from apps.api.harnessgraph_api.services.runs import list_run_events as list_run_event_records
from apps.api.harnessgraph_api.services.runs import list_run_summaries as list_run_summary_records
from apps.api.harnessgraph_api.services.runs import list_runs as list_run_records
from harnessgraph.analysis import TERMINAL_STATUSES
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient
from harnessgraph.workflows.analysis_graph import run_analysis_workflow
from harnessgraph.workflows.context import Neo4jWorkflowService, QdrantWorkflowService, make_runtime_context
from harnessgraph.workflows.state import initial_workflow_state, normalize_workflow_state

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("", response_model=list[AnalysisRunResponse])
async def list_runs(session: AsyncSession = Depends(get_session)) -> list[AnalysisRunResponse]:
    runs = await list_run_records(session)
    return [AnalysisRunResponse.model_validate(run) for run in runs]


@router.get("/summary", response_model=list[AnalysisRunSummaryResponse])
async def list_run_summaries(
    repo_id: str | None = None,
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
) -> list[AnalysisRunSummaryResponse]:
    summaries = await list_run_summary_records(session, repo_id=repo_id, limit=limit)
    return [AnalysisRunSummaryResponse.model_validate(summary) for summary in summaries]


@router.get("/{run_id}/events", response_model=list[AnalysisEventResponse])
async def list_run_events(run_id: str, session: AsyncSession = Depends(get_session)) -> list[AnalysisEventResponse]:
    run = await get_run_record(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    events = await list_run_event_records(session, run_id)
    return [AnalysisEventResponse.model_validate(event) for event in events]


@router.post("/{run_id}/resume", response_model=AnalysisRunResponse)
async def resume_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
    artifact_store: ArtifactStore = Depends(get_artifact_store),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider | None = Depends(get_embedding_provider_optional),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> AnalysisRunResponse:
    run = await get_run_record(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    if run.status in TERMINAL_STATUSES:
        return AnalysisRunResponse.model_validate(run)

    context = make_runtime_context(
        db_session_factory=sessionmaker,
        artifact_store=artifact_store,
        repo_cache_root=settings.repo_cache_root,
        reports_root=settings.reports_root,
        model_settings={"embedding_provider": settings.embedding_provider, "openai_embedding_model": settings.openai_embedding_model},
        qdrant_service=QdrantWorkflowService(
            client=qdrant_client,
            embedding_provider=embedding_provider,
            collection_prefix=settings.qdrant_collection_prefix,
        )
        if embedding_provider is not None
        else None,
        neo4j_service=Neo4jWorkflowService(client=neo4j_client),
    )
    await session.rollback()
    await run_analysis_workflow(run_id=run_id, context=context, database_url=settings.database_url)
    resumed_run = await get_run_record(session, run_id)
    if resumed_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return AnalysisRunResponse.model_validate(resumed_run)


@router.get("/{run_id}/state", response_model=WorkflowStateResponse)
async def get_run_state(run_id: str, session: AsyncSession = Depends(get_session)) -> WorkflowStateResponse:
    run = await get_run_record(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    raw_state = (run.metadata_json or {}).get("workflow_state")
    if isinstance(raw_state, dict):
        return WorkflowStateResponse(state=dict(normalize_workflow_state(raw_state)))
    state = initial_workflow_state(
        run_id=run.run_id,
        task_type=run.kind,
        target_repo_ids=[run.repo_id] if run.repo_id else [],
        current_repo_id=run.repo_id,
    )
    return WorkflowStateResponse(state=dict(state))


@router.get("/{run_id}", response_model=AnalysisRunResponse)
async def get_run(run_id: str, session: AsyncSession = Depends(get_session)) -> AnalysisRunResponse:
    run = await get_run_record(session, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return AnalysisRunResponse.model_validate(run)


@router.post("", response_model=PlaceholderResponse, status_code=status.HTTP_501_NOT_IMPLEMENTED)
async def create_run() -> PlaceholderResponse:
    return placeholder("runs")
