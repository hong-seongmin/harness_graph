from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.schemas.system import DependencyHealth, DependencyHealthResponse, HealthResponse, VersionResponse
from harnessgraph import __version__
from harnessgraph.db import AnalysisRun, WorkerHeartbeat
from harnessgraph.neo4j_graph import GraphClient


def build_health_response(settings: Settings) -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.environment,
    )


async def build_dependency_health_response(
    *,
    settings: Settings,
    sessionmaker: async_sessionmaker,
    qdrant_client: QdrantClient,
    neo4j_client: GraphClient,
) -> DependencyHealthResponse:
    checks = {
        "postgres": await _check_postgres(sessionmaker, timeout=settings.health_timeout_seconds),
        "qdrant": await _check_sync("qdrant", qdrant_client.get_collections, timeout=settings.health_timeout_seconds),
        "neo4j": await _check_sync("neo4j", lambda: neo4j_client.run("RETURN 1 AS ok"), timeout=settings.health_timeout_seconds),
        "embedding_provider": DependencyHealth(
            status="ok" if os.environ.get("OPENAI_API_KEY") else "unavailable",
            detail=_embedding_detail(settings),
        ),
        "llm_provider": DependencyHealth(
            status="ok"
            if settings.llm_provider != "openai" or (settings.llm_model and os.environ.get("OPENAI_API_KEY"))
            else "unavailable",
            detail=_llm_detail(settings),
        ),
        "report_agent": _report_agent_health(settings),
        "demo_policy": DependencyHealth(status="ok", detail=_demo_policy_detail(settings)),
    }
    checks["worker"] = await _check_worker_heartbeat(sessionmaker, timeout=settings.health_timeout_seconds)
    status = "ok" if all(check.status == "ok" for check in checks.values()) else "degraded"
    return DependencyHealthResponse(status=status, dependencies=checks)


def _embedding_detail(settings: Settings) -> str:
    if settings.embedding_provider == "openai":
        suffix = f" dimension={settings.embedding_dimension}" if settings.embedding_dimension else " dimension=1536"
        return f"openai:{settings.openai_embedding_model}{suffix}"
    return settings.embedding_provider


def _llm_detail(settings: Settings) -> str:
    if settings.llm_provider == "disabled":
        return "disabled"
    return f"{settings.llm_provider}:{settings.llm_model} classifier={settings.llm_classifier_enabled} polish={settings.llm_polish_enabled}"


def _report_agent_health(settings: Settings) -> DependencyHealth:
    if settings.report_agent_mode == "deepagents":
        model = settings.report_model or settings.llm_model
        if not model:
            return DependencyHealth(status="unavailable", detail="deepagents requires HARNESSGRAPH_REPORT_MODEL or HARNESSGRAPH_LLM_MODEL.")
        if not os.environ.get("OPENAI_API_KEY"):
            return DependencyHealth(status="unavailable", detail="deepagents requires OPENAI_API_KEY.")
        routed = [
            f"surface:{settings.report_surface_model or model}",
            f"behavior:{settings.report_behavior_model or model}",
            f"implication:{settings.report_implication_model or model}",
            f"writer:{settings.report_writer_model or model}",
            f"checker:{settings.report_checker_model or model}",
        ]
        critic = f" critic:{settings.report_critic_model}" if settings.report_critic_model else ""
        return DependencyHealth(status="ok", detail=f"deepagents:{model}{critic} routes({', '.join(routed)})")
    return DependencyHealth(
        status="ok",
        detail=(
            settings.report_agent_mode
            if settings.report_agent_mode != "deterministic"
            else "deterministic fallback; set HARNESSGRAPH_REPORT_AGENT_MODE=deepagents and HARNESSGRAPH_REPORT_MODEL for LLM reports."
        ),
    )


def _demo_policy_detail(settings: Settings) -> str:
    if settings.demo_mode.lower() == "public" or settings.public_read_only:
        return (
            f"public read-only demo mode; daily_ai_cap=${settings.daily_openai_usd_cap:.2f}; "
            "unlock code required for AI/write actions"
        )
    return "local development mode; write endpoints are available on the trusted local network"


def build_version_response() -> VersionResponse:
    return VersionResponse(name="harnessgraph", version=__version__)


async def _check_postgres(sessionmaker: async_sessionmaker, *, timeout: float) -> DependencyHealth:
    async def query() -> None:
        async with sessionmaker() as session:
            await session.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(query(), timeout=timeout)
    except Exception as exc:
        return DependencyHealth(status="unavailable", detail=_failure_detail("postgres", exc))
    return DependencyHealth(status="ok")


async def _check_worker_heartbeat(sessionmaker: async_sessionmaker, *, timeout: float) -> DependencyHealth:
    async def query() -> tuple[WorkerHeartbeat | None, bool]:
        async with sessionmaker() as session:
            heartbeat_result = await session.scalars(
                select(WorkerHeartbeat).order_by(desc(WorkerHeartbeat.last_seen_at)).limit(1)
            )
            active_result = await session.scalars(
                select(AnalysisRun.run_id)
                .where(AnalysisRun.status.in_(["queued", "running"]))
                .limit(1)
            )
            return heartbeat_result.first(), active_result.first() is not None

    try:
        latest, has_active_run = await asyncio.wait_for(query(), timeout=timeout)
    except Exception as exc:
        return DependencyHealth(status="unknown", detail=_failure_detail("worker heartbeat", exc))

    if latest is None:
        detail = "No worker heartbeat recorded yet."
        if has_active_run:
            detail = "No worker heartbeat recorded while queued or running jobs exist."
        else:
            detail += " Read-only demo views still work; start `harnessgraph worker run` to process jobs."
        return DependencyHealth(status="unknown", detail=detail)

    now = datetime.now(UTC)
    last_seen_at = latest.last_seen_at
    if last_seen_at.tzinfo is None:
        last_seen_at = last_seen_at.replace(tzinfo=UTC)
    age_seconds = max(0, int((now - last_seen_at).total_seconds()))
    age_label = _humanize_age(age_seconds)
    if age_seconds <= 300:
        return DependencyHealth(status="ok", detail=f"Worker heartbeat {age_label} ago.")
    severity = "stale" if has_active_run else "unknown"
    suffix = " Queued or running jobs may not be processed." if has_active_run else " No active jobs are waiting."
    return DependencyHealth(status=severity, detail=f"Worker heartbeat {age_label} ago.{suffix}")


async def _check_sync(name: str, check: Callable[[], Any], *, timeout: float) -> DependencyHealth:
    try:
        await asyncio.wait_for(asyncio.to_thread(check), timeout=timeout)
    except Exception as exc:
        return DependencyHealth(status="unavailable", detail=_failure_detail(name, exc))
    return DependencyHealth(status="ok")


def _failure_detail(name: str, exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return f"{name} health check timed out."
    message = str(exc).strip()
    if not message:
        return f"{name} health check failed with {exc.__class__.__name__}."
    return f"{name} health check failed: {message}"


def _humanize_age(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        minutes = seconds // 60
        return f"{minutes}m"
    if seconds < 86400:
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    return f"{days}d {hours}h" if hours else f"{days}d"
