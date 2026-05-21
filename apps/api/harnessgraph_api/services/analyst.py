from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.harness_map import repo_harness_map
from harnessgraph.analyst_projection import (
    build_analyst_brief,
    build_evolution_themes,
    build_workflow_sequences,
)
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Repo


async def repo_analyst_brief(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    harness_map = await repo_harness_map(session, store, repo)
    return build_analyst_brief(harness_map)


async def repo_workflow_sequences(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    harness_map = await repo_harness_map(session, store, repo)
    return build_workflow_sequences(harness_map)


async def repo_evolution_themes(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    harness_map = await repo_harness_map(session, store, repo)
    return build_evolution_themes(harness_map)
