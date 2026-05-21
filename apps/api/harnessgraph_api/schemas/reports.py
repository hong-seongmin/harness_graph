from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ReportType = Literal["repo_teardown", "workflow_map", "evolution_timeline", "comparison", "onboarding_guide"]


class ReportGenerateRequest(BaseModel):
    report_type: ReportType
    repo_ids: list[str] = Field(min_length=1)
    title: str | None = None
    prompt: str | None = None


class CompareRequest(BaseModel):
    repo_ids: list[str] = Field(min_length=2)
    title: str | None = None
    prompt: str | None = None


class ReportGenerateResponse(BaseModel):
    report_id: str
    report_type: str
    status: str
    artifact_id: str
    evidence_check_artifact_id: str
    markdown: str
    evidence_check: dict[str, Any]


class ReportReadResponse(ReportGenerateResponse):
    pass


class ReportRunResponse(BaseModel):
    run_id: str
    kind: str
    status: str
    report_type: str
    repo_ids: list[str]
    events_url: str
    websocket_url: str


class ReportListItemResponse(BaseModel):
    report_id: str
    title: str
    status: str
    report_type: str | None
    repo_ids: list[str]
    run_id: str | None
    artifact_id: str | None
    evidence_check_artifact_id: str | None
    created_at: str
    updated_at: str
