from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EvidenceResponse(BaseModel):
    evidence_id: str
    repo_id: str
    artifact_id: str | None
    source_path: str
    path: str
    start_line: int | None
    end_line: int | None
    line_start: int | None
    line_end: int | None
    commit_hash: str | None
    evidence_kind: str
    metadata_json: dict[str, Any]
    created_at: datetime
    snippet: str | None = None
