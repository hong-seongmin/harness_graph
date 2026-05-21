from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.derived_artifacts import (
    artifact_ids,
    latest_analysis_run,
    load_json_artifact,
    resolve_json_artifact,
)
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Evidence, Repo
from harnessgraph.entities import extract_entities
from harnessgraph.file_index import build_file_index
from harnessgraph.operation_index import build_operation_index


async def repo_operation_map(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    async def builder(run: AnalysisRun | None) -> dict[str, Any]:
        return await _build_operation_index_from_artifacts(session, store, repo, run)

    resolved = await resolve_json_artifact(
        session,
        store,
        repo,
        artifact_key="operation_index",
        artifact_kind="operation-index",
        snapshot_column="operation_index_artifact_id",
        expected_schema_version=1,
        builder=builder,
        validator=_operation_index_staleness,
    )
    operation_index = resolved.payload

    quality = dict(operation_index.get("quality", {})) if isinstance(operation_index.get("quality"), dict) else {}
    quality.update(await _evidence_db_quality(session, operation_index))
    quality["operation_index_source"] = resolved.source

    return {
        **operation_index,
        "run_id": resolved.run.run_id if resolved.run is not None else operation_index.get("run_id"),
        "quality": quality,
        "warnings": [*operation_index.get("warnings", []), *resolved.warnings],
    }


async def _build_operation_index_from_artifacts(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    run: AnalysisRun | None,
) -> dict[str, Any]:
    warnings: list[str] = []
    repo_path = Path(repo.local_path)
    ids = _artifact_ids(run) if run is not None else {}
    file_index = await _load_json_artifact(session, store, ids.get("file_index"), warnings, "file_index")
    entity_index = await _load_json_artifact(session, store, ids.get("entity_index"), warnings, "entity_index")
    if file_index is None:
        file_index = build_file_index(repo.repo_id, repo_path)
    if entity_index is None:
        entity_index = extract_entities(repo_path, file_index)
    operation_index = build_operation_index(
        repo.repo_id,
        repo_path,
        entity_index=entity_index,
        file_index=file_index,
        run_id=run.run_id if run is not None else None,
    )
    if warnings:
        operation_index["warnings"] = [*operation_index.get("warnings", []), *warnings]
    return operation_index


def _build_live_operation_index(repo: Repo, run: AnalysisRun | None) -> dict[str, Any]:
    repo_path = Path(repo.local_path)
    file_index = build_file_index(repo.repo_id, repo_path)
    entity_index = extract_entities(repo_path, file_index)
    return build_operation_index(
        repo.repo_id,
        repo_path,
        entity_index=entity_index,
        file_index=file_index,
        run_id=run.run_id if run is not None else None,
    )


async def _latest_analysis_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
    return await latest_analysis_run(session, repo_id)


def _artifact_ids(run: AnalysisRun) -> dict[str, str]:
    return artifact_ids(run)


async def _load_json_artifact(
    session: AsyncSession,
    store: ArtifactStore,
    artifact_id: str | None,
    warnings: list[str],
    name: str,
) -> dict[str, Any] | None:
    return await load_json_artifact(session, store, artifact_id, warnings, name)


def _operation_index_staleness(payload: dict[str, Any]) -> str | None:
    if "operations" not in payload:
        return "missing operations collection"
    if "nodes" not in payload or "edges" not in payload:
        return "missing node or edge collections"
    return None


async def _evidence_db_quality(session: AsyncSession, operation_index: dict[str, Any]) -> dict[str, Any]:
    evidence_ids = _operation_evidence_ids(operation_index)
    if not evidence_ids:
        return {
            "db_evidence_resolvable_count": 0,
            "db_evidence_unresolved_count": 0,
            "db_evidence_unresolved_ids": [],
        }
    result = await session.execute(select(Evidence.evidence_id).where(Evidence.evidence_id.in_(evidence_ids)))
    present = {str(value) for value in result.scalars()}
    unresolved = sorted(set(evidence_ids) - present)
    return {
        "db_evidence_resolvable_count": len(present),
        "db_evidence_unresolved_count": len(unresolved),
        "db_evidence_unresolved_ids": unresolved[:25],
    }


def _operation_evidence_ids(operation_index: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for collection_name in ("nodes", "edges", "flows", "operations"):
        collection = operation_index.get(collection_name)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict):
                continue
            evidence_id = item.get("evidence_id")
            if isinstance(evidence_id, str) and evidence_id:
                values.append(evidence_id)
            evidence_ids = item.get("evidence_ids")
            if isinstance(evidence_ids, list):
                values.extend(str(value) for value in evidence_ids if isinstance(value, str) and value)
            for nested_name in (
                "entry_surfaces",
                "capabilities",
                "runtime_handlers",
                "delegated_agents",
                "prompt_templates",
                "state_stores",
                "evidence_nodes",
                "trace_edges",
            ):
                nested_collection = item.get(nested_name)
                if not isinstance(nested_collection, list):
                    continue
                for nested in nested_collection:
                    if isinstance(nested, dict) and isinstance(nested.get("evidence_id"), str) and nested["evidence_id"]:
                        values.append(str(nested["evidence_id"]))
    return sorted(set(values))
