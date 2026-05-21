from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ArtifactResponse(BaseModel):
    artifact_id: str
    kind: str
    media_type: str
    relative_path: str
    sha256: str
    size_bytes: int
    repo_id: str | None
    run_id: str | None
    schema_version: int
    created_at: datetime

    model_config = {"from_attributes": True}


class ArtifactReadResponse(BaseModel):
    artifact: ArtifactResponse
    content: Any
