from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from apps.api.harnessgraph_api.schemas.ask import (
    AskAnswerBlockResponse,
    AskAnswerSegmentResponse,
    AskClaimResponse,
    AskEvidenceResponse,
    AskRetrievalPlanResponse,
)
from apps.api.harnessgraph_api.schemas.qdrant import SemanticSearchHit
from apps.api.harnessgraph_api.schemas.rag import GraphRagPath


class ExactSearchRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class ExactSearchHitResponse(BaseModel):
    repo_id: str
    path: str
    line_start: int
    line_end: int
    text: str
    score: float
    evidence_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    source_path: str | None = None
    line_range: tuple[int, int] | None = None
    rank_reason: str | None = None
    sort_date: datetime | None = None


class ExactSearchResponse(BaseModel):
    repo_id: str
    query: str
    hits: list[ExactSearchHitResponse]


class GraphSearchRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class GraphSearchHitResponse(BaseModel):
    repo_id: str
    node_id: str
    node_type: str
    label: str
    score: float
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    source_path: str | None = None
    line_range: tuple[int | None, int | None] | None = None
    rank_reason: str | None = None
    sort_date: datetime | None = None
    data: dict[str, Any]


class GraphSearchResponse(BaseModel):
    repo_id: str
    query: str
    hits: list[GraphSearchHitResponse]


class HybridSearchRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    semantic_mode: Literal["dense", "hybrid"] = "hybrid"
    limit: int = Field(default=20, ge=1, le=100)
    top_k: int | None = Field(default=None, ge=1, le=100)
    entity_type: str | None = Field(default=None, min_length=1)
    chunk_type: str | None = Field(default=None, min_length=1)

    @property
    def effective_limit(self) -> int:
        return self.top_k or self.limit


class HybridSearchResponse(BaseModel):
    repo_id: str
    query: str
    exact_hits: list[ExactSearchHitResponse]
    semantic_hits: list[SemanticSearchHit]
    graph_hits: list[GraphSearchHitResponse]
    errors: list[str] = Field(default_factory=list)


class InvestigateSearchRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    output_mode: Literal["find_evidence", "answer"] = "find_evidence"
    intent_mode: Literal["auto", "find_evidence", "answer"] = "auto"
    limit: int = Field(default=20, ge=1, le=100)
    force_retrievers: list[str] = Field(default_factory=list)


class InvestigateSearchResponse(BaseModel):
    repo_id: str
    query: str
    query_type: str
    retrieval_query: str
    retrieval_plan: AskRetrievalPlanResponse
    exact_hits: list[ExactSearchHitResponse] = Field(default_factory=list)
    semantic_hits: list[SemanticSearchHit] = Field(default_factory=list)
    graph_hits: list[GraphSearchHitResponse] = Field(default_factory=list)
    graph_paths: list[GraphRagPath] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    observability: dict[str, Any] = Field(default_factory=dict)
    answer: str | None = None
    answer_segments: list[AskAnswerSegmentResponse] = Field(default_factory=list)
    answer_blocks: list[AskAnswerBlockResponse] = Field(default_factory=list)
    claims: list[AskClaimResponse] = Field(default_factory=list)
    key_findings: list[str] = Field(default_factory=list)
    confidence: str | None = None
    gaps: list[str] = Field(default_factory=list)
    evidence: list[AskEvidenceResponse] = Field(default_factory=list)
    retrieval_errors: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)


class SearchInvestigationResultRef(BaseModel):
    source: str
    result_type: str
    evidence_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    repo_id: str | None = None
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    label: str
    score: float | None = None
    entity_id: str | None = None


class SearchInvestigationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    repo_id: str | None = Field(default=None, max_length=128)
    query: str = Field(min_length=1)
    mode: str = Field(min_length=1, max_length=64)
    filters_json: dict[str, Any] = Field(default_factory=dict)
    selected_results_json: list[SearchInvestigationResultRef] = Field(default_factory=list, max_length=100)


class SearchInvestigationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    repo_id: str | None = Field(default=None, max_length=128)
    query: str | None = Field(default=None, min_length=1)
    mode: str | None = Field(default=None, min_length=1, max_length=64)
    filters_json: dict[str, Any] | None = None
    selected_results_json: list[SearchInvestigationResultRef] | None = Field(default=None, max_length=100)


class SearchInvestigationResponse(BaseModel):
    investigation_id: str
    title: str
    repo_id: str | None
    query: str
    mode: str
    filters_json: dict[str, Any]
    selected_results_json: list[SearchInvestigationResultRef]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
