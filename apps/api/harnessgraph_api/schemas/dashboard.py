from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DashboardSummaryStats(BaseModel):
    repo_count: int = 0
    active_run_count: int = 0
    failed_run_count: int = 0
    ready_repo_count: int = 0
    attention_count: int = 0
    latest_activity_at: datetime | None = None


class DashboardDependencyIssueResponse(BaseModel):
    id: str
    name: str
    status: str
    severity: str
    detail: str | None = None


class DashboardAttentionItemResponse(BaseModel):
    id: str
    severity: str
    title: str
    detail: str
    cta_label: str
    href: str
    repo_id: str | None = None
    run_id: str | None = None


class DashboardReadinessItemResponse(BaseModel):
    key: str
    label: str
    ready: bool


class DashboardLatestChangeResponse(BaseModel):
    label: str
    detail: str
    track_id: str | None = None
    changed_at: datetime | None = None


class DashboardRepoInsightResponse(BaseModel):
    repo_id: str
    display_name: str
    local_path: str
    read_only: bool
    latest_analysis_run_id: str | None = None
    latest_analysis_status: str | None = None
    latest_analysis_at: datetime | None = None
    freshness_label: str
    operation_count: int = 0
    complete_operation_count: int = 0
    partial_operation_count: int = 0
    incomplete_operation_count: int = 0
    evidence_count: int = 0
    artifact_count: int = 0
    readiness: list[DashboardReadinessItemResponse] = Field(default_factory=list)
    latest_change: DashboardLatestChangeResponse | None = None
    primary_href: str


class DashboardActivityItemResponse(BaseModel):
    id: str
    kind: str
    status: str
    label: str
    detail: str
    target_label: str
    href: str
    repo_ids: list[str] = Field(default_factory=list)
    run_id: str
    artifact_count: int = 0
    duration_seconds: int | None = None
    updated_at: datetime


class DashboardSummaryResponse(BaseModel):
    schema_version: int = 1
    generated_at: datetime
    summary: DashboardSummaryStats
    dependency_issues: list[DashboardDependencyIssueResponse] = Field(default_factory=list)
    attention_items: list[DashboardAttentionItemResponse] = Field(default_factory=list)
    repos: list[DashboardRepoInsightResponse] = Field(default_factory=list)
    recent_activity: list[DashboardActivityItemResponse] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
