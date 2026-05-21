from __future__ import annotations

import asyncio
import os
import socket
from datetime import timedelta
from pathlib import Path
from typing import cast

from sqlalchemy import select

from harnessgraph.agents.report_agent import REPORT_TYPES, ReportAgentContext, ReportGenerationRequest, ReportType
from harnessgraph.analysis import RUNNING_STATUS, claim_next_queued_run, fail_run, process_run
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisEvent, AnalysisRun, WorkerHeartbeat, create_engine, create_sessionmaker, get_database_url, utc_now
from harnessgraph.embeddings import EmbeddingProviderUnavailableError, create_embedding_provider
from harnessgraph.manifest import find_project_root
from harnessgraph.neo4j_graph import create_neo4j_client
from harnessgraph.qdrant_index import create_qdrant_client
from harnessgraph.workflows.context import Neo4jWorkflowService, QdrantWorkflowService, make_runtime_context
from harnessgraph.workflows.report_graph import run_report_workflow


def get_artifact_root(artifact_root: str | Path | None = None) -> Path:
    if artifact_root is not None:
        return Path(artifact_root).expanduser().resolve()
    env_root = os.environ.get("HARNESSGRAPH_ARTIFACT_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    return find_project_root() / "data" / "artifacts"


def get_reports_root(reports_root: str | Path | None = None) -> Path:
    if reports_root is not None:
        return Path(reports_root).expanduser().resolve()
    env_root = os.environ.get("HARNESSGRAPH_REPORTS_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    return find_project_root() / "reports"


async def run_once(
    *,
    database_url: str | None = None,
    artifact_root: str | Path | None = None,
    reports_root: str | Path | None = None,
) -> str | None:
    resolved_database_url = get_database_url(database_url)
    engine = create_engine(resolved_database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        await reap_stale_report_runs(sessionmaker, stale_after_seconds=report_stale_run_seconds())
        return await _process_next_run(
            sessionmaker=sessionmaker,
            database_url=resolved_database_url,
            artifact_root=artifact_root,
            reports_root=reports_root,
        )
    finally:
        await engine.dispose()


async def run_forever(
    *,
    database_url: str | None = None,
    artifact_root: str | Path | None = None,
    reports_root: str | Path | None = None,
    poll_interval: float = 2.0,
) -> None:
    resolved_database_url = get_database_url(database_url)
    engine = create_engine(resolved_database_url)
    sessionmaker = create_sessionmaker(engine)
    worker_id = worker_identifier()
    last_reap_at = utc_now() - timedelta(seconds=worker_reaper_interval_seconds())
    try:
        while True:
            await record_worker_heartbeat(sessionmaker, worker_id, state="polling")
            now = utc_now()
            if (now - last_reap_at).total_seconds() >= worker_reaper_interval_seconds():
                await reap_stale_report_runs(sessionmaker, stale_after_seconds=report_stale_run_seconds())
                last_reap_at = now
            processed_run_id = await _process_next_run(
                sessionmaker=sessionmaker,
                database_url=resolved_database_url,
                artifact_root=artifact_root,
                reports_root=reports_root,
            )
            await record_worker_heartbeat(
                sessionmaker,
                worker_id,
                state="idle",
                last_processed_run_id=processed_run_id,
            )
            await asyncio.sleep(poll_interval)
    finally:
        await engine.dispose()


async def _process_next_run(
    *,
    sessionmaker,
    database_url: str,
    artifact_root: str | Path | None,
    reports_root: str | Path | None,
) -> str | None:
    async with sessionmaker() as session:
        run = await claim_next_queued_run(session)
        if run is None:
            return None
        await process_claimed_run(
            session=session,
            run=run,
            sessionmaker=sessionmaker,
            database_url=database_url,
            artifact_root=artifact_root,
            reports_root=reports_root,
        )
        return run.run_id


async def process_claimed_run(
    *,
    session,
    run: AnalysisRun,
    sessionmaker,
    database_url: str,
    artifact_root: str | Path | None,
    reports_root: str | Path | None,
) -> AnalysisRun:
    if run.kind == "analysis":
        return await process_run(
            session,
            run,
            artifact_store=ArtifactStore(get_artifact_root(artifact_root)),
            reports_root=get_reports_root(reports_root),
            sessionmaker=sessionmaker,
            database_url=database_url,
            qdrant_service=build_qdrant_service(),
            neo4j_service=build_neo4j_service(),
            model_settings=worker_model_settings(),
        )
    if run.kind in {"report", "comparison_report"}:
        return await process_report_run(
            session=session,
            run=run,
            sessionmaker=sessionmaker,
            database_url=database_url,
            artifact_root=artifact_root,
            reports_root=reports_root,
        )
    await fail_run(session, run, f"Unsupported run kind: {run.kind}")
    return run


async def process_report_run(
    *,
    session,
    run: AnalysisRun,
    sessionmaker,
    database_url: str,
    artifact_root: str | Path | None,
    reports_root: str | Path | None,
) -> AnalysisRun:
    run_id = run.run_id
    neo4j_client = None
    try:
        request = report_request_from_run(run)
        artifact_store = ArtifactStore(get_artifact_root(artifact_root))
        qdrant_client = create_qdrant_client(
            url=os.environ.get("HARNESSGRAPH_QDRANT_URL", "http://localhost:6333"),
            path=os.environ.get("HARNESSGRAPH_QDRANT_PATH"),
        )
        embedding_provider = build_embedding_provider_optional()
        neo4j_client = create_neo4j_client(
            os.environ.get("HARNESSGRAPH_NEO4J_URI") or os.environ.get("NEO4J_URI") or "bolt://localhost:7687",
            os.environ.get("HARNESSGRAPH_NEO4J_USER") or os.environ.get("NEO4J_USER") or "neo4j",
            os.environ.get("HARNESSGRAPH_NEO4J_PASSWORD") or os.environ.get("NEO4J_PASSWORD") or "harnessgraph",
        )
        report_context = ReportAgentContext(
            sessionmaker=sessionmaker,
            artifact_store=artifact_store,
            qdrant_client=qdrant_client,
            embedding_provider=embedding_provider,
            qdrant_collection_prefix=os.environ.get("HARNESSGRAPH_QDRANT_COLLECTION_PREFIX", "harnessgraph"),
            neo4j_client=neo4j_client,
            model_name=os.environ.get("HARNESSGRAPH_REPORT_MODEL") or os.environ.get("HARNESSGRAPH_LLM_MODEL") or "gpt-5-nano",
            surface_model_name=os.environ.get("HARNESSGRAPH_SURFACE_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_SURFACE_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_MODEL")
            or os.environ.get("HARNESSGRAPH_LLM_MODEL")
            or "gpt-5-nano",
            behavior_model_name=os.environ.get("HARNESSGRAPH_BEHAVIOR_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_BEHAVIOR_MODEL")
            or "gpt-5-mini",
            implication_model_name=os.environ.get("HARNESSGRAPH_IMPLICATION_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_IMPLICATION_MODEL")
            or "gpt-5-mini",
            writer_model_name=os.environ.get("HARNESSGRAPH_WRITER_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_WRITER_MODEL")
            or "gpt-5-mini",
            checker_model_name=os.environ.get("HARNESSGRAPH_CHECKER_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_CHECKER_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_MODEL")
            or os.environ.get("HARNESSGRAPH_LLM_MODEL")
            or "gpt-5-nano",
            critic_model_name=os.environ.get("HARNESSGRAPH_REPORT_CRITIC_MODEL")
            or os.environ.get("HARNESSGRAPH_REPORT_SECONDARY_MODEL")
            or "gpt-5-mini",
            agent_mode=os.environ.get("HARNESSGRAPH_REPORT_AGENT_MODE", "deepagents"),
            max_evidence_per_repo=report_max_evidence_per_repo(),
            max_refinement_rounds=int(os.environ.get("HARNESSGRAPH_REPORT_MAX_REFINEMENT_ROUNDS", "2")),
        )
        runtime_context = make_runtime_context(
            db_session_factory=sessionmaker,
            artifact_store=artifact_store,
            repo_cache_root=Path(os.environ.get("HARNESSGRAPH_REPO_CACHE_ROOT", find_project_root() / "data" / "repos")),
            reports_root=get_reports_root(reports_root),
            model_settings={
                "report_request": request,
                "report_context": report_context,
                "report_node_timeout_seconds": report_node_timeout_seconds(),
            },
            qdrant_service=QdrantWorkflowService(
                client=qdrant_client,
                embedding_provider=embedding_provider,
                collection_prefix=os.environ.get("HARNESSGRAPH_QDRANT_COLLECTION_PREFIX", "harnessgraph"),
            )
            if embedding_provider is not None
            else None,
            neo4j_service=Neo4jWorkflowService(client=neo4j_client),
        )
        await session.rollback()
        await run_report_workflow(run_id=run_id, context=runtime_context, database_url=database_url)
        completed_run = await session.get(AnalysisRun, run_id)
        if completed_run is None:
            raise ValueError(f"Run not found after report workflow completion: {run_id}")
        return completed_run
    except Exception as exc:
        await session.rollback()
        failed_run = await session.get(AnalysisRun, run_id)
        if failed_run is None:
            raise
        if failed_run.status != "failed":
            await fail_run(session, failed_run, str(exc))
        return failed_run
    finally:
        if neo4j_client is not None:
            neo4j_client.close()


def report_request_from_run(run: AnalysisRun) -> ReportGenerationRequest:
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    raw_report_type = metadata.get("report_type")
    report_type = raw_report_type if isinstance(raw_report_type, str) and raw_report_type in REPORT_TYPES else None
    if report_type is None:
        report_type = "comparison" if run.kind == "comparison_report" else "repo_teardown"
    raw_repo_ids = metadata.get("repo_ids")
    repo_ids = [str(value) for value in raw_repo_ids if isinstance(value, str)] if isinstance(raw_repo_ids, list) else []
    if not repo_ids and run.repo_id:
        repo_ids = [run.repo_id]
    title = metadata.get("title")
    prompt = metadata.get("prompt")
    return ReportGenerationRequest(
        report_type=cast(ReportType, report_type),
        repo_ids=repo_ids,
        title=title if isinstance(title, str) else None,
        prompt=prompt if isinstance(prompt, str) else None,
    )


async def reap_stale_report_runs(sessionmaker, *, stale_after_seconds: float | None = None) -> int:
    cutoff = utc_now() - timedelta(seconds=stale_after_seconds or report_stale_run_seconds())
    reaped = 0
    async with sessionmaker() as session:
        result = await session.scalars(
            select(AnalysisRun).where(
                AnalysisRun.status == RUNNING_STATUS,
                AnalysisRun.kind.in_(["report", "comparison_report"]),
            )
        )
        for run in list(result):
            event_result = await session.scalars(
                select(AnalysisEvent)
                .where(AnalysisEvent.run_id == run.run_id)
                .order_by(AnalysisEvent.created_at.desc())
                .limit(1)
            )
            latest_event = event_result.first()
            last_seen_at = latest_event.created_at if latest_event is not None else run.updated_at
            if last_seen_at.tzinfo is None:
                last_seen_at = last_seen_at.replace(tzinfo=utc_now().tzinfo)
            if last_seen_at <= cutoff:
                await fail_run(
                    session,
                    run,
                    f"Report run exceeded execution timeout after {int(stale_after_seconds or report_stale_run_seconds())}s without events.",
                )
                reaped += 1
    return reaped


async def record_worker_heartbeat(
    sessionmaker,
    worker_id: str | None = None,
    *,
    state: str = "idle",
    last_processed_run_id: str | None = None,
) -> None:
    resolved_worker_id = worker_id or worker_identifier()
    now = utc_now()
    hostname = socket.gethostname()
    pid = os.getpid()
    async with sessionmaker() as session:
        heartbeat = await session.get(WorkerHeartbeat, resolved_worker_id)
        metadata = {
            "state": state,
            "last_processed_run_id": last_processed_run_id,
        }
        if heartbeat is None:
            session.add(
                WorkerHeartbeat(
                    worker_id=resolved_worker_id,
                    hostname=hostname,
                    pid=pid,
                    last_seen_at=now,
                    metadata_json=metadata,
                )
            )
        else:
            heartbeat.hostname = hostname
            heartbeat.pid = pid
            heartbeat.last_seen_at = now
            heartbeat.metadata_json = metadata
            heartbeat.updated_at = now
        await session.commit()


def worker_identifier() -> str:
    return os.environ.get("HARNESSGRAPH_WORKER_ID") or f"{socket.gethostname()}:{os.getpid()}"


def build_qdrant_service() -> QdrantWorkflowService | None:
    if not worker_indexes_enabled():
        return None
    try:
        embedding_provider = build_embedding_provider_optional()
    except EmbeddingProviderUnavailableError:
        return None
    if embedding_provider is None:
        return None
    return QdrantWorkflowService(
        client=create_qdrant_client(
            url=os.environ.get("HARNESSGRAPH_QDRANT_URL", "http://localhost:6333"),
            path=os.environ.get("HARNESSGRAPH_QDRANT_PATH"),
        ),
        embedding_provider=embedding_provider,
        collection_prefix=os.environ.get("HARNESSGRAPH_QDRANT_COLLECTION_PREFIX", "harnessgraph"),
    )


def build_embedding_provider_optional():
    try:
        return create_embedding_provider(
            os.environ.get("HARNESSGRAPH_EMBEDDING_PROVIDER", "openai"),
            dimension=_optional_int(os.environ.get("HARNESSGRAPH_EMBEDDING_DIMENSION")),
            openai_model=os.environ.get("HARNESSGRAPH_OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        )
    except EmbeddingProviderUnavailableError:
        return None


def build_neo4j_service() -> Neo4jWorkflowService | None:
    if not worker_indexes_enabled():
        return None
    return Neo4jWorkflowService(
        client=create_neo4j_client(
            os.environ.get("HARNESSGRAPH_NEO4J_URI") or os.environ.get("NEO4J_URI") or "bolt://localhost:7687",
            os.environ.get("HARNESSGRAPH_NEO4J_USER") or os.environ.get("NEO4J_USER") or "neo4j",
            os.environ.get("HARNESSGRAPH_NEO4J_PASSWORD") or os.environ.get("NEO4J_PASSWORD") or "harnessgraph",
        )
    )


def worker_model_settings() -> dict[str, str | int]:
    settings: dict[str, str | int] = {
        "embedding_provider": os.environ.get("HARNESSGRAPH_EMBEDDING_PROVIDER", "openai"),
        "openai_embedding_model": os.environ.get("HARNESSGRAPH_OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    }
    dimension = _optional_int(os.environ.get("HARNESSGRAPH_EMBEDDING_DIMENSION"))
    if dimension is not None:
        settings["embedding_dimension"] = dimension
    return settings


def worker_indexes_enabled() -> bool:
    return os.environ.get("HARNESSGRAPH_WORKER_ENABLE_INDEXES", "").lower() in {"1", "true", "yes", "on"}


def report_node_timeout_seconds() -> float:
    return _optional_float(os.environ.get("HARNESSGRAPH_REPORT_NODE_TIMEOUT_SECONDS")) or 180.0


def report_max_evidence_per_repo() -> int:
    return _optional_int(os.environ.get("HARNESSGRAPH_REPORT_MAX_EVIDENCE_PER_REPO")) or 80


def report_stale_run_seconds() -> float:
    return _optional_float(os.environ.get("HARNESSGRAPH_REPORT_STALE_RUN_SECONDS")) or 300.0


def worker_reaper_interval_seconds() -> float:
    return _optional_float(os.environ.get("HARNESSGRAPH_WORKER_REAPER_INTERVAL_SECONDS")) or 60.0


def _optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value)


def _optional_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    return float(value)
