from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    repo_id: str | None = None
    question: str = Field(min_length=1)
    limit: int = Field(default=8, ge=1, le=25)


class AskEvidenceResponse(BaseModel):
    source: Literal["exact", "semantic", "graph", "graphrag", "operation", "evolution"]
    repo_id: str
    label: str
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    preview: str | None = None
    score: float
    evidence_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AskRetrievalSkippedResponse(BaseModel):
    retriever: str
    reason: str


class AskRetrievalPlanResponse(BaseModel):
    question_type: str = "general"
    classifier: str = "rule"
    primary: list[str] = Field(default_factory=list)
    fallback: list[str] = Field(default_factory=list)
    skipped: list[AskRetrievalSkippedResponse] = Field(default_factory=list)


class AskAnswerBlockResponse(BaseModel):
    kind: str
    title: str
    text: str | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AskClaimResponse(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    supported: bool = True
    unsupported_reason: str | None = None


class AskAnswerSegmentResponse(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    run_id: str | None = None
    question: str
    repo_ids: list[str]
    question_type: str = "general"
    retrieval_plan: AskRetrievalPlanResponse = Field(default_factory=AskRetrievalPlanResponse)
    answer: str
    answer_segments: list[AskAnswerSegmentResponse] = Field(default_factory=list)
    answer_blocks: list[AskAnswerBlockResponse] = Field(default_factory=list)
    claims: list[AskClaimResponse] = Field(default_factory=list)
    key_findings: list[str] = Field(default_factory=list)
    graph_paths: list[str] = Field(default_factory=list)
    confidence: str = "low"
    gaps: list[str] = Field(default_factory=list)
    evidence: list[AskEvidenceResponse]
    retrieval_errors: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
