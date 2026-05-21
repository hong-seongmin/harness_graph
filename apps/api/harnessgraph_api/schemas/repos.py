from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class RepoCreate(BaseModel):
    repo_id: str | None = Field(default=None, min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=255)
    local_path: str | None = None
    upstream_url: str | None = None

    @field_validator("repo_id", "display_name", "local_path", "upstream_url", mode="before")
    @classmethod
    def blank_strings_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def require_registration_target(self) -> RepoCreate:
        if self.upstream_url is None and self.local_path is None:
            raise ValueError("Either upstream_url or local_path is required.")
        return self


class RepoResponse(BaseModel):
    repo_id: str
    display_name: str
    local_path: str
    upstream_url: str | None
    read_only: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RepoLatestRunReadiness(BaseModel):
    status: Literal["not_started", "queued", "running", "succeeded", "failed", "canceled", "unknown"]
    run_id: str | None = None
    updated_at: datetime | None = None


class RepoArtifactReadiness(BaseModel):
    file_index: bool = False
    entity_index: bool = False
    operation_index: bool = False
    operation_projection: bool = False
    evolution_index: bool = False
    document_chunks: bool = False
    report_index: bool = False
    counts: dict[str, int] = Field(default_factory=dict)


class RepoQdrantReadiness(BaseModel):
    status: Literal["ready", "missing", "unavailable", "dimension_mismatch"]
    collection_name: str
    point_count: int = 0
    embedding_dimension: int | None = None
    detail: str | None = None


class RepoNeo4jReadiness(BaseModel):
    status: Literal["ready", "missing", "unavailable"]
    node_count: int = 0
    edge_count: int = 0
    detail: str | None = None


class RepoSearchModeReadiness(BaseModel):
    enabled: bool
    reason: str | None = None


class RepoReadinessResponse(BaseModel):
    repo_id: str
    registered: bool
    repo_path_exists: bool
    analysis: RepoLatestRunReadiness
    artifacts: RepoArtifactReadiness
    qdrant: RepoQdrantReadiness
    neo4j: RepoNeo4jReadiness
    search_modes: dict[str, RepoSearchModeReadiness]
