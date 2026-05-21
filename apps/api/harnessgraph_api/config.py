from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from harnessgraph.db import DEFAULT_DATABASE_URL


class Settings(BaseSettings):
    app_name: str = "harnessGraph API"
    environment: str = "local"
    database_url: str = Field(
        default=DEFAULT_DATABASE_URL,
        validation_alias=AliasChoices("DATABASE_URL", "HARNESSGRAPH_DATABASE_URL"),
    )
    artifact_root: Path = Path("data/artifacts")
    reports_root: Path = Path("reports")
    repo_cache_root: Path = Path("data/repos")
    qdrant_url: str = "http://localhost:6333"
    qdrant_path: Path | None = None
    qdrant_collection_prefix: str = "harnessgraph"
    embedding_provider: str = "openai"
    embedding_dimension: int | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    neo4j_uri: str = Field(default="bolt://localhost:7687", validation_alias=AliasChoices("NEO4J_URI", "HARNESSGRAPH_NEO4J_URI"))
    neo4j_user: str = Field(default="neo4j", validation_alias=AliasChoices("NEO4J_USER", "HARNESSGRAPH_NEO4J_USER"))
    neo4j_password: str = Field(
        default="neo4j",
        validation_alias=AliasChoices("NEO4J_PASSWORD", "HARNESSGRAPH_NEO4J_PASSWORD"),
    )
    report_agent_mode: str = "deepagents"
    report_model: str | None = "gpt-5-nano"
    report_surface_model: str | None = Field(
        default="gpt-5-nano",
        validation_alias=AliasChoices("HARNESSGRAPH_SURFACE_MODEL", "HARNESSGRAPH_REPORT_SURFACE_MODEL"),
    )
    report_behavior_model: str | None = Field(
        default="gpt-5-mini",
        validation_alias=AliasChoices("HARNESSGRAPH_BEHAVIOR_MODEL", "HARNESSGRAPH_REPORT_BEHAVIOR_MODEL"),
    )
    report_implication_model: str | None = Field(
        default="gpt-5-mini",
        validation_alias=AliasChoices("HARNESSGRAPH_IMPLICATION_MODEL", "HARNESSGRAPH_REPORT_IMPLICATION_MODEL"),
    )
    report_writer_model: str | None = Field(
        default="gpt-5-mini",
        validation_alias=AliasChoices("HARNESSGRAPH_WRITER_MODEL", "HARNESSGRAPH_REPORT_WRITER_MODEL"),
    )
    report_checker_model: str | None = Field(
        default="gpt-5-nano",
        validation_alias=AliasChoices("HARNESSGRAPH_CHECKER_MODEL", "HARNESSGRAPH_REPORT_CHECKER_MODEL"),
    )
    report_critic_model: str | None = "gpt-5-mini"
    report_secondary_model: str | None = "gpt-4.1-nano"
    report_max_refinement_rounds: int = 2
    llm_provider: str = "disabled"
    llm_model: str = "gpt-5-nano"
    llm_classifier_enabled: bool = False
    llm_polish_enabled: bool = False
    llm_timeout_ms: int = 3000
    llm_temperature: float = 0.0
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
            "http://localhost:3003",
            "http://127.0.0.1:3003",
        ]
    )
    cors_origin_regex: str | None = r"^http://(localhost|127\.0\.0\.1|0\.0\.0\.0|192\.168\.\d{1,3}\.\d{1,3}):30\d{2}$"
    health_timeout_seconds: float = 2.0
    demo_mode: str = "local"
    public_read_only: bool = False
    demo_unlock_code_hash: str | None = None
    daily_openai_usd_cap: float = 2.0
    unlock_session_ttl_minutes: int = 60
    ask_daily_limit: int = 30
    semantic_daily_limit: int = 100
    report_regen_daily_limit: int = 3
    report_regen_per_session_limit: int = 1
    report_node_timeout_seconds: float = 180.0
    report_stale_run_seconds: float = 300.0
    report_max_evidence_per_repo: int = 80
    worker_reaper_interval_seconds: float = 60.0
    demo_allowed_repo_ids: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["oh-my-codex", "superpowers"])
    openai_price_table_json: Annotated[dict[str, object], NoDecode] = Field(default_factory=dict)

    model_config = SettingsConfigDict(
        env_prefix="HARNESSGRAPH_",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            return json.loads(stripped)
        return [origin.strip() for origin in stripped.split(",") if origin.strip()]

    @field_validator("demo_allowed_repo_ids", mode="before")
    @classmethod
    def parse_demo_allowed_repo_ids(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            return json.loads(stripped)
        return [item.strip() for item in stripped.split(",") if item.strip()]

    @field_validator("openai_price_table_json", mode="before")
    @classmethod
    def parse_openai_price_table(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped:
            return {}
        return json.loads(stripped)


@lru_cache
def get_settings() -> Settings:
    return Settings()
