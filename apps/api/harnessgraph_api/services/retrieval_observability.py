from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.db import SearchQueryLog


async def record_retrieval_log(
    session: AsyncSession,
    *,
    query: str,
    mode: str,
    repo_ids: list[str],
    query_type: str,
    retrieval_query: str,
    retrieval_plan: dict[str, Any],
    hit_counts: dict[str, int],
    dedup: dict[str, int],
    overlap: dict[str, int],
    errors: list[str],
    selected_evidence_ids: list[str],
    executed_retrievers: list[str] | None = None,
    extra_observability: dict[str, Any] | None = None,
) -> str:
    planned_retrievers = _selected_retrievers(retrieval_plan)
    actual_retrievers = executed_retrievers or planned_retrievers
    query_id = uuid.uuid4().hex
    filters_json = {
        "schema_version": 1,
        "repo_ids": repo_ids,
        "query_type": query_type,
        "retrieval_query": retrieval_query,
        "output_mode": mode,
        "retrieval_plan": retrieval_plan,
        "selected_retrievers": actual_retrievers,
        "planned_retrievers": planned_retrievers,
        "executed_retrievers": actual_retrievers,
        "skipped_retrievers": [item.get("retriever") for item in retrieval_plan.get("skipped", []) if isinstance(item, dict)],
        "hit_counts": hit_counts,
        "dedup": dedup,
        "semantic_graphrag_overlap": overlap,
        "errors": errors,
        "selected_evidence_ids": selected_evidence_ids[:100],
    }
    if extra_observability:
        filters_json.update(extra_observability)
    session.add(
        SearchQueryLog(
            query_id=query_id,
            query=query,
            mode=mode,
            filters_json=filters_json,
            result_count=dedup.get("after", sum(hit_counts.values())),
        )
    )
    await session.commit()
    return query_id


async def update_retrieval_log_observability(
    session: AsyncSession,
    *,
    query_id: str | None,
    observability: dict[str, Any],
) -> None:
    if not query_id:
        return
    log = await session.get(SearchQueryLog, query_id)
    if log is None:
        return
    filters = dict(log.filters_json or {})
    for key in (
        "answer_synthesis",
        "citation_coverage",
        "relationship_context",
        "relationship_coverage",
        "graphrag_path_diagnostics",
        "invalid_evidence_refs",
    ):
        if key in observability:
            filters[key] = observability[key]
    log.filters_json = filters
    await session.commit()


def retrieval_observability_payload(
    *,
    retrieval_plan: dict[str, Any],
    hit_counts: dict[str, int],
    dedup: dict[str, int],
    overlap: dict[str, int],
    errors: list[str],
    executed_retrievers: list[str] | None = None,
) -> dict[str, Any]:
    planned_retrievers = _selected_retrievers(retrieval_plan)
    actual_retrievers = executed_retrievers or planned_retrievers
    return {
        "selected_retrievers": actual_retrievers,
        "planned_retrievers": planned_retrievers,
        "executed_retrievers": actual_retrievers,
        "skipped_retrievers": [item.get("retriever") for item in retrieval_plan.get("skipped", []) if isinstance(item, dict)],
        "hit_counts": hit_counts,
        "dedup": dedup,
        "semantic_graphrag_overlap": overlap,
        "errors": errors,
    }


def _selected_retrievers(plan: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("primary", "fallback"):
        entries = plan.get(key)
        if not isinstance(entries, list):
            continue
        values.extend(str(item) for item in entries)
    return list(dict.fromkeys(values))
