from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.dependencies import get_artifact_store, get_session
from apps.api.harnessgraph_api.schemas.artifacts import ArtifactReadResponse, ArtifactResponse
from apps.api.harnessgraph_api.services.artifacts import get_artifact, read_artifact_content
from harnessgraph.artifacts import ArtifactStore

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


@router.get("/{artifact_id}", response_model=ArtifactReadResponse)
async def read_artifact(
    artifact_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> ArtifactReadResponse:
    artifact = await get_artifact(session, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found.")
    return ArtifactReadResponse(
        artifact=ArtifactResponse.model_validate(artifact),
        content=read_artifact_content(store, artifact),
    )
