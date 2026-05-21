from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from apps.api.harnessgraph_api.schemas.qdrant import SemanticSearchHit


class GraphRagRequest(BaseModel):
    repo_id: str
    query: str = Field(min_length=1)
    semantic_mode: Literal["dense", "hybrid"] = "hybrid"
    limit: int = Field(default=8, ge=1, le=50)
    entity_type: str | None = Field(default=None, min_length=1)
    chunk_type: str | None = Field(default=None, min_length=1)
    path_limit: int = Field(default=20, ge=1, le=100)


class GraphRagPathNode(BaseModel):
    id: str
    type: str
    label: str
    evidence_id: str | None = None
    path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class GraphRagPathEdge(BaseModel):
    id: str
    source: str
    target: str
    type: str
    evidence_id: str | None = None
    confidence: float | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class GraphRagPath(BaseModel):
    id: str
    seed_id: str
    nodes: list[GraphRagPathNode]
    edges: list[GraphRagPathEdge]
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str


class GraphRagResponse(BaseModel):
    repo_id: str
    query: str
    semantic_hits: list[SemanticSearchHit]
    graph_paths: list[GraphRagPath]
    evidence_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class GraphRagPathsResponse(BaseModel):
    repo_id: str
    seed_evidence_ids: list[str] = Field(default_factory=list)
    seed_entity_ids: list[str] = Field(default_factory=list)
    graph_paths: list[GraphRagPath]
    errors: list[str] = Field(default_factory=list)


class SemanticMapFacet(BaseModel):
    value: str
    count: int


class SemanticMapPath(BaseModel):
    path: str
    count: int
    entity_types: dict[str, int] = Field(default_factory=dict)
    chunk_types: dict[str, int] = Field(default_factory=dict)
    top_heading_paths: list[str] = Field(default_factory=list)


class SemanticMapSample(BaseModel):
    path: str
    line_start: int
    line_end: int
    entity_type: str
    chunk_type: str
    heading_path: list[str] = Field(default_factory=list)
    evidence_id: str | None = None
    harness_signal_score: int = 0
    text_preview: str | None = None


class SemanticMapResponse(BaseModel):
    repo_id: str
    collection_name: str
    point_count: int
    embedding_dimension: int | None = None
    facets: dict[str, list[SemanticMapFacet]] = Field(default_factory=dict)
    paths: list[SemanticMapPath] = Field(default_factory=list)
    samples: list[SemanticMapSample] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
