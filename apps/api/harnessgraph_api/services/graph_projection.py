from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.artifacts import read_artifact_content
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.canonical import ProjectionView, build_canonical_indexes
from harnessgraph.db import AnalysisRun, Artifact, Repo
from harnessgraph.entities import extract_entities
from harnessgraph.evolution import mine_git_history
from harnessgraph.file_index import build_file_index


async def repo_graph_projection(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    view: ProjectionView,
) -> dict[str, Any]:
    run = await _latest_analysis_run(session, repo.repo_id)
    warnings: list[str] = []
    projection_index: dict[str, Any] | None = None

    if run is not None:
        artifact_ids = _artifact_ids(run)
        projection_index = await _load_json_artifact(
            session,
            store,
            artifact_ids.get("graph_projection_index"),
            warnings,
            "graph_projection_index",
        )

    if projection_index is None:
        warnings.append("Using live read-only projection build because no graph-projection-index artifact was found.")
        repo_path = Path(repo.local_path)
        file_index = build_file_index(repo.repo_id, repo_path)
        entity_index = extract_entities(repo_path, file_index)
        evolution_index = mine_git_history(repo_path)
        projection_index = build_canonical_indexes(
            repo_id=repo.repo_id,
            entity_index=entity_index,
            evolution_index=evolution_index,
        )["graph_projection_index"]

    views = projection_index.get("views")
    projection = views.get(view) if isinstance(views, dict) else None
    if not isinstance(projection, dict):
        warnings.append(f"Projection view {view!r} was missing; returning an empty view.")
        projection = {
            "schema_version": 1,
            "repo_id": repo.repo_id,
            "view": view,
            "title": f"{view.replace('_', ' ').title()} map",
            "analyst_question": "",
            "health": {},
            "groups": [],
            "links": [],
            "focus_items": [],
            "warnings": [],
        }
    return {
        **projection,
        "run_id": run.run_id if run is not None else None,
        "warnings": [*projection.get("warnings", []), *warnings],
    }


async def _latest_analysis_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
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
        warnings.append(f"Latest analysis run references missing {name} artifact {artifact_id}.")
        return None
    content = read_artifact_content(store, artifact)
    if not isinstance(content, dict):
        warnings.append(f"Latest analysis run {name} artifact {artifact_id} did not contain a JSON object.")
        return None
    return content
