from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.schemas.search import ExactSearchHitResponse, GraphSearchHitResponse
from harnessgraph.db import Evidence, Repo
from harnessgraph.exact_search import ExactSearchHit, search_repo_exact
from harnessgraph.neo4j_graph import GraphData

TERM_PATTERN = re.compile(r"[A-Za-z0-9_.:/#-]+")


async def exact_search_repo(
    *,
    session: AsyncSession,
    repo: Repo,
    query: str,
    limit: int,
) -> list[ExactSearchHitResponse]:
    raw_hits = search_repo_exact(repo.repo_id, Path(repo.local_path), query, limit=limit)
    evidence_by_path = await _evidence_by_path(session, repo.repo_id)
    return [_exact_hit_response(hit, evidence_by_path.get(hit.path)) for hit in raw_hits]


def graph_search_hits(*, graph: GraphData, repo_id: str, query: str, limit: int) -> list[GraphSearchHitResponse]:
    terms = _terms(query)
    phrase = query.strip().lower()
    hits: list[GraphSearchHitResponse] = []
    for node in graph.nodes:
        haystack = _node_haystack(node.label, node.type, node.data)
        score = _match_score(haystack, terms, phrase)
        if score <= 0:
            continue
        score = _evidence_adjusted_score(score, node.type, node.data)
        hits.append(
            GraphSearchHitResponse(
                repo_id=repo_id,
                node_id=node.id,
                node_type=node.type,
                label=node.label,
                score=score,
                path=_string_value(node.data.get("path")),
                line_start=_int_value(node.data.get("line_start")),
                line_end=_int_value(node.data.get("line_end")),
                evidence_id=_string_value(node.data.get("evidence_id")),
                evidence_ids=evidence_ids_from_data(node.data),
                source_path=_string_value(node.data.get("path")),
                line_range=(
                    _int_value(node.data.get("line_start")),
                    _int_value(node.data.get("line_end")),
                ),
                rank_reason="Graph node matched query terms in label, type, path, or indexed metadata.",
                data=dict(node.data),
            )
        )
    return sorted(
        hits,
        key=lambda hit: (
            -hit.score,
            0 if hit.evidence_id or _evidence_count(hit.data) else 1,
            _display_rank(hit.data),
            hit.node_type,
            hit.label,
        ),
    )[: max(1, min(limit, 100))]


async def _evidence_by_path(session: AsyncSession, repo_id: str) -> dict[str, list[Evidence]]:
    result = await session.scalars(select(Evidence).where(Evidence.repo_id == repo_id))
    evidence_by_path: dict[str, list[Evidence]] = {}
    for evidence in result:
        evidence_by_path.setdefault(evidence.source_path, []).append(evidence)
    return evidence_by_path


def _exact_hit_response(hit: ExactSearchHit, evidence_records: list[Evidence] | None) -> ExactSearchHitResponse:
    evidence_id = None
    for evidence in evidence_records or []:
        if evidence.start_line is None:
            continue
        end_line = evidence.end_line or evidence.start_line
        if evidence.start_line <= hit.line_start <= end_line:
            evidence_id = evidence.evidence_id
            break
    return ExactSearchHitResponse(
        repo_id=hit.repo_id,
        path=hit.path,
        line_start=hit.line_start,
        line_end=hit.line_end,
        text=hit.text,
        score=hit.score,
        evidence_id=evidence_id,
        evidence_ids=[evidence_id] if evidence_id else [],
        source_path=hit.path,
        line_range=(hit.line_start, hit.line_end),
        rank_reason="Exact lexical match score from local repository text.",
    )


def _terms(query: str) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for match in TERM_PATTERN.findall(query.lower()):
        term = match.strip("-_./:#")
        if len(term) < 2 or term in seen:
            continue
        seen.add(term)
        terms.append(term)
    return terms


def _node_haystack(label: str, node_type: str, data: dict[str, Any]) -> str:
    try:
        data_text = json.dumps(data, sort_keys=True, default=str)
    except TypeError:
        data_text = str(data)
    return f"{node_type} {label} {data_text}".lower()


def _match_score(haystack: str, terms: list[str], phrase: str) -> float:
    score = 0.0
    if phrase and phrase in haystack:
        score += 2.0
    for term in terms:
        if term in haystack:
            score += 1.0
    return score


def _evidence_adjusted_score(score: float, node_type: str, data: dict[str, Any]) -> float:
    evidence_count = _evidence_count(data)
    has_evidence_id = isinstance(data.get("evidence_id"), str) and bool(data.get("evidence_id"))
    if node_type in {"Skill", "Command", "AgentRole", "Hook", "Workflow", "WorkflowStep", "PluginSurface", "Concept", "ChangeEvent"}:
        if has_evidence_id or evidence_count:
            return score + 1.25
        return max(score - 1.0, 0.1)
    if node_type == "Evidence":
        return score + 0.75
    return score


def _evidence_count(data: dict[str, Any]) -> int:
    value = data.get("evidence_count")
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return 0


def evidence_ids_from_data(data: dict[str, Any]) -> list[str]:
    values: list[str] = []
    evidence_id = _string_value(data.get("evidence_id"))
    if evidence_id:
        values.append(evidence_id)
    evidence_ids = data.get("evidence_ids")
    if isinstance(evidence_ids, list):
        values.extend(str(value) for value in evidence_ids if value)
    return list(dict.fromkeys(values))


def _display_rank(data: dict[str, Any]) -> int:
    value = data.get("display_rank")
    if isinstance(value, bool):
        return 100000
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return 100000


def _string_value(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int_value(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None
