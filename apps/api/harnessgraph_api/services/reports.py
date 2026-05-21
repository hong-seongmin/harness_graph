from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from harnessgraph.agents.report_agent import (
    ReportAgentContext,
    ReportAgentRunner,
    ReportGenerationRequest,
    ReportGenerationResult,
    generate_report,
    read_report,
)
from harnessgraph.analysis import emit_event
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Artifact, Repo, Report, WorkerHeartbeat
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient

REPORT_RUN_KINDS = {"report", "comparison_report"}


def report_context(
    *,
    sessionmaker: async_sessionmaker,
    artifact_store: ArtifactStore,
    qdrant_client: QdrantClient,
    embedding_provider: EmbeddingProvider | None,
    neo4j_client: GraphClient,
    settings: Settings,
) -> ReportAgentContext:
    return ReportAgentContext(
        sessionmaker=sessionmaker,
        artifact_store=artifact_store,
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        qdrant_collection_prefix=settings.qdrant_collection_prefix,
        neo4j_client=neo4j_client,
        model_name=settings.report_model or settings.llm_model,
        surface_model_name=settings.report_surface_model or settings.report_model or settings.llm_model,
        behavior_model_name=settings.report_behavior_model or settings.report_model or settings.llm_model,
        implication_model_name=settings.report_implication_model or settings.report_model or settings.llm_model,
        writer_model_name=settings.report_writer_model or settings.report_model or settings.llm_model,
        checker_model_name=settings.report_checker_model or settings.report_model or settings.llm_model,
        critic_model_name=settings.report_critic_model or settings.report_secondary_model,
        agent_mode=settings.report_agent_mode,
        max_evidence_per_repo=settings.report_max_evidence_per_repo,
        max_refinement_rounds=settings.report_max_refinement_rounds,
    )


async def generate_deepagents_report(
    *,
    context: ReportAgentContext,
    request: ReportGenerationRequest,
    runner: ReportAgentRunner | None,
) -> ReportGenerationResult:
    return await generate_report(context=context, request=request, runner=runner)


async def get_report(*, context: ReportAgentContext, report_id: str) -> ReportGenerationResult | None:
    return await read_report(context, report_id)


async def queue_report_run(
    *,
    sessionmaker: async_sessionmaker,
    repo_ids: list[str],
    report_type: str,
    kind: str,
    title: str | None = None,
    prompt: str | None = None,
) -> AnalysisRun:
    run_id = uuid.uuid4().hex
    primary_repo_id = repo_ids[0] if kind == "report" and repo_ids else None
    async with sessionmaker() as session:
        missing_repo_ids: list[str] = []
        for repo_id in repo_ids:
            if await session.get(Repo, repo_id) is None:
                missing_repo_ids.append(repo_id)
        if missing_repo_ids:
            raise ValueError(f"Repository not found: {', '.join(missing_repo_ids)}")
        run = AnalysisRun(
            run_id=run_id,
            repo_id=primary_repo_id,
            kind=kind,
            status="queued",
            metadata_json={
                "report_type": report_type,
                "repo_ids": repo_ids,
                "title": title,
                "prompt": prompt,
            },
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        await emit_event(
            session,
            run.run_id,
            "run_queued",
            "Report workflow queued.",
            {"report_type": report_type, "repo_ids": repo_ids},
        )
        return run


async def latest_worker_is_fresh(*, sessionmaker: async_sessionmaker, max_age_seconds: float = 300.0) -> bool:
    async with sessionmaker() as session:
        result = await session.scalars(select(WorkerHeartbeat).order_by(desc(WorkerHeartbeat.last_seen_at)).limit(1))
        heartbeat = result.first()
    if heartbeat is None:
        return False
    last_seen_at = heartbeat.last_seen_at
    if last_seen_at.tzinfo is None:
        last_seen_at = last_seen_at.replace(tzinfo=UTC)
    age_seconds = (datetime.now(UTC) - last_seen_at).total_seconds()
    return age_seconds <= max_age_seconds


async def list_report_items(
    *,
    sessionmaker: async_sessionmaker,
    repo_id: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    run_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    bounded_limit = max(1, min(limit, 200))
    async with sessionmaker() as session:
        query = select(Report).order_by(Report.updated_at.desc()).limit(500)
        if status:
            query = query.where(Report.status == status)
        if run_id:
            query = query.where(Report.run_id == run_id)
        reports = list(await session.scalars(query))

        items: list[dict[str, Any]] = []
        for report in reports:
            run = await session.get(AnalysisRun, report.run_id) if report.run_id else None
            artifact = await session.get(Artifact, report.artifact_id) if report.artifact_id else None
            metadata = run.metadata_json if run is not None and isinstance(run.metadata_json, dict) else {}
            report_type = _report_type_from_report(
                metadata=metadata,
                artifact_kind=artifact.kind if artifact is not None else None,
                run_kind=run.kind if run is not None else None,
            )
            repo_ids = _repo_ids_from_metadata(metadata)
            if not repo_ids and run is not None and run.repo_id:
                repo_ids = [run.repo_id]
            if repo_id and repo_id not in repo_ids:
                continue
            if kind and report_type != kind:
                continue
            items.append(
                {
                    "report_id": report.report_id,
                    "title": report.title,
                    "status": report.status,
                    "report_type": report_type,
                    "repo_ids": repo_ids,
                    "run_id": report.run_id,
                    "artifact_id": report.artifact_id,
                    "evidence_check_artifact_id": report.evidence_check_artifact_id,
                    "created_at": report.created_at.isoformat(),
                    "updated_at": report.updated_at.isoformat(),
                }
            )
            if len(items) >= bounded_limit:
                break
        return items


DETERMINISTIC_ANALYSIS_REPORT_KINDS = {
    "file-map": "file_map",
    "entity-map": "entity_map",
    "workflow-map": "workflow_map",
    "evolution-timeline": "evolution_timeline",
}


def _report_type_from_report(
    *,
    metadata: dict[str, Any],
    artifact_kind: str | None,
    run_kind: str | None,
) -> str | None:
    value = metadata.get("report_type")
    if isinstance(value, str) and value:
        return value
    if artifact_kind:
        if artifact_kind.startswith("deepagents-"):
            report_type = artifact_kind.removeprefix("deepagents-")
            if report_type.endswith("-evidence-check"):
                return None
            return report_type
        if artifact_kind in DETERMINISTIC_ANALYSIS_REPORT_KINDS:
            return DETERMINISTIC_ANALYSIS_REPORT_KINDS[artifact_kind]
    if run_kind == "comparison_report":
        return "comparison"
    return None


def _repo_ids_from_metadata(metadata: dict[str, Any]) -> list[str]:
    values = metadata.get("repo_ids")
    if not isinstance(values, list):
        return []
    return [str(value) for value in values if isinstance(value, str) and value]
