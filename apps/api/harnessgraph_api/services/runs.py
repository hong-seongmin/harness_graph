from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.db import AnalysisEvent, AnalysisRun


async def list_runs(session: AsyncSession) -> list[AnalysisRun]:
    result = await session.scalars(select(AnalysisRun).order_by(AnalysisRun.created_at.desc()))
    return list(result)


async def list_run_summaries(
    session: AsyncSession,
    *,
    repo_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, object]]:
    query = select(AnalysisRun).order_by(AnalysisRun.created_at.desc()).limit(max(1, min(limit, 500)))
    if repo_id:
        query = query.where(AnalysisRun.repo_id == repo_id)
    result = await session.scalars(query)
    return [_run_summary(run) for run in result]


async def get_run(session: AsyncSession, run_id: str) -> AnalysisRun | None:
    return await session.get(AnalysisRun, run_id)


async def list_run_events(session: AsyncSession, run_id: str) -> list[AnalysisEvent]:
    result = await session.scalars(
        select(AnalysisEvent)
        .where(AnalysisEvent.run_id == run_id)
        .order_by(AnalysisEvent.sequence, AnalysisEvent.created_at)
    )
    return list(result)


def _run_summary(run: AnalysisRun) -> dict[str, object]:
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    artifact_ids = metadata.get("artifact_ids")
    latest_error = metadata.get("error")
    report_type = metadata.get("report_type")
    repo_ids = metadata.get("repo_ids")
    return {
        "run_id": run.run_id,
        "repo_id": run.repo_id,
        "kind": run.kind,
        "status": run.status,
        "artifact_count": len(artifact_ids) if isinstance(artifact_ids, dict) else 0,
        "artifact_keys": sorted(str(key) for key in artifact_ids) if isinstance(artifact_ids, dict) else [],
        "latest_error": str(latest_error) if isinstance(latest_error, str) and latest_error else None,
        "report_type": str(report_type) if isinstance(report_type, str) and report_type else None,
        "related_repo_ids": [str(value) for value in repo_ids if isinstance(value, str)] if isinstance(repo_ids, list) else [],
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }
