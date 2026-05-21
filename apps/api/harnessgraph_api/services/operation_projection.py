from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.derived_artifacts import resolve_json_artifact
from apps.api.harnessgraph_api.services.operation_map import repo_operation_map
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Repo
from harnessgraph.operation_projection import (
    OPERATION_PROJECTION_POLICY_VERSION,
    OPERATION_PROJECTION_SCHEMA_VERSION,
    build_operation_projection,
)


async def repo_operation_projection(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    async def builder(_run: AnalysisRun | None) -> dict[str, Any]:
        operation_map = await repo_operation_map(session, store, repo)
        projection = build_operation_projection(operation_map, source="api-derived-operation-map")
        projection["run_id"] = operation_map.get("run_id")
        projection["quality"] = {
            **projection.get("quality", {}),
            **operation_map.get("quality", {}),
        }
        projection["warnings"] = [
            *projection.get("warnings", []),
            *operation_map.get("warnings", []),
        ]
        return projection

    resolved = await resolve_json_artifact(
        session,
        store,
        repo,
        artifact_key="operation_projection",
        artifact_kind="operation-projection",
        snapshot_column="operation_projection_artifact_id",
        expected_schema_version=OPERATION_PROJECTION_SCHEMA_VERSION,
        expected_policy_version=OPERATION_PROJECTION_POLICY_VERSION,
        builder=builder,
        validator=_operation_projection_staleness,
    )
    projection = dict(resolved.payload)
    projection["source"] = projection.get("source") or resolved.source
    projection["run_id"] = resolved.run.run_id if resolved.run is not None else projection.get("run_id")
    projection["quality"] = {
        **(projection.get("quality", {}) if isinstance(projection.get("quality"), dict) else {}),
        "projection_source": resolved.source,
    }
    projection["warnings"] = [
        *projection.get("warnings", []),
        *resolved.warnings,
    ]
    return projection


def _operation_projection_staleness(payload: dict[str, Any]) -> str | None:
    if "operations" not in payload:
        return "missing operations collection"
    if "summary" not in payload:
        return "missing summary"
    operations = payload.get("operations")
    if not isinstance(operations, list):
        return "operations is not a collection"
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        interpretation = operation.get("interpretation")
        if not isinstance(interpretation, dict):
            continue
        summary = str(interpretation.get("summary") or "")
        if "grouped target(s)" in summary:
            return "legacy fanout summary without group breakdown"
        metrics = interpretation.get("metrics")
        if not isinstance(metrics, dict):
            continue
        if int(metrics.get("fanout_group_count") or 0) > 0 and "fanout_breakdown" not in metrics:
            return "missing fanout breakdown metrics"
    return None
