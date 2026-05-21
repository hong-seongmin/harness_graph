from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisEvent, AnalysisRun, Artifact, Evidence, Repo, utc_now

TERMINAL_STATUSES = {"succeeded", "failed", "canceled"}
QUEUED_STATUS = "queued"
RUNNING_STATUS = "running"
SUCCEEDED_STATUS = "succeeded"
FAILED_STATUS = "failed"
CANCELED_STATUS = "canceled"


async def queue_analysis_run(session: AsyncSession, repo: Repo) -> AnalysisRun:
    run = AnalysisRun(
        run_id=uuid.uuid4().hex,
        repo_id=repo.repo_id,
        kind="analysis",
        status=QUEUED_STATUS,
        metadata_json={},
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    await emit_event(session, run.run_id, "run_queued", "Analysis run queued.", {"repo_id": repo.repo_id})
    return run


async def claim_next_queued_run(session: AsyncSession) -> AnalysisRun | None:
    result = await session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.status == QUEUED_STATUS)
        .order_by(AnalysisRun.created_at)
        .limit(1)
    )
    run = result.first()
    if run is None:
        return None
    run.status = RUNNING_STATUS
    run.updated_at = utc_now()
    await session.commit()
    await session.refresh(run)
    return run


async def process_run(
    session: AsyncSession,
    run: AnalysisRun,
    *,
    artifact_store: ArtifactStore,
    reports_root: Path,
    sessionmaker: async_sessionmaker | None = None,
    database_url: str | None = None,
    repo_cache_root: Path | None = None,
    qdrant_service: Any | None = None,
    neo4j_service: Any | None = None,
    model_settings: dict[str, Any] | None = None,
) -> AnalysisRun:
    run_id = run.run_id
    try:
        if sessionmaker is None:
            raise ValueError("process_run requires a db session factory for LangGraph workflows.")
        from harnessgraph.manifest import find_project_root
        from harnessgraph.workflows.analysis_graph import run_analysis_workflow
        from harnessgraph.workflows.context import make_runtime_context

        project_root = find_project_root()
        context = make_runtime_context(
            db_session_factory=sessionmaker,
            artifact_store=artifact_store,
            repo_cache_root=repo_cache_root or project_root / "data" / "repos",
            reports_root=reports_root,
            model_settings=model_settings or {},
            qdrant_service=qdrant_service,
            neo4j_service=neo4j_service,
        )
        # The claimed run was refreshed on this session, which opens a new
        # transaction. LangGraph's Postgres checkpointer creates concurrent
        # indexes during setup and must not wait on an idle worker transaction.
        await session.rollback()
        await run_analysis_workflow(run_id=run_id, context=context, database_url=database_url)
        completed_run = await session.get(AnalysisRun, run_id)
        if completed_run is None:
            raise ValueError(f"Run not found after workflow completion: {run_id}")
        return completed_run
    except Exception as exc:
        await session.rollback()
        failed_run = await session.get(AnalysisRun, run_id)
        if failed_run is None:
            raise
        await fail_run(session, failed_run, str(exc))
        return failed_run


def validate_repo_target(repo: Repo) -> Path:
    if not repo.read_only:
        raise ValueError("Repository is not marked read-only.")
    path = Path(repo.local_path).expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {repo.local_path}")
    return path


async def fail_run(session: AsyncSession, run: AnalysisRun, error: str) -> None:
    run.status = FAILED_STATUS
    existing_metadata = dict(run.metadata_json or {})
    existing_metadata["error"] = error
    run.metadata_json = existing_metadata
    run.updated_at = utc_now()
    await session.commit()
    await session.refresh(run)
    await emit_event(session, run.run_id, "run_failed", "Analysis run failed.", {"error": error})


async def emit_event(
    session: AsyncSession,
    run_id: str,
    event_type: str,
    message: str,
    payload: dict[str, Any] | None = None,
) -> AnalysisEvent:
    sequence_result = await session.scalar(
        select(func.max(AnalysisEvent.sequence)).where(AnalysisEvent.run_id == run_id)
    )
    sequence = int(sequence_result or 0) + 1
    event = AnalysisEvent(
        event_id=uuid.uuid4().hex,
        run_id=run_id,
        sequence=sequence,
        event_type=event_type,
        message=message,
        payload_json=payload or {},
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    return event


async def emit_entity_evidence(session: AsyncSession, repo_id: str, entity_index: dict[str, Any]) -> None:
    seen: set[str] = set()
    for entity in entity_index.get("entities", []):
        evidence = entity.get("evidence")
        if not isinstance(evidence, dict):
            continue
        evidence_id = str(entity.get("evidence_ref") or evidence.get("evidence_id") or uuid.uuid4().hex)
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        await session.merge(
            Evidence(
                evidence_id=evidence_id,
                repo_id=repo_id,
                source_path=str(entity.get("path", "")),
                start_line=entity.get("line_start") or entity.get("start_line"),
                end_line=entity.get("line_end") or entity.get("end_line"),
                commit_hash=evidence.get("commit_sha") if isinstance(evidence.get("commit_sha"), str) else None,
                evidence_kind=str(entity.get("entity_type", "entity")),
                metadata_json={
                    "entity_id": entity.get("entity_id"),
                    "name": entity.get("name"),
                    "snippet_hash": evidence.get("snippet_hash"),
                },
            )
        )
    await session.commit()


async def store_json_artifact(
    session: AsyncSession,
    artifact_store: ArtifactStore,
    *,
    kind: str,
    payload: Any,
    repo_id: str | None,
    run_id: str | None,
) -> Artifact:
    stored = artifact_store.write_json(kind, payload, repo_id=repo_id, run_id=run_id)
    artifact = Artifact(
        artifact_id=stored.artifact_id,
        kind=stored.kind,
        media_type=stored.media_type,
        relative_path=stored.relative_path,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        repo_id=repo_id,
        run_id=run_id,
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return artifact


async def store_markdown_artifact(
    session: AsyncSession,
    artifact_store: ArtifactStore,
    *,
    kind: str,
    markdown: str,
    repo_id: str | None,
    run_id: str | None,
) -> Artifact:
    stored = artifact_store.write_markdown(kind, markdown, repo_id=repo_id, run_id=run_id)
    artifact = Artifact(
        artifact_id=stored.artifact_id,
        kind=stored.kind,
        media_type=stored.media_type,
        relative_path=stored.relative_path,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
        repo_id=repo_id,
        run_id=run_id,
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return artifact
