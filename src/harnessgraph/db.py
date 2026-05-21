from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEFAULT_DATABASE_URL = "postgresql+asyncpg://harnessgraph:harnessgraph@localhost:5432/harnessgraph"


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Repo(Base):
    __tablename__ = "repos"

    repo_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255))
    local_path: Mapped[str] = mapped_column(Text)
    upstream_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str | None] = mapped_column(ForeignKey("repos.repo_id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(64), default="queued", index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class AnalysisEvent(Base):
    __tablename__ = "analysis_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.run_id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    event_type: Mapped[str] = mapped_column(String(128))
    message: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class Artifact(Base):
    __tablename__ = "artifacts"

    artifact_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(128), index=True)
    media_type: Mapped[str] = mapped_column(String(128))
    relative_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    repo_id: Mapped[str | None] = mapped_column(ForeignKey("repos.repo_id"), nullable=True, index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.run_id"), nullable=True, index=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Evidence(Base):
    __tablename__ = "evidence"

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repos.repo_id"), index=True)
    artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    source_path: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commit_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_kind: Mapped[str] = mapped_column(String(64), default="source")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Report(Base):
    __tablename__ = "reports"

    report_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(64), default="draft", index=True)
    artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    evidence_check_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.run_id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class SearchQueryLog(Base):
    __tablename__ = "search_query_logs"

    query_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    query: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(64))
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SearchInvestigation(Base):
    __tablename__ = "search_investigations"

    investigation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    repo_id: Mapped[str | None] = mapped_column(ForeignKey("repos.repo_id"), nullable=True, index=True)
    query: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(64))
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    selected_results_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class UsageRecord(Base):
    __tablename__ = "usage_records"

    usage_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    usage_day: Mapped[str] = mapped_column(String(10), index=True)
    route: Mapped[str] = mapped_column(Text)
    capability: Mapped[str] = mapped_column(String(64), index=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    client_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    embedding_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_usd_micros: Mapped[int] = mapped_column(Integer, default=0)
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255))
    pid: Mapped[int] = mapped_column(Integer)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class AnalysisSnapshot(Base):
    __tablename__ = "analysis_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repos.repo_id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.run_id"), index=True)
    commit_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_index_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    entity_index_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    canonical_entity_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    canonical_relation_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    graph_projection_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    operation_index_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    operation_projection_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    evolution_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("artifacts.artifact_id"), nullable=True)
    quality_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class CanonicalEntity(Base):
    __tablename__ = "canonical_entities"

    entity_uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repos.repo_id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.run_id"), index=True)
    entity_type: Mapped[str] = mapped_column(String(64), index=True)
    display_name: Mapped[str] = mapped_column(Text)
    primary_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    line_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    line_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_id: Mapped[str | None] = mapped_column(ForeignKey("evidence.evidence_id"), nullable=True, index=True)
    commit_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class CanonicalRelation(Base):
    __tablename__ = "canonical_relations"

    relation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repos.repo_id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.run_id"), index=True)
    source_entity_uid: Mapped[str] = mapped_column(String(64), index=True)
    target_entity_uid: Mapped[str] = mapped_column(String(64), index=True)
    relation_type: Mapped[str] = mapped_column(String(64), index=True)
    evidence_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    confidence: Mapped[int] = mapped_column(Integer, default=100)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


class EvidenceLink(Base):
    __tablename__ = "evidence_links"

    link_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[str] = mapped_column(ForeignKey("repos.repo_id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.run_id"), nullable=True, index=True)
    subject_type: Mapped[str] = mapped_column(String(64), index=True)
    subject_id: Mapped[str] = mapped_column(String(128), index=True)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence.evidence_id"), index=True)
    relation: Mapped[str] = mapped_column(String(64), default="supported_by")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)


def get_database_url(database_url: str | None = None) -> str:
    return database_url or os.environ.get("DATABASE_URL") or os.environ.get("HARNESSGRAPH_DATABASE_URL") or DEFAULT_DATABASE_URL


def normalize_database_url(database_url: str) -> str:
    if database_url.startswith("sqlite:///") and not database_url.startswith("sqlite+aiosqlite:///"):
        return database_url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return database_url


def redact_database_url(database_url: str) -> str:
    parsed = urlsplit(database_url)
    if parsed.password is None:
        return database_url
    userinfo = f"{parsed.username}:***@" if parsed.username else "***@"
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return urlunsplit((parsed.scheme, f"{userinfo}{host}{port}", parsed.path, parsed.query, parsed.fragment))


def create_engine(database_url: str | None = None) -> AsyncEngine:
    resolved_url = normalize_database_url(get_database_url(database_url))
    _ensure_sqlite_parent(resolved_url)
    return create_async_engine(resolved_url, future=True)


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_database(database_url: str | None = None) -> None:
    engine = create_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(_migrate_existing_schema)
    finally:
        await engine.dispose()


def _migrate_existing_schema(connection: Any) -> None:
    inspector = inspect(connection)
    if "analysis_snapshots" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("analysis_snapshots")}
    for column in ("operation_index_artifact_id", "operation_projection_artifact_id"):
        if column not in columns:
            connection.execute(text(f"ALTER TABLE analysis_snapshots ADD COLUMN {column} VARCHAR(64)"))


def _ensure_sqlite_parent(database_url: str) -> None:
    prefix = "sqlite+aiosqlite:///"
    if not database_url.startswith(prefix):
        return
    path_text = database_url.removeprefix(prefix)
    if path_text in {":memory:", ""}:
        return
    Path(path_text).expanduser().parent.mkdir(parents=True, exist_ok=True)
