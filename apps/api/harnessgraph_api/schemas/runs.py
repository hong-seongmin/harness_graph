from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AnalysisRunResponse(BaseModel):
    run_id: str
    repo_id: str | None
    kind: str
    status: str
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AnalysisRunSummaryResponse(BaseModel):
    run_id: str
    repo_id: str | None
    kind: str
    status: str
    artifact_count: int = 0
    artifact_keys: list[str] = []
    latest_error: str | None = None
    report_type: str | None = None
    related_repo_ids: list[str] = []
    created_at: datetime
    updated_at: datetime


class AnalysisEventResponse(BaseModel):
    event_id: str
    run_id: str
    sequence: int
    event_type: str
    message: str
    payload_json: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class WorkflowStateResponse(BaseModel):
    state: dict[str, Any]
