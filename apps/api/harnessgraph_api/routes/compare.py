from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_sessionmaker,
)
from apps.api.harnessgraph_api.schemas.reports import CompareRequest, ReportRunResponse
from apps.api.harnessgraph_api.services.reports import latest_worker_is_fresh, queue_report_run

router = APIRouter(prefix="/api/compare", tags=["compare"])


@router.post("", response_model=ReportRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def compare_repos(
    http_request: Request,
    request: CompareRequest,
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
    settings: Settings = Depends(get_app_settings),
) -> ReportRunResponse:
    await _ensure_worker_available_for_public_demo(settings, sessionmaker)
    try:
        run = await queue_report_run(
            sessionmaker=sessionmaker,
            repo_ids=request.repo_ids,
            report_type="comparison",
            kind="comparison_report",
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
        report_type="comparison",
        repo_ids=request.repo_ids,
        events_url=f"/api/runs/{run.run_id}/events",
        websocket_url=f"/ws/runs/{run.run_id}",
    )


async def _ensure_worker_available_for_public_demo(settings: Settings, sessionmaker: async_sessionmaker) -> None:
    if settings.demo_mode.lower() != "public" and not settings.public_read_only:
        return
    fresh = await latest_worker_is_fresh(sessionmaker=sessionmaker, max_age_seconds=settings.report_stale_run_seconds)
    if not fresh:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "worker_unavailable",
                "message": "Report generation requires a fresh background worker. Read-only comparison data remains available.",
            },
        )
