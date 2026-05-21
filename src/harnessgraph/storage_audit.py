from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, or_, select

from harnessgraph.db import (
    AnalysisEvent,
    AnalysisRun,
    AnalysisSnapshot,
    Artifact,
    CanonicalEntity,
    CanonicalRelation,
    Evidence,
    EvidenceLink,
    Repo,
    Report,
    SearchQueryLog,
    create_engine,
    create_sessionmaker,
    get_database_url,
    redact_database_url,
)

DEMO_REPO_IDS = ("oh-my-codex", "superpowers")


@dataclass(frozen=True)
class StorageAudit:
    database_url: str
    counts: dict[str, int]
    artifact_kinds: dict[str, int]
    repo_runs: dict[str, dict[str, Any]]


async def audit_storage(database_url: str | None = None) -> StorageAudit:
    resolved_url = get_database_url(database_url)
    engine = create_engine(resolved_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            counts = {
                "repos": await _count(session, Repo),
                "analysis_runs": await _count(session, AnalysisRun),
                "analysis_events": await _count(session, AnalysisEvent),
                "analysis_snapshots": await _count(session, AnalysisSnapshot),
                "artifacts": await _count(session, Artifact),
                "evidence": await _count(session, Evidence),
                "evidence_links": await _count(session, EvidenceLink),
                "canonical_entities": await _count(session, CanonicalEntity),
                "canonical_relations": await _count(session, CanonicalRelation),
                "reports": await _count(session, Report),
                "search_query_logs": await _count(session, SearchQueryLog),
            }
            artifact_kinds = {
                str(kind): int(count)
                for kind, count in (
                    await session.execute(
                        select(Artifact.kind, func.count(Artifact.artifact_id))
                        .group_by(Artifact.kind)
                        .order_by(Artifact.kind)
                    )
                ).all()
            }
            repo_runs: dict[str, dict[str, Any]] = {}
            repos = (await session.scalars(select(Repo).order_by(Repo.repo_id))).all()
            for repo in repos:
                latest = (
                    await session.scalars(
                        select(AnalysisRun)
                        .where(AnalysisRun.repo_id == repo.repo_id)
                        .order_by(AnalysisRun.updated_at.desc())
                        .limit(1)
                    )
                ).first()
                repo_runs[repo.repo_id] = {
                    "local_path": repo.local_path,
                    "read_only": repo.read_only,
                    "latest_run_id": latest.run_id if latest else None,
                    "latest_run_kind": latest.kind if latest else None,
                    "latest_run_status": latest.status if latest else None,
                }
            return StorageAudit(
                database_url=redact_database_url(resolved_url),
                counts=counts,
                artifact_kinds=artifact_kinds,
                repo_runs=repo_runs,
            )
    finally:
        await engine.dispose()


async def reset_demo_storage(database_url: str | None = None, *, repo_ids: tuple[str, ...] = DEMO_REPO_IDS) -> dict[str, int]:
    resolved_url = get_database_url(database_url)
    engine = create_engine(resolved_url)
    sessionmaker = create_sessionmaker(engine)
    deleted: dict[str, int] = {}
    try:
        async with sessionmaker() as session:
            run_ids = [
                str(run_id)
                for run_id in (
                    await session.scalars(select(AnalysisRun.run_id).where(AnalysisRun.repo_id.in_(repo_ids)))
                ).all()
            ]
            artifact_ids = [
                str(artifact_id)
                for artifact_id in (
                    await session.scalars(select(Artifact.artifact_id).where(Artifact.repo_id.in_(repo_ids)))
                ).all()
            ]
            deleted["evidence_links"] = await _delete_count(session, delete(EvidenceLink).where(EvidenceLink.repo_id.in_(repo_ids)))
            deleted["canonical_relations"] = await _delete_count(
                session,
                delete(CanonicalRelation).where(CanonicalRelation.repo_id.in_(repo_ids)),
            )
            deleted["canonical_entities"] = await _delete_count(
                session,
                delete(CanonicalEntity).where(CanonicalEntity.repo_id.in_(repo_ids)),
            )
            deleted["analysis_snapshots"] = await _delete_count(
                session,
                delete(AnalysisSnapshot).where(AnalysisSnapshot.repo_id.in_(repo_ids)),
            )
            report_conditions = []
            if run_ids:
                report_conditions.append(Report.run_id.in_(run_ids))
            if artifact_ids:
                report_conditions.extend(
                    [
                        Report.artifact_id.in_(artifact_ids),
                        Report.evidence_check_artifact_id.in_(artifact_ids),
                    ]
                )
            if report_conditions:
                deleted["reports"] = await _delete_count(session, delete(Report).where(or_(*report_conditions)))
                deleted["analysis_events"] = await _delete_count(
                    session,
                    delete(AnalysisEvent).where(AnalysisEvent.run_id.in_(run_ids)),
                )
            else:
                deleted["reports"] = 0
                deleted["analysis_events"] = 0
            deleted["evidence"] = await _delete_count(session, delete(Evidence).where(Evidence.repo_id.in_(repo_ids)))
            deleted["artifacts"] = await _delete_count(session, delete(Artifact).where(Artifact.repo_id.in_(repo_ids)))
            if run_ids:
                deleted["analysis_runs"] = await _delete_count(
                    session,
                    delete(AnalysisRun).where(AnalysisRun.run_id.in_(run_ids)),
                )
            else:
                deleted["analysis_runs"] = 0
            deleted["repos"] = await _delete_count(session, delete(Repo).where(Repo.repo_id.in_(repo_ids)))
            await session.commit()
            return deleted
    finally:
        await engine.dispose()


def render_audit(audit: StorageAudit) -> str:
    lines = ["harnessGraph storage audit", f"database: {audit.database_url}", "", "counts:"]
    for key, value in audit.counts.items():
        lines.append(f"  {key}: {value}")
    lines.append("")
    lines.append("artifact kinds:")
    for key, value in audit.artifact_kinds.items():
        lines.append(f"  {key}: {value}")
    lines.append("")
    lines.append("repos:")
    for repo_id, repo in audit.repo_runs.items():
        lines.append(
            "  "
            f"{repo_id}: read_only={repo['read_only']} "
            f"latest={repo['latest_run_id']} {repo['latest_run_kind']} {repo['latest_run_status']}"
        )
    return "\n".join(lines) + "\n"


def audit_storage_sync(database_url: str | None = None) -> StorageAudit:
    return asyncio.run(audit_storage(database_url))


def reset_demo_storage_sync(database_url: str | None = None, *, repo_ids: tuple[str, ...] = DEMO_REPO_IDS) -> dict[str, int]:
    return asyncio.run(reset_demo_storage(database_url, repo_ids=repo_ids))


async def _count(session: Any, model: type[Any]) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def _delete_count(session: Any, statement: Any) -> int:
    result = await session.execute(statement)
    return int(result.rowcount or 0)
