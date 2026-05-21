from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_artifact_store,
    get_embedding_provider_optional,
    get_neo4j_client,
    get_qdrant_client,
    get_sessionmaker,
)
from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse
from apps.api.harnessgraph_api.schemas.reports import (
    ReportGenerateRequest,
    ReportListItemResponse,
    ReportReadResponse,
    ReportRunResponse,
)
from apps.api.harnessgraph_api.services.placeholders import placeholder
from apps.api.harnessgraph_api.services.reports import (
    get_report,
    latest_worker_is_fresh,
    list_report_items,
    queue_report_run,
    report_context,
)
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("", response_model=list[ReportListItemResponse])
async def list_reports(
    repo_id: str | None = None,
    kind: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    run_id: str | None = None,
    limit: int = 50,
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
) -> list[ReportListItemResponse]:
    items = await list_report_items(
        sessionmaker=sessionmaker,
        repo_id=repo_id,
        kind=kind,
        status=status_filter,
        run_id=run_id,
        limit=limit,
    )
    return [ReportListItemResponse(**item) for item in items]


@router.post("", response_model=PlaceholderResponse, status_code=status.HTTP_501_NOT_IMPLEMENTED)
async def create_report() -> PlaceholderResponse:
    return placeholder("reports")


@router.post("/generate", response_model=ReportRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def generate_report(
    http_request: Request,
    request: ReportGenerateRequest,
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
    settings: Settings = Depends(get_app_settings),
) -> ReportRunResponse:
    await _ensure_worker_available_for_public_demo(settings, sessionmaker)
    try:
        run = await queue_report_run(
            sessionmaker=sessionmaker,
            repo_ids=request.repo_ids,
            report_type=request.report_type,
            kind="report",
            title=request.title,
            prompt=request.prompt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    http_request.state.harnessgraph_run_id = run.run_id
    return ReportRunResponse(
        run_id=run.run_id,
        kind=run.kind,
        status=run.status,
        report_type=request.report_type,
        repo_ids=request.repo_ids,
        events_url=f"/api/runs/{run.run_id}/events",
        websocket_url=f"/ws/runs/{run.run_id}",
    )


@router.get("/{report_id}", response_model=ReportReadResponse)
async def read_report(
    report_id: str,
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
    artifact_store: ArtifactStore = Depends(get_artifact_store),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider | None = Depends(get_embedding_provider_optional),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> ReportReadResponse:
    context = report_context(
        sessionmaker=sessionmaker,
        artifact_store=artifact_store,
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=neo4j_client,
        settings=settings,
    )
    result = await get_report(context=context, report_id=report_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    return ReportReadResponse(**result.__dict__)


async def _ensure_worker_available_for_public_demo(settings: Settings, sessionmaker: async_sessionmaker) -> None:
    if settings.demo_mode.lower() != "public" and not settings.public_read_only:
        return
    fresh = await latest_worker_is_fresh(sessionmaker=sessionmaker, max_age_seconds=settings.report_stale_run_seconds)
    if not fresh:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "worker_unavailable",
                "message": "Report generation requires a fresh background worker. Saved reports remain readable.",
            },
        )
