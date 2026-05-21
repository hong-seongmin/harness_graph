from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.artifacts import read_artifact_content, store_json_artifact
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, AnalysisSnapshot, Artifact, Repo, utc_now

PayloadBuilder = Callable[[AnalysisRun | None], dict[str, Any] | Awaitable[dict[str, Any]]]
PayloadValidator = Callable[[dict[str, Any]], str | None]


@dataclass(frozen=True)
class ResolvedJsonArtifact:
    payload: dict[str, Any]
    artifact: Artifact | None
    run: AnalysisRun | None
    source: str
    warnings: list[str]
    invalid_reason: str | None = None


async def latest_analysis_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
    result = await session.execute(
        select(AnalysisRun)
        .where(
            AnalysisRun.repo_id == repo_id,
            AnalysisRun.kind == "analysis",
            AnalysisRun.status == "succeeded",
        )
        .order_by(desc(AnalysisRun.updated_at))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def resolve_json_artifact(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    artifact_key: str,
    artifact_kind: str,
    snapshot_column: str | None,
    expected_schema_version: int | None,
    expected_policy_version: str | None = None,
    builder: PayloadBuilder,
    validator: PayloadValidator | None = None,
) -> ResolvedJsonArtifact:
    """Resolve a repo/run derived JSON artifact, materializing it once when stale.

    This keeps API endpoints from rebuilding derived views on every request while
    preserving the evidence source of truth in the artifact store and run metadata.
    """

    warnings: list[str] = []
    run = await latest_analysis_run(session, repo.repo_id)
    artifact_id = await _artifact_id_for_run(session, run, artifact_key, snapshot_column)
    payload, artifact, invalid_reason = await _load_valid_artifact(
        session,
        store,
        repo,
        run,
        artifact_id,
        expected_schema_version=expected_schema_version,
        expected_policy_version=expected_policy_version,
        validator=validator,
        warnings=warnings,
    )
    if payload is not None:
        return ResolvedJsonArtifact(
            payload=payload,
            artifact=artifact,
            run=run,
            source="analysis-artifact",
            warnings=warnings,
            invalid_reason=None,
        )

    built = builder(run)
    if inspect.isawaitable(built):
        built = await built
    built_payload = dict(built)
    if run is None:
        warnings.append(
            f"No succeeded analysis run exists for {repo.repo_id}; using live read-only {artifact_key} without storing it."
        )
        return ResolvedJsonArtifact(
            payload=built_payload,
            artifact=None,
            run=None,
        source="api-live-no-run",
        warnings=warnings,
        invalid_reason=invalid_reason,
    )

    artifact = await store_json_artifact(
        session,
        store,
        kind=artifact_kind,
        payload=built_payload,
        repo_id=repo.repo_id,
        run_id=run.run_id,
    )
    await _record_artifact_ref(
        session,
        repo_id=repo.repo_id,
        run=run,
        artifact_key=artifact_key,
        artifact_id=artifact.artifact_id,
        snapshot_column=snapshot_column,
    )
    warnings.append(f"Materialized missing or stale {artifact_key} artifact for latest run.")
    return ResolvedJsonArtifact(
        payload=built_payload,
        artifact=artifact,
        run=run,
        source="api-backfilled-artifact",
        warnings=warnings,
        invalid_reason=invalid_reason,
    )


def artifact_ids(run: AnalysisRun | None) -> dict[str, str]:
    metadata = run.metadata_json if run is not None and isinstance(run.metadata_json, dict) else {}
    artifact_ids_value = metadata.get("artifact_ids")
    if not isinstance(artifact_ids_value, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in artifact_ids_value.items()
        if isinstance(value, str)
    }


async def load_json_artifact(
    session: AsyncSession,
    store: ArtifactStore,
    artifact_id: str | None,
    warnings: list[str],
    name: str,
) -> dict[str, Any] | None:
    if not artifact_id:
        return None
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None:
        warnings.append(f"Latest analysis run references missing {name} artifact {artifact_id}.")
        return None
    content = read_artifact_content(store, artifact)
    if not isinstance(content, dict):
        warnings.append(f"Latest analysis run {name} artifact {artifact_id} did not contain a JSON object.")
        return None
    return content


async def _artifact_id_for_run(
    session: AsyncSession,
    run: AnalysisRun | None,
    artifact_key: str,
    snapshot_column: str | None,
) -> str | None:
    if run is None:
        return None
    if snapshot_column:
        snapshot = await _snapshot_for_run(session, run)
        if snapshot is not None:
            value = getattr(snapshot, snapshot_column, None)
            if isinstance(value, str) and value:
                return value
    return artifact_ids(run).get(artifact_key)


async def _load_valid_artifact(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    run: AnalysisRun | None,
    artifact_id: str | None,
    *,
    expected_schema_version: int | None,
    expected_policy_version: str | None,
    validator: PayloadValidator | None,
    warnings: list[str],
) -> tuple[dict[str, Any] | None, Artifact | None, str | None]:
    if not artifact_id:
        warnings.append("No materialized artifact reference found for latest run.")
        return None, None, "missing artifact reference"
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None:
        warnings.append(f"Materialized artifact {artifact_id} is missing from metadata.")
        return None, None, "missing artifact metadata"
    if artifact.repo_id != repo.repo_id:
        reason = f"repo mismatch ({artifact.repo_id})"
        warnings.append(f"Materialized artifact {artifact_id} belongs to repo {artifact.repo_id}, not {repo.repo_id}.")
        return None, None, reason
    if run is not None and artifact.run_id != run.run_id:
        reason = f"run mismatch ({artifact.run_id})"
        warnings.append(f"Materialized artifact {artifact_id} belongs to run {artifact.run_id}, not latest run {run.run_id}.")
        return None, None, reason
    content = read_artifact_content(store, artifact)
    if not isinstance(content, dict):
        warnings.append(f"Materialized artifact {artifact_id} is not a JSON object.")
        return None, None, "non-json payload"
    if expected_schema_version is not None and int(content.get("schema_version") or 0) != expected_schema_version:
        reason = f"schema_version {content.get('schema_version')} != {expected_schema_version}"
        warnings.append(
            f"Materialized artifact {artifact_id} has schema_version={content.get('schema_version')}; expected {expected_schema_version}."
        )
        return None, None, reason
    if expected_policy_version is not None and content.get("policy_version") != expected_policy_version:
        reason = f"policy_version {content.get('policy_version')} != {expected_policy_version}"
        warnings.append(
            f"Materialized artifact {artifact_id} has policy_version={content.get('policy_version')}; expected {expected_policy_version}."
        )
        return None, None, reason
    if content.get("repo_id") and content.get("repo_id") != repo.repo_id:
        warnings.append(f"Materialized artifact {artifact_id} payload belongs to repo {content.get('repo_id')}.")
        return None, None, f"payload repo mismatch ({content.get('repo_id')})"
    if run is not None and content.get("run_id") and content.get("run_id") != run.run_id:
        warnings.append(f"Materialized artifact {artifact_id} payload belongs to run {content.get('run_id')}.")
        return None, None, f"payload run mismatch ({content.get('run_id')})"
    if validator is not None:
        stale_reason = validator(content)
        if stale_reason:
            warnings.append(f"Materialized artifact {artifact_id} is stale: {stale_reason}.")
            return None, None, stale_reason
    return content, artifact, None


async def _record_artifact_ref(
    session: AsyncSession,
    *,
    repo_id: str,
    run: AnalysisRun,
    artifact_key: str,
    artifact_id: str,
    snapshot_column: str | None,
) -> None:
    run_in_session = await session.get(AnalysisRun, run.run_id)
    if run_in_session is None:
        return
    metadata = dict(run_in_session.metadata_json or {})
    artifact_ids_value = dict(metadata.get("artifact_ids") or {})
    artifact_ids_value[artifact_key] = artifact_id
    metadata["artifact_ids"] = artifact_ids_value
    run_in_session.metadata_json = metadata
    run_in_session.updated_at = utc_now()
    if snapshot_column:
        snapshot = await _snapshot_for_run(session, run_in_session)
        if snapshot is None:
            snapshot = AnalysisSnapshot(
                snapshot_id=run_in_session.run_id,
                repo_id=repo_id,
                run_id=run_in_session.run_id,
                quality_json={},
            )
            session.add(snapshot)
        setattr(snapshot, snapshot_column, artifact_id)
    await session.commit()


async def _snapshot_for_run(session: AsyncSession, run: AnalysisRun) -> AnalysisSnapshot | None:
    snapshot = await session.get(AnalysisSnapshot, run.run_id)
    if snapshot is not None:
        return snapshot
    result = await session.scalars(
        select(AnalysisSnapshot)
        .where(AnalysisSnapshot.run_id == run.run_id)
        .order_by(desc(AnalysisSnapshot.created_at))
        .limit(1)
    )
    return result.first()
