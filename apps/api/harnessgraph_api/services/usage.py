from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from harnessgraph.db import UsageRecord


@dataclass(frozen=True)
class MeteredCapability:
    name: str
    model: str | None
    estimated_usd_micros: int
    daily_limit: int | None = None
    per_session_limit: int | None = None


def classify_metered_capability(path: str, settings: Settings, request_payload: dict[str, Any] | None = None) -> MeteredCapability | None:
    if path == "/api/ask":
        return MeteredCapability(
            "ask",
            settings.llm_model,
            _estimated_usd_micros(settings, "ask", 0.002),
            settings.ask_daily_limit,
        )
    if path == "/api/search/investigate":
        payload = request_payload or {}
        if payload.get("output_mode") == "answer":
            return MeteredCapability(
                "ask",
                settings.llm_model,
                _estimated_usd_micros(settings, "ask", 0.002),
                settings.ask_daily_limit,
            )
        force_retrievers = payload.get("force_retrievers")
        if isinstance(force_retrievers, list) and force_retrievers and not {
            str(item) for item in force_retrievers
        } & {"semantic", "graphrag"}:
            return None
        return MeteredCapability(
            "semantic",
            settings.openai_embedding_model,
            _estimated_usd_micros(settings, "semantic", 0.0002),
            settings.semantic_daily_limit,
        )
    if path in {"/api/search/semantic", "/api/search/hybrid", "/api/search/graphrag", "/api/rag/retrieve"}:
        return MeteredCapability(
            "semantic",
            settings.openai_embedding_model,
            _estimated_usd_micros(settings, "semantic", 0.0002),
            settings.semantic_daily_limit,
        )
    if path in {"/api/reports/generate", "/api/compare"}:
        model = settings.report_model or settings.llm_model
        routed_models = [
            settings.report_surface_model,
            settings.report_behavior_model,
            settings.report_implication_model,
            settings.report_writer_model,
            settings.report_checker_model,
            settings.report_critic_model,
        ]
        unique_models = sorted({value for value in routed_models if value and value != model})
        if unique_models:
            model = f"{model}+routes:{','.join(unique_models)}"
        return MeteredCapability(
            "report",
            model,
            _estimated_usd_micros(settings, "report", 0.40),
            settings.report_regen_daily_limit,
            settings.report_regen_per_session_limit,
        )
    if path.endswith("/index/qdrant"):
        return MeteredCapability(
            "index_qdrant",
            settings.openai_embedding_model,
            _estimated_usd_micros(settings, "index_qdrant", 0.01),
            settings.semantic_daily_limit,
        )
    return None


async def daily_spend_usd(sessionmaker: async_sessionmaker, day: str | None = None) -> float:
    usage_day = day or today_key()
    async with sessionmaker() as session:
        value = await session.scalar(
            select(func.coalesce(func.sum(UsageRecord.estimated_usd_micros), 0)).where(UsageRecord.usage_day == usage_day)
        )
    return float(value or 0) / 1_000_000


async def daily_count(sessionmaker: async_sessionmaker, capability: str, day: str | None = None) -> int:
    usage_day = day or today_key()
    async with sessionmaker() as session:
        value = await session.scalar(
            select(func.count()).select_from(UsageRecord).where(UsageRecord.usage_day == usage_day, UsageRecord.capability == capability)
        )
    return int(value or 0)


async def session_count(sessionmaker: async_sessionmaker, capability: str, client_hash: str | None, day: str | None = None) -> int:
    if not client_hash:
        return 0
    usage_day = day or today_key()
    async with sessionmaker() as session:
        value = await session.scalar(
            select(func.count())
            .select_from(UsageRecord)
            .where(
                UsageRecord.usage_day == usage_day,
                UsageRecord.capability == capability,
                UsageRecord.client_hash == client_hash,
            )
        )
    return int(value or 0)


async def record_usage(
    *,
    sessionmaker: async_sessionmaker,
    route: str,
    capability: MeteredCapability,
    status_code: int,
    client_hash: str | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    async with sessionmaker() as session:
        session.add(
            UsageRecord(
                usage_id=uuid.uuid4().hex,
                usage_day=today_key(),
                route=route,
                capability=capability.name,
                model=capability.model,
                client_hash=client_hash,
                estimated_usd_micros=capability.estimated_usd_micros,
                status_code=status_code,
                metadata_json=dict(metadata or {}),
            )
        )
        await session.commit()


def today_key() -> str:
    return date.today().isoformat()


def client_hash(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def unlock_code_valid(raw_code: str | None, expected_hash: str | None) -> bool:
    if not expected_hash:
        return False
    return client_hash((raw_code or "").strip()) == expected_hash.lower()


def _usd_micros(value: float) -> int:
    return max(0, int(value * 1_000_000))


def _estimated_usd_micros(settings: Settings, capability: str, default_usd: float) -> int:
    raw_value = settings.openai_price_table_json.get(capability)
    if isinstance(raw_value, (int, float)):
        return _usd_micros(float(raw_value))
    if isinstance(raw_value, str):
        try:
            return _usd_micros(float(raw_value))
        except ValueError:
            return _usd_micros(default_usd)
    return _usd_micros(default_usd)
