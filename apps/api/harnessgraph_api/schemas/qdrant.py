from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class QdrantIndexResponse(BaseModel):
    status: str
    repo_id: str
    run_id: str | None
    collection_name: str
    chunk_count: int


class SemanticSearchRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    mode: Literal["dense", "hybrid"] = "dense"
    limit: int = Field(default=10, ge=1, le=50)
    top_k: int | None = Field(default=None, ge=1, le=50)
    entity_type: str | None = Field(default=None, min_length=1)
    chunk_type: str | None = Field(default=None, min_length=1)

    @property
    def effective_limit(self) -> int:
        return self.top_k or self.limit


class SemanticSearchHit(BaseModel):
    score: float
    repo_id: str
    run_id: str | None
    commit_sha: str | None
    path: str
    line_start: int
    line_end: int
    heading_path: list[str] = Field(default_factory=list)
    entity_type: str
    entity_id: str
    entity_name: str | None = None
    chunk_type: str
    chunk_hash: str
    text_hash: str
    evidence_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    source_path: str | None = None
    line_range: tuple[int, int] | None = None
    rank_reason: str | None = None
    sort_date: datetime | None = None
    text_preview: str | None = None
    payload: dict[str, Any]


class SemanticSearchResponse(BaseModel):
    repo_id: str
    query: str
    mode: Literal["dense", "hybrid"]
    collection_name: str
    hits: list[SemanticSearchHit]
