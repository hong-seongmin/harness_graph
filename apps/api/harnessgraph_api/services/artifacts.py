from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Artifact


async def get_artifact(session: AsyncSession, artifact_id: str) -> Artifact | None:
    return await session.get(Artifact, artifact_id)


def read_artifact_content(store: ArtifactStore, artifact: Artifact) -> Any:
    if artifact.media_type == "application/json":
        return store.read_json(artifact.relative_path)
    return store.read_text(artifact.relative_path)


async def store_json_artifact(
    session: AsyncSession,
    store: ArtifactStore,
    *,
    kind: str,
    payload: Any,
    repo_id: str | None = None,
    run_id: str | None = None,
) -> Artifact:
    stored = store.write_json(kind, payload, repo_id=repo_id, run_id=run_id)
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
    store: ArtifactStore,
    *,
    kind: str,
    markdown: str,
    repo_id: str | None = None,
    run_id: str | None = None,
) -> Artifact:
    stored = store.write_markdown(kind, markdown, repo_id=repo_id, run_id=run_id)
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
