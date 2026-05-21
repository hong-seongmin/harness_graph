from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.artifacts import read_artifact_content
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Artifact, Repo
from harnessgraph.entities import extract_entities
from harnessgraph.evolution import mine_git_history
from harnessgraph.file_index import build_file_index
from harnessgraph.harness_map import build_harness_map


async def repo_harness_map(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    repo_path = Path(repo.local_path)
    run = await _latest_run(session, repo.repo_id)
    warnings: list[str] = []
    entity_index: dict[str, Any] | None = None
    evolution_index: dict[str, Any] | None = None

    if run is not None:
        artifact_ids = _artifact_ids(run)
        entity_index = await _load_json_artifact(session, store, artifact_ids.get("entity_index"), warnings, "entity_index")
        evolution_index = await _load_json_artifact(session, store, artifact_ids.get("evolution_index"), warnings, "evolution_index")

    if entity_index is None:
        warnings.append("Using live read-only extraction because no entity-index artifact was found for the latest run.")
        file_index = build_file_index(repo.repo_id, repo_path)
        entity_index = extract_entities(repo_path, file_index)

    if evolution_index is None:
        warnings.append("Using live read-only git mining because no evolution-index artifact was found for the latest run.")
        evolution_index = mine_git_history(repo_path)

    return build_harness_map(
        repo.repo_id,
        entity_index=entity_index,
        evolution_index=evolution_index,
        repo_path=repo_path,
        run_id=run.run_id if run is not None else None,
        warnings=warnings,
    )


async def _latest_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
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


def _artifact_ids(run: AnalysisRun) -> dict[str, str]:
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    artifact_ids = metadata.get("artifact_ids")
    if not isinstance(artifact_ids, dict):
        return {}
    return {str(key): str(value) for key, value in artifact_ids.items() if isinstance(value, str)}


async def _load_json_artifact(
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
        warnings.append(f"Latest run references missing {name} artifact {artifact_id}.")
        return None
    content = read_artifact_content(store, artifact)
    if not isinstance(content, dict):
        warnings.append(f"Latest run {name} artifact {artifact_id} did not contain a JSON object.")
        return None
    return content
