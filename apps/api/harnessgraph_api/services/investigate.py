from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.schemas.qdrant import SemanticSearchHit
from apps.api.harnessgraph_api.schemas.rag import GraphRagPath
from apps.api.harnessgraph_api.schemas.search import ExactSearchHitResponse, GraphSearchHitResponse
from apps.api.harnessgraph_api.services.neo4j import repo_graph
from apps.api.harnessgraph_api.services.qdrant import search_repo
from apps.api.harnessgraph_api.services.rag import retrieve_graph_rag
from apps.api.harnessgraph_api.services.retrieval_observability import (
    record_retrieval_log,
    retrieval_observability_payload,
)
from apps.api.harnessgraph_api.services.search import exact_search_repo, graph_search_hits
from harnessgraph.db import Repo
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError
from harnessgraph.qdrant_index import QdrantCollectionMissingError, QdrantUnavailableError
from harnessgraph.retrieval_planner import (
    build_retrieval_plan,
    classify_query_rule,
    retrieval_query,
    selected_retrievers,
)
from harnessgraph.workflows.qa_graph import _deterministic_answer_payload, _evidence_ids, _verify_claims


@dataclass
class AdaptiveRetrievalResult:
    repo_id: str
    query: str
    query_type: str
    retrieval_query: str
    retrieval_plan: dict[str, Any]
    exact_hits: list[ExactSearchHitResponse]
    semantic_hits: list[SemanticSearchHit]
    graph_hits: list[GraphSearchHitResponse]
    graph_paths: list[GraphRagPath]
    evidence_ids: list[str]
    errors: list[str]
    observability: dict[str, Any]
    evidence_items: list[dict[str, Any]]
    query_log_id: str | None = None


class _AnswerSegmentModel(BaseModel):
    text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class _AnswerPayloadModel(BaseModel):
    answer: str = Field(min_length=1)
    answer_segments: list[_AnswerSegmentModel] = Field(default_factory=list)
    claims: list[_AnswerSegmentModel] = Field(default_factory=list)
    key_findings: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "medium"
    gaps: list[str] = Field(default_factory=list)


async def run_adaptive_retrieval(
    *,
    session: AsyncSession,
    repo: Repo,
    query: str,
    output_mode: str,
    limit: int,
    qdrant_client: QdrantClient,
    embedding_provider: EmbeddingProvider | None,
    neo4j_client: GraphClient,
    settings: Settings,
    force_retrievers: list[str] | None = None,
    record_log: bool = True,
) -> AdaptiveRetrievalResult:
    classification = classify_query_rule(query)
    planned_query = retrieval_query(query, [repo.repo_id])
    plan = build_retrieval_plan(
        str(classification["question_type"]),
        str(classification["classifier"]),
        query=query,
        allow_graphrag=True,
    )
    planned_retrievers = selected_retrievers(plan)
    retrievers = list(planned_retrievers)
    if force_retrievers:
        retrievers = list(dict.fromkeys(str(item) for item in force_retrievers))
        plan = {**plan, "primary": retrievers, "fallback": []}
        planned_retrievers = list(retrievers)
    if "graphrag" in retrievers and "semantic" in retrievers and "semantic" not in (force_retrievers or []):
        retrievers = [item for item in retrievers if item != "semantic"]

    exact_hits: list[ExactSearchHitResponse] = []
    semantic_hits: list[SemanticSearchHit] = []
    graph_hits: list[GraphSearchHitResponse] = []
    graph_paths: list[GraphRagPath] = []
    errors: list[str] = []

    if "exact" in retrievers:
        try:
            exact_hits = await exact_search_repo(session=session, repo=repo, query=planned_query, limit=limit)
        except FileNotFoundError as exc:
            errors.append(f"exact:{exc}")

    if "semantic" in retrievers:
        if embedding_provider is None:
            errors.append("semantic:OpenAI embeddings are not configured for this runtime.")
        else:
            try:
                semantic_results = search_repo(
                    client=qdrant_client,
                    embedding_provider=embedding_provider,
                    repo_id=repo.repo_id,
                    query=planned_query,
                    mode="hybrid",
                    limit=min(limit, 50),
                    collection_prefix=settings.qdrant_collection_prefix,
                )
                semantic_hits = [semantic_hit_from_payload(result.score, result.payload) for result in semantic_results]
            except QdrantCollectionMissingError as exc:
                errors.append(f"semantic_index_missing:{exc.collection_name}")
            except QdrantUnavailableError as exc:
                errors.append(f"semantic:{exc}")

    if "graph" in retrievers or "operation" in retrievers:
        try:
            graph = repo_graph(client=neo4j_client, repo_id=repo.repo_id)
            graph_hits = graph_search_hits(graph=graph, repo_id=repo.repo_id, query=planned_query, limit=limit)
        except Neo4jUnavailableError as exc:
            errors.append(f"graph:{exc}")

    if "graphrag" in retrievers:
        if embedding_provider is None:
            errors.append("graphrag:OpenAI embeddings are not configured for this runtime.")
        else:
            rag_semantic_hits, rag_paths, rag_errors = retrieve_graph_rag(
                qdrant_client=qdrant_client,
                embedding_provider=embedding_provider,
                neo4j_client=neo4j_client,
                repo_id=repo.repo_id,
                query=planned_query,
                collection_prefix=settings.qdrant_collection_prefix,
                semantic_mode="hybrid",
                limit=min(limit, 12),
                entity_type=None,
                chunk_type=None,
                path_limit=30,
            )
            semantic_hits = [*semantic_hits, *rag_semantic_hits]
            graph_paths = rag_paths
            errors.extend(rag_errors)

    evidence_ids = search_evidence_ids(exact_hits, semantic_hits, graph_hits, graph_paths)
    hit_counts = {
        "exact": len(exact_hits),
        "semantic": len(semantic_hits),
        "graph": len(graph_hits),
        "graphrag_path": len(graph_paths),
    }
    dedup = {"before": sum(hit_counts.values()), "after": len(evidence_ids)}
    overlap = semantic_graphrag_overlap(semantic_hits, graph_paths)
    observability = retrieval_observability_payload(
        retrieval_plan=plan,
        hit_counts=hit_counts,
        dedup=dedup,
        overlap=overlap,
        errors=errors,
        executed_retrievers=retrievers,
    )
    observability["planned_retrievers"] = planned_retrievers
    observability["graphrag_path_diagnostics"] = graph_path_diagnostics(graph_paths)
    if record_log:
        query_log_id = await record_retrieval_log(
            session,
            query=query,
            mode=output_mode,
            repo_ids=[repo.repo_id],
            query_type=str(plan.get("question_type") or "general"),
            retrieval_query=planned_query,
            retrieval_plan=plan,
            hit_counts=hit_counts,
            dedup=dedup,
            overlap=overlap,
            errors=errors,
            selected_evidence_ids=evidence_ids,
            executed_retrievers=retrievers,
            extra_observability={"graphrag_path_diagnostics": observability["graphrag_path_diagnostics"]},
        )
    else:
        query_log_id = None
    evidence_items = evidence_items_from_retrieval(exact_hits, semantic_hits, graph_hits, graph_paths, repo_id=repo.repo_id)
    return AdaptiveRetrievalResult(
        repo_id=repo.repo_id,
        query=query,
        query_type=str(plan.get("question_type") or "general"),
        retrieval_query=planned_query,
        retrieval_plan=plan,
        exact_hits=exact_hits,
        semantic_hits=semantic_hits,
        graph_hits=graph_hits,
        graph_paths=graph_paths,
        evidence_ids=evidence_ids,
        errors=errors,
        observability=observability,
        evidence_items=evidence_items,
        query_log_id=query_log_id,
    )


async def synthesize_adaptive_answer(
    *,
    retrieval: AdaptiveRetrievalResult,
    settings: Settings,
    run_id: str | None = None,
) -> dict[str, Any]:
    context = {"question_type": retrieval.query_type, "retrieval_plan": retrieval.retrieval_plan}
    relationship_context = _ensure_relationship_context(retrieval)
    answer_evidence = answer_evidence_items(retrieval)
    llm_enabled = _llm_answer_enabled(settings)
    if llm_enabled:
        llm_payload, synthesis_observability = await _llm_answer_payload(retrieval, settings, answer_evidence)
    else:
        llm_payload = None
        synthesis_observability = {
            "llm_used": False,
            "fallback_reason": "llm_disabled",
            "evidence_order_strategy": _answer_evidence_order_strategy(retrieval.query_type),
        }
    payload = llm_payload or _deterministic_answer_payload(retrieval.query, answer_evidence, retrieval.errors, context)
    if llm_payload is not None:
        synthesis_observability["llm_used"] = True
        synthesis_observability["fallback_reason"] = None
        extra_observability = llm_payload.pop("_synthesis_observability", None)
        if isinstance(extra_observability, dict):
            synthesis_observability.update(extra_observability)
    retrieval.observability["answer_synthesis"] = synthesis_observability
    response_evidence = payload.pop("_response_evidence", retrieval.evidence_items)
    coverage_before = _answer_citation_coverage(payload, response_evidence, retrieval.query_type)
    if coverage_before["needs_repair"]:
        payload = _repair_definition_citation_coverage(payload, retrieval, response_evidence)
        synthesis_observability.update(
            {
                "citation_repair_used": True,
                "citation_coverage_before_verification": coverage_before,
                "coverage_repair_reason": "definition_answer_cited_too_few_evidence_records",
            }
        )
    else:
        synthesis_observability["citation_repair_used"] = False
    payload, citation_order_normalized = _normalize_payload_evidence_order(payload, response_evidence)
    relationship_coverage_before = _relationship_citation_coverage(payload, response_evidence, relationship_context)
    if relationship_coverage_before.get("needs_repair"):
        payload = _repair_relationship_citation_coverage(
            payload,
            retrieval,
            response_evidence,
            relationship_context,
            relationship_coverage_before,
        )
        payload, relationship_order_normalized = _normalize_payload_evidence_order(payload, response_evidence)
        synthesis_observability.update(
            {
                "relationship_repair_used": True,
                "relationship_coverage_before_verification": relationship_coverage_before,
                "relationship_citation_order_normalized": relationship_order_normalized,
            }
        )
    else:
        synthesis_observability["relationship_repair_used"] = False
    coverage_after_initial_repair = _answer_citation_coverage(payload, response_evidence, retrieval.query_type)
    claim_coverage = _claim_citation_coverage(payload, response_evidence, retrieval.query_type)
    synthesis_observability["citation_order_normalized"] = citation_order_normalized
    if coverage_before["needs_repair"]:
        synthesis_observability["citation_coverage_after_initial_repair"] = coverage_after_initial_repair
    synthesis_observability["claim_citation_coverage"] = claim_coverage
    invalid_citations = _invalid_evidence_refs(payload, response_evidence)
    retrieval.observability["answer_synthesis"] = synthesis_observability
    retrieval.observability["invalid_evidence_refs"] = invalid_citations
    checked_claims = _verify_claims([item for item in payload.get("claims", []) if isinstance(item, dict)], response_evidence)
    supported_claims = [item for item in checked_claims if item.get("supported")]
    unsupported_claims = [str(item["text"]) for item in checked_claims if not item.get("supported")]
    checked_segments = _verify_claims(_answer_segment_candidates(payload, supported_claims, response_evidence), response_evidence)
    supported_segments = [
        {"text": str(item["text"]), "evidence_ids": [str(evidence_id) for evidence_id in item.get("evidence_ids", [])]}
        for item in checked_segments
        if item.get("supported") and str(item.get("text") or "").strip()
    ]
    if not supported_segments and supported_claims:
        supported_segments = [
            {"text": str(item.get("text") or ""), "evidence_ids": [str(evidence_id) for evidence_id in item.get("evidence_ids", [])]}
            for item in supported_claims
            if str(item.get("text") or "").strip()
        ]
    pre_final_coverage = _answer_citation_coverage({"answer_segments": supported_segments}, response_evidence, retrieval.query_type)
    repaired_segments, final_repair_used = _repair_rendered_definition_segments_after_verification(
        supported_segments,
        retrieval,
        response_evidence,
    )
    if final_repair_used:
        checked_repaired_segments = _verify_claims(repaired_segments, response_evidence)
        repaired_supported_segments = [
            {"text": str(item["text"]), "evidence_ids": [str(evidence_id) for evidence_id in item.get("evidence_ids", [])]}
            for item in checked_repaired_segments
            if item.get("supported") and str(item.get("text") or "").strip()
        ]
        repaired_coverage = _answer_citation_coverage(
            {"answer_segments": repaired_supported_segments},
            response_evidence,
            retrieval.query_type,
        )
        if repaired_coverage["cited"] > pre_final_coverage["cited"]:
            supported_segments = repaired_supported_segments
            pre_final_coverage = repaired_coverage
    final_coverage = _answer_citation_coverage({"answer_segments": supported_segments}, response_evidence, retrieval.query_type)
    relationship_final_coverage = _relationship_citation_coverage(
        {"answer_segments": supported_segments, "gaps": payload.get("gaps", [])},
        response_evidence,
        relationship_context,
    )
    synthesis_observability["citation_coverage_final"] = final_coverage
    if relationship_context.get("enabled"):
        synthesis_observability["relationship_coverage_final"] = relationship_final_coverage
    synthesis_observability["final_citation_repair_used"] = final_repair_used
    initial_rendered_ids = set(coverage_after_initial_repair["cited_evidence_ids"])
    final_rendered_ids = set(final_coverage["cited_evidence_ids"])
    synthesis_observability["verification_dropped_evidence_ids"] = sorted(initial_rendered_ids - final_rendered_ids)
    retrieval.observability["answer_synthesis"] = synthesis_observability
    retrieval.observability["citation_coverage"] = final_coverage
    if relationship_context.get("enabled"):
        retrieval.observability["relationship_coverage"] = relationship_final_coverage
    gaps = [str(item) for item in payload.get("gaps", []) if isinstance(item, str)]
    gaps.extend(f"Invalid citation omitted: {evidence_id}" for evidence_id in invalid_citations)
    gaps.extend(f"Unsupported claim omitted: {claim}" for claim in unsupported_claims)
    gaps.extend(f"Unsupported answer segment omitted: {item['text']}" for item in checked_segments if not item.get("supported"))
    gaps.extend(f"Required definition evidence not cited by final answer: {evidence_id}" for evidence_id in final_coverage["missing_required_evidence_ids"])
    if relationship_context.get("enabled") and relationship_final_coverage.get("needs_repair"):
        gaps.append(
            "Relationship answer is partial: "
            + ", ".join(str(item) for item in relationship_final_coverage.get("missing_requirements", []))
        )
    return {
        "run_id": run_id,
        "question": retrieval.query,
        "repo_ids": [retrieval.repo_id],
        "question_type": retrieval.query_type,
        "retrieval_plan": retrieval.retrieval_plan,
        "answer": str(payload.get("answer") or ""),
        "answer_segments": supported_segments,
        "answer_blocks": [item for item in payload.get("answer_blocks", []) if isinstance(item, dict)],
        "claims": supported_claims,
        "key_findings": [str(item) for item in payload.get("key_findings", []) if isinstance(item, str)],
        "graph_paths": _graph_path_summaries(retrieval.graph_paths),
        "confidence": str(payload.get("confidence") or "low"),
        "gaps": gaps,
        "evidence": response_evidence,
        "retrieval_errors": retrieval.errors,
        "unsupported_claims": unsupported_claims,
    }


MIN_DEFINITION_CITATIONS = 3
MAX_DEFINITION_EXACT_CITATIONS = 8


def _answer_citation_coverage(payload: dict[str, Any], evidence: list[dict[str, Any]], query_type: str) -> dict[str, Any]:
    available_ids = _unique_evidence_ids(evidence)
    cited_ids = _payload_cited_evidence_ids(payload, set(available_ids), collections=("answer_segments",))
    required_ids, required_reason = _required_answer_evidence_ids(evidence, query_type)
    missing_required_ids = [evidence_id for evidence_id in required_ids if evidence_id not in cited_ids]
    return {
        "available": len(available_ids),
        "cited": len(cited_ids),
        "required": len(required_ids),
        "required_reason": required_reason,
        "required_evidence_ids": required_ids,
        "missing_required_evidence_ids": missing_required_ids,
        "cited_evidence_ids": cited_ids,
        "needs_repair": bool(missing_required_ids),
    }


def _claim_citation_coverage(payload: dict[str, Any], evidence: list[dict[str, Any]], query_type: str) -> dict[str, Any]:
    available_ids = _unique_evidence_ids(evidence)
    cited_ids = _payload_cited_evidence_ids(payload, set(available_ids), collections=("claims",))
    required_ids, required_reason = _required_answer_evidence_ids(evidence, query_type)
    missing_required_ids = [evidence_id for evidence_id in required_ids if evidence_id not in cited_ids]
    return {
        "available": len(available_ids),
        "cited": len(cited_ids),
        "required": len(required_ids),
        "required_reason": required_reason,
        "required_evidence_ids": required_ids,
        "missing_required_evidence_ids": missing_required_ids,
        "cited_evidence_ids": cited_ids,
        "needs_repair": bool(missing_required_ids),
    }


def _repair_definition_citation_coverage(
    payload: dict[str, Any], retrieval: AdaptiveRetrievalResult, evidence: list[dict[str, Any]]
) -> dict[str, Any]:
    evidence_ids, _reason = _required_answer_evidence_ids(evidence, retrieval.query_type)
    if len(evidence_ids) < MIN_DEFINITION_CITATIONS:
        return payload
    answer = str(payload.get("answer") or "").strip() or (
        f"{retrieval.retrieval_query} is represented by the retrieved evidence as a delegated harness concept "
        "that appears across multiple source surfaces."
    )
    repaired = dict(payload)
    repaired["answer"] = answer
    repaired["answer_segments"] = _append_missing_definition_citations(payload.get("answer_segments"), answer, evidence_ids)
    repaired["claims"] = _append_missing_definition_citations(payload.get("claims"), answer, evidence_ids)
    repaired.setdefault("key_findings", [])
    repaired.setdefault("confidence", "medium")
    repaired.setdefault("gaps", [])
    return repaired


def _repair_rendered_definition_segments_after_verification(
    segments: list[dict[str, Any]],
    retrieval: AdaptiveRetrievalResult,
    evidence: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    required_ids, _reason = _required_answer_evidence_ids(evidence, retrieval.query_type)
    if len(required_ids) < MIN_DEFINITION_CITATIONS:
        return segments, False
    current_coverage = _answer_citation_coverage({"answer_segments": segments}, evidence, retrieval.query_type)
    missing_ids = [evidence_id for evidence_id in required_ids if evidence_id not in current_coverage["cited_evidence_ids"]]
    if not missing_ids:
        return segments, False
    evidence_by_id = {str(item.get("evidence_id")): item for item in evidence if item.get("evidence_id")}
    repaired = [dict(segment) for segment in segments]
    for chunk in _chunks(missing_ids, 4):
        items = [evidence_by_id[evidence_id] for evidence_id in chunk if evidence_id in evidence_by_id]
        if not items:
            continue
        repaired.append(
            {
                "text": _definition_repair_segment_text(retrieval.retrieval_query, items),
                "evidence_ids": [str(item["evidence_id"]) for item in items if item.get("evidence_id")],
            }
        )
    return repaired, len(repaired) > len(segments)


def _ensure_relationship_context(retrieval: AdaptiveRetrievalResult) -> dict[str, Any]:
    existing = retrieval.observability.get("relationship_context")
    if isinstance(existing, dict):
        return existing
    context = _build_relationship_context(retrieval)
    if context.get("enabled"):
        retrieval.observability["relationship_context"] = context
    return context


def _build_relationship_context(retrieval: AdaptiveRetrievalResult) -> dict[str, Any]:
    if retrieval.query_type != "operation_flow":
        return {"enabled": False, "reason": "not_operation_flow"}
    anchors = _relationship_anchor_terms(retrieval.query)
    if len(anchors) < 2:
        return {"enabled": False, "reason": "fewer_than_two_anchors", "anchor_terms": anchors}
    anchors = anchors[:2]
    anchor_paths = {anchor: _paths_for_anchor(retrieval.graph_paths, anchor) for anchor in anchors}
    connecting_paths = [
        path for path in retrieval.graph_paths if all(_path_contains_anchor(path, anchor) for anchor in anchors)
    ]
    anchor_items = {anchor: _items_for_anchor(retrieval.evidence_items, anchor) for anchor in anchors}
    shared_nodes = _shared_relationship_nodes(anchor_paths, anchors)
    context = {
        "enabled": True,
        "anchor_terms": anchors,
        "anchors": [
            {
                "term": anchor,
                "matched_evidence_ids": _unique(
                    [
                        evidence_id
                        for item in anchor_items.get(anchor, [])[:8]
                        for evidence_id in _item_evidence_ids(item)
                    ]
                ),
                "item_count": len(anchor_items.get(anchor, [])),
                "path_count": len(anchor_paths.get(anchor, [])),
            }
            for anchor in anchors
        ],
        "anchor_a_paths": [_graph_path_summary_payload(path) for path in anchor_paths.get(anchors[0], [])[:5]],
        "anchor_b_paths": [_graph_path_summary_payload(path) for path in anchor_paths.get(anchors[1], [])[:5]],
        "connecting_paths": [_graph_path_summary_payload(path) for path in connecting_paths[:5]],
        "shared_nodes": shared_nodes[:12],
        "no_direct_path_reason": None
        if connecting_paths
        else f"No retrieved graph path contained both `{anchors[0]}` and `{anchors[1]}`.",
    }
    return context


def _relationship_anchor_terms(query: str) -> list[str]:
    terms = [
        token
        for token in _simple_terms(query)
        if len(token) >= 3 and token not in _QUERY_STOPWORDS
    ]
    return _unique(terms)


def _paths_for_anchor(paths: list[GraphRagPath], anchor: str) -> list[GraphRagPath]:
    return [path for path in paths if _path_contains_anchor(path, anchor)]


def _path_contains_anchor(path: GraphRagPath, anchor: str) -> bool:
    anchor = anchor.lower()
    text_parts = [path.id, path.seed_id, path.explanation]
    for node in path.nodes:
        text_parts.extend([node.id, node.type, node.label, node.path or ""])
    for edge in path.edges:
        text_parts.extend([edge.id, edge.source, edge.target, edge.type])
    return anchor in " ".join(str(part or "") for part in text_parts).lower()


def _items_for_anchor(items: list[dict[str, Any]], anchor: str) -> list[dict[str, Any]]:
    return [item for item in items if _item_contains_anchor(item, anchor)]


def _item_contains_anchor(item: dict[str, Any], anchor: str) -> bool:
    return anchor.lower() in " ".join(_item_search_text_parts(item)).lower()


def _shared_relationship_nodes(anchor_paths: dict[str, list[GraphRagPath]], anchors: list[str]) -> list[str]:
    if len(anchors) < 2:
        return []
    node_sets: list[set[str]] = []
    for anchor in anchors[:2]:
        labels: set[str] = set()
        for path in anchor_paths.get(anchor, []):
            for node in path.nodes:
                label = str(node.label or node.id or "").strip()
                if label and anchor not in label.lower():
                    labels.add(label)
        node_sets.append(labels)
    if len(node_sets) < 2:
        return []
    return sorted(node_sets[0] & node_sets[1])


def _graph_path_summary_payload(path: GraphRagPath) -> dict[str, Any]:
    return {
        "path_id": path.id,
        "seed_id": path.seed_id,
        "node_labels": [str(node.label or node.id) for node in path.nodes[:8]],
        "edge_types": [str(edge.type) for edge in path.edges[:8]],
        "evidence_ids": [str(evidence_id) for evidence_id in path.evidence_ids[:8]],
        "explanation": path.explanation,
    }


def _relationship_citation_coverage(
    payload: dict[str, Any],
    evidence: list[dict[str, Any]],
    relationship_context: dict[str, Any],
) -> dict[str, Any]:
    if not relationship_context.get("enabled"):
        return {"enabled": False, "needs_repair": False}
    anchors = [str(anchor) for anchor in relationship_context.get("anchor_terms", []) if anchor]
    available_ids = _unique_evidence_ids(evidence)
    cited_ids = _payload_cited_evidence_ids(payload, set(available_ids), collections=("answer_segments", "claims"))
    answer_text = _payload_answer_text(payload)
    anchor_evidence: dict[str, list[str]] = {}
    cited_anchor_evidence: dict[str, list[str]] = {}
    missing_anchor_mentions: list[str] = []
    missing_anchor_citations: list[str] = []
    for anchor in anchors:
        ids = _unique(
            [
                evidence_id
                for item in evidence
                if _item_contains_anchor(item, anchor)
                for evidence_id in _item_evidence_ids(item)
            ]
        )
        cited_for_anchor = [evidence_id for evidence_id in ids if evidence_id in cited_ids]
        anchor_evidence[anchor] = ids
        cited_anchor_evidence[anchor] = cited_for_anchor
        if anchor.lower() not in answer_text:
            missing_anchor_mentions.append(anchor)
        if ids and not cited_for_anchor:
            missing_anchor_citations.append(anchor)
    connecting_ids = _unique(
        [
            evidence_id
            for path in relationship_context.get("connecting_paths", [])
            if isinstance(path, dict)
            for evidence_id in path.get("evidence_ids", [])
            if isinstance(evidence_id, str)
        ]
    )
    cited_connecting_ids = [evidence_id for evidence_id in connecting_ids if evidence_id in cited_ids]
    no_direct_reason = str(relationship_context.get("no_direct_path_reason") or "").strip()
    no_direct_path_required = bool(no_direct_reason and not connecting_ids)
    no_direct_path_stated = not no_direct_path_required or any(
        phrase in answer_text
        for phrase in ("no direct", "not expose a direct", "not show a direct", "direct path")
    ) or "no retrieved graph path" in answer_text or "contained both" in answer_text
    missing_requirements: list[str] = []
    missing_requirements.extend(f"missing anchor mention: {anchor}" for anchor in missing_anchor_mentions)
    missing_requirements.extend(f"missing anchor citation: {anchor}" for anchor in missing_anchor_citations)
    if connecting_ids and not cited_connecting_ids:
        missing_requirements.append("missing connecting path citation")
    if no_direct_path_required and not no_direct_path_stated:
        missing_requirements.append("missing no-direct-path statement")
    return {
        "enabled": True,
        "required_reason": "operation_relationship_anchors",
        "anchors": anchors,
        "available": len(available_ids),
        "cited": len(cited_ids),
        "cited_evidence_ids": cited_ids,
        "anchor_evidence_ids": anchor_evidence,
        "cited_anchor_evidence_ids": cited_anchor_evidence,
        "missing_anchor_mentions": missing_anchor_mentions,
        "missing_anchor_citations": missing_anchor_citations,
        "connecting_evidence_ids": connecting_ids,
        "cited_connecting_evidence_ids": cited_connecting_ids,
        "no_direct_path_required": no_direct_path_required,
        "no_direct_path_stated": no_direct_path_stated,
        "missing_requirements": missing_requirements,
        "needs_repair": bool(missing_requirements),
    }


def _payload_answer_text(payload: dict[str, Any]) -> str:
    parts = [str(payload.get("answer") or "")]
    for collection in ("answer_segments", "claims"):
        for item in payload.get(collection, []) if isinstance(payload.get(collection), list) else []:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
    for gap in payload.get("gaps", []) if isinstance(payload.get("gaps"), list) else []:
        parts.append(str(gap))
    return " ".join(parts).lower()


def _repair_relationship_citation_coverage(
    payload: dict[str, Any],
    retrieval: AdaptiveRetrievalResult,
    evidence: list[dict[str, Any]],
    relationship_context: dict[str, Any],
    coverage: dict[str, Any],
) -> dict[str, Any]:
    repaired = dict(payload)
    segments = _segment_dicts(repaired.get("answer_segments"))
    claims = _segment_dicts(repaired.get("claims"))
    evidence_by_id = {str(item.get("evidence_id")): item for item in evidence if item.get("evidence_id")}
    missing_anchor_ids: list[str] = []
    missing_anchor_terms = _unique(
        [str(anchor) for anchor in coverage.get("missing_anchor_mentions", []) + coverage.get("missing_anchor_citations", [])]
    )
    repair_anchor_terms = [str(anchor) for anchor in relationship_context.get("anchor_terms", [])] if missing_anchor_terms else []
    for anchor in repair_anchor_terms:
        preferred_id = _preferred_anchor_evidence_id(evidence, relationship_context, anchor)
        if preferred_id and preferred_id in evidence_by_id:
            missing_anchor_ids.append(preferred_id)
    missing_anchor_ids = _unique(missing_anchor_ids)
    if missing_anchor_ids:
        items = [evidence_by_id[evidence_id] for evidence_id in missing_anchor_ids if evidence_id in evidence_by_id]
        segment = {
            "text": _relationship_anchor_repair_segment_text(relationship_context, items),
            "evidence_ids": missing_anchor_ids,
        }
        segments.append(segment)
        claims.append(segment)
    connecting_ids = [
        evidence_id
        for evidence_id in coverage.get("connecting_evidence_ids", [])
        if evidence_id in evidence_by_id and evidence_id not in coverage.get("cited_connecting_evidence_ids", [])
    ]
    if connecting_ids:
        items = [evidence_by_id[evidence_id] for evidence_id in connecting_ids[:3] if evidence_id in evidence_by_id]
        segment = {
            "text": _relationship_connecting_segment_text(relationship_context, items),
            "evidence_ids": [str(item["evidence_id"]) for item in items if item.get("evidence_id")],
        }
        if segment["evidence_ids"]:
            segments.append(segment)
            claims.append(segment)
    gaps = [str(item) for item in repaired.get("gaps", []) if isinstance(item, str)]
    if coverage.get("no_direct_path_required") and not coverage.get("no_direct_path_stated"):
        reason = str(relationship_context.get("no_direct_path_reason") or "No direct relationship path was found.")
        gaps.append(reason)
    repaired["answer_segments"] = segments
    repaired["claims"] = claims
    repaired["gaps"] = _unique(gaps)
    if segments:
        repaired["answer"] = " ".join(str(segment.get("text") or "").strip() for segment in segments if segment.get("text")).strip()
    repaired.setdefault("key_findings", [])
    repaired.setdefault("confidence", "medium")
    return repaired


def _segment_dicts(value: object) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return segments
    for item in value:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if text:
            segments.append({"text": text, "evidence_ids": _evidence_id_strings(item.get("evidence_ids"))})
    return segments


def _preferred_anchor_evidence_id(
    evidence: list[dict[str, Any]],
    relationship_context: dict[str, Any],
    anchor: str,
) -> str | None:
    anchors = [str(value) for value in relationship_context.get("anchor_terms", []) if value]
    source_priority = {"exact": 0, "graph": 1, "operation": 2, "semantic": 3, "graphrag": 4}
    candidates = [item for item in evidence if _item_contains_anchor(item, anchor) and _item_evidence_ids(item)]
    if not candidates:
        return None
    candidates.sort(
        key=lambda item: (
            all(_item_contains_anchor(item, other) for other in anchors if other != anchor),
            source_priority.get(str(item.get("source") or ""), 99),
            -float(item.get("score") or 0.0),
        )
    )
    ids = _item_evidence_ids(candidates[0])
    return ids[0] if ids else None


def _relationship_anchor_repair_segment_text(relationship_context: dict[str, Any], items: list[dict[str, Any]]) -> str:
    anchors = [str(anchor) for anchor in relationship_context.get("anchor_terms", [])[:2]]
    labels = [
        f"{item.get('label') or item.get('path') or 'retrieved evidence'}"
        + (f" at {item.get('path')}" if item.get("path") else "")
        for item in items
    ]
    label_text = "; ".join(_unique(labels)[:4])
    if len(anchors) >= 2:
        return (
            f"`{anchors[0]}` and `{anchors[1]}` are both covered by retrieved operation evidence: "
            f"{label_text}."
        )
    return f"The retrieved relationship evidence includes {label_text} as anchor records for this operation-flow answer."


def _relationship_connecting_segment_text(relationship_context: dict[str, Any], items: list[dict[str, Any]]) -> str:
    anchors = [str(anchor) for anchor in relationship_context.get("anchor_terms", [])[:2]]
    labels = [str(item.get("label") or item.get("preview") or item.get("path") or "graph path") for item in items]
    label_text = "; ".join(_unique(labels)[:3])
    if len(anchors) >= 2:
        return (
            f"The retrieved graph path evidence links `{anchors[0]}` and `{anchors[1]}` through the operation graph: "
            f"{label_text}."
        )
    return f"The retrieved graph path evidence links the requested operation anchors: {label_text}."


def _definition_repair_segment_text(retrieval_query: str, evidence_items: list[dict[str, Any]]) -> str:
    paths = [str(item.get("path") or item.get("label") or "").split(":")[0] for item in evidence_items]
    paths = [path for path in _unique(paths) if path]
    roles = [_definition_role_name(path) for path in paths]
    roles = [role for role in _unique(roles) if role]
    path_text = ", ".join(paths[:4])
    role_text = ", ".join(roles[:4]) if roles else "delegated specialist"
    return (
        f"Additional exact sources at {path_text} show the same {retrieval_query} delegation pattern: "
        f"`Task(subagent_type=...)` routes work to {role_text} role(s) for focused validation or cross-checking."
    )


def _definition_role_name(path: str) -> str:
    name = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return name.replace("_", "-")


def _chunks(values: list[str], size: int) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def _required_answer_evidence_ids(evidence: list[dict[str, Any]], query_type: str) -> tuple[list[str], str]:
    if query_type != "definition":
        return [], "not_definition"
    exact_ids = _unique_evidence_ids([item for item in evidence if item.get("source") == "exact"])
    if len(exact_ids) >= MIN_DEFINITION_CITATIONS:
        return exact_ids[:MAX_DEFINITION_EXACT_CITATIONS], "definition_top_exact_evidence"
    available_ids = _unique_evidence_ids(evidence)
    if len(available_ids) >= MIN_DEFINITION_CITATIONS:
        return available_ids[:MIN_DEFINITION_CITATIONS], "definition_minimum_mixed_evidence"
    return [], "definition_insufficient_evidence"


def _append_missing_definition_citations(value: object, answer: str, required_ids: list[str]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if text:
                segments.append({"text": text, "evidence_ids": _evidence_id_strings(item.get("evidence_ids"))})
    if not segments:
        segments = [{"text": answer, "evidence_ids": []}]
    cited = {evidence_id for segment in segments for evidence_id in _evidence_id_strings(segment.get("evidence_ids"))}
    missing = [evidence_id for evidence_id in required_ids if evidence_id not in cited]
    if missing:
        target_index = _definition_repair_segment_index(segments)
        segments[target_index]["evidence_ids"] = _unique([*segments[target_index].get("evidence_ids", []), *missing])
    return segments


def _definition_repair_segment_index(segments: list[dict[str, Any]]) -> int:
    keywords = ("task", "subagent_type", "invoke", "invoked", "delegate", "delegated", "validation", "agent")
    best_index = 0
    best_score = -1
    for index, segment in enumerate(segments):
        text = str(segment.get("text") or "").lower()
        score = sum(1 for keyword in keywords if keyword in text)
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def _normalize_payload_evidence_order(payload: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
    evidence_rank = {
        str(item.get("evidence_id")): index
        for index, item in enumerate(evidence)
        if item.get("evidence_id") is not None
    }
    changed = False
    normalized = dict(payload)
    for collection in ("answer_segments", "claims"):
        values = []
        for item in payload.get(collection, []):
            if not isinstance(item, dict):
                continue
            current_ids = _evidence_id_strings(item.get("evidence_ids"))
            ordered_ids = _order_evidence_ids(current_ids, evidence_rank)
            if ordered_ids != current_ids:
                changed = True
            values.append({**item, "evidence_ids": ordered_ids})
        normalized[collection] = values
    return normalized, changed


def _order_evidence_ids(evidence_ids: list[str], evidence_rank: dict[str, int]) -> list[str]:
    unique_ids = _unique(evidence_ids)
    valid = [evidence_id for evidence_id in unique_ids if evidence_id in evidence_rank]
    invalid = [evidence_id for evidence_id in unique_ids if evidence_id not in evidence_rank]
    return [*sorted(valid, key=lambda evidence_id: evidence_rank[evidence_id]), *invalid]


def _payload_cited_evidence_ids(
    payload: dict[str, Any],
    valid_ids: set[str],
    *,
    collections: tuple[str, ...],
) -> list[str]:
    cited: list[str] = []
    for collection in collections:
        for item in payload.get(collection, []):
            if not isinstance(item, dict):
                continue
            for evidence_id in _evidence_id_strings(item.get("evidence_ids")):
                if evidence_id in valid_ids and evidence_id not in cited:
                    cited.append(evidence_id)
    return cited


def _unique_evidence_ids(evidence: list[dict[str, Any]]) -> list[str]:
    values: list[str] = []
    for item in evidence:
        evidence_id = item.get("evidence_id")
        if evidence_id and str(evidence_id) not in values:
            values.append(str(evidence_id))
    return values


def _unique(values: list[str]) -> list[str]:
    selected: list[str] = []
    for value in values:
        if value and value not in selected:
            selected.append(value)
    return selected


_STRUCTURAL_GRAPH_PATH_EDGE_TYPES = {"SUPPORTED_BY", "EXTRACTED_FROM"}
_MEANINGFUL_GRAPH_PATH_EDGE_TYPES = {
    "ACTIVATES",
    "IMPLEMENTS",
    "SPAWNS",
    "READS_STATE",
    "WRITES_STATE",
    "LAUNCHES",
    "INJECTS_CONTEXT",
    "REGISTERS",
    "USES_PROMPT_TEMPLATE",
}


def graph_path_diagnostics(graph_paths: list[GraphRagPath]) -> dict[str, Any]:
    edge_type_counts: dict[str, int] = {}
    meaningful_paths = 0
    structural_only_paths = 0
    empty_paths = 0
    for path in graph_paths:
        edge_types = [edge.type for edge in path.edges]
        if not edge_types:
            empty_paths += 1
        for edge_type in edge_types:
            edge_type_counts[edge_type] = edge_type_counts.get(edge_type, 0) + 1
        edge_type_set = set(edge_types)
        if edge_type_set & _MEANINGFUL_GRAPH_PATH_EDGE_TYPES:
            meaningful_paths += 1
        elif edge_type_set and edge_type_set <= _STRUCTURAL_GRAPH_PATH_EDGE_TYPES:
            structural_only_paths += 1
    return {
        "total_paths": len(graph_paths),
        "meaningful_paths": meaningful_paths,
        "structural_only_paths": structural_only_paths,
        "empty_paths": empty_paths,
        "edge_type_counts": dict(sorted(edge_type_counts.items())),
    }


def _invalid_evidence_refs(payload: dict[str, Any], evidence: list[dict[str, Any]]) -> list[str]:
    valid_ids = {str(item.get("evidence_id")) for item in evidence if item.get("evidence_id")}
    seen: set[str] = set()
    invalid: list[str] = []
    for collection in ("answer_segments", "claims"):
        for item in payload.get(collection, []):
            if not isinstance(item, dict):
                continue
            for evidence_id in _evidence_id_strings(item.get("evidence_ids")):
                if evidence_id in valid_ids or evidence_id in seen:
                    continue
                seen.add(evidence_id)
                invalid.append(evidence_id)
    return invalid


def semantic_hit_from_payload(score: float, payload: dict) -> SemanticSearchHit:
    heading_path = payload.get("heading_path")
    evidence_id = payload.get("evidence_id") if isinstance(payload.get("evidence_id"), str) else None
    return SemanticSearchHit(
        score=score,
        repo_id=str(payload.get("repo_id")),
        run_id=payload.get("run_id"),
        commit_sha=payload.get("commit_sha"),
        path=str(payload.get("path")),
        line_start=_int_payload(payload.get("line_start")),
        line_end=_int_payload(payload.get("line_end")),
        heading_path=[str(part) for part in heading_path] if isinstance(heading_path, list) else [],
        entity_type=str(payload.get("entity_type")),
        entity_id=str(payload.get("entity_id")),
        entity_name=payload.get("entity_name") if isinstance(payload.get("entity_name"), str) else None,
        chunk_type=str(payload.get("chunk_type")),
        chunk_hash=str(payload.get("chunk_hash")),
        text_hash=str(payload.get("text_hash")),
        evidence_id=evidence_id,
        evidence_ids=[evidence_id] if evidence_id else [],
        source_path=str(payload.get("path")) if payload.get("path") is not None else None,
        line_range=_line_range_from_payload(payload),
        rank_reason=_semantic_rank_reason(payload),
        text_preview=payload.get("text_preview"),
        payload=dict(payload),
    )


def search_evidence_ids(
    exact_hits: list[ExactSearchHitResponse],
    semantic_hits: list[SemanticSearchHit],
    graph_hits: list[GraphSearchHitResponse],
    graph_paths: list[GraphRagPath],
) -> list[str]:
    values: list[str] = []
    for exact_hit in exact_hits:
        values.extend(exact_hit.evidence_ids or ([exact_hit.evidence_id] if exact_hit.evidence_id else []))
    for semantic_hit in semantic_hits:
        values.extend(semantic_hit.evidence_ids or ([semantic_hit.evidence_id] if semantic_hit.evidence_id else []))
    for graph_hit in graph_hits:
        values.extend(graph_hit.evidence_ids or ([graph_hit.evidence_id] if graph_hit.evidence_id else []))
    for path in graph_paths:
        values.extend(path.evidence_ids)
    return list(dict.fromkeys(str(value) for value in values if value))


def semantic_graphrag_overlap(semantic_hits: list[SemanticSearchHit], graph_paths: list[GraphRagPath]) -> dict[str, int]:
    semantic_ids = {
        evidence_id
        for hit in semantic_hits
        for evidence_id in (hit.evidence_ids or ([hit.evidence_id] if hit.evidence_id else []))
        if evidence_id
    }
    graph_ids = {evidence_id for path in graph_paths for evidence_id in path.evidence_ids if evidence_id}
    overlap = semantic_ids & graph_ids
    return {
        "semantic_evidence": len(semantic_ids),
        "graphrag_evidence": len(graph_ids),
        "overlap": len(overlap),
        "new_from_graphrag": len(graph_ids - semantic_ids),
    }


def evidence_items_from_retrieval(
    exact_hits: list[ExactSearchHitResponse],
    semantic_hits: list[SemanticSearchHit],
    graph_hits: list[GraphSearchHitResponse],
    graph_paths: list[GraphRagPath],
    *,
    repo_id: str = "",
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for exact_hit in exact_hits:
        items.append(
            {
                "source": "exact",
                "repo_id": exact_hit.repo_id,
                "label": f"{exact_hit.path}:{exact_hit.line_start}",
                "path": exact_hit.path,
                "line_start": exact_hit.line_start,
                "line_end": exact_hit.line_end,
                "preview": exact_hit.text,
                "score": exact_hit.score,
                "evidence_id": exact_hit.evidence_id,
                "metadata": {"evidence_ids": exact_hit.evidence_ids},
            }
        )
    for semantic_hit in semantic_hits:
        items.append(
            {
                "source": "semantic",
                "repo_id": semantic_hit.repo_id,
                "label": semantic_hit.entity_name or semantic_hit.path,
                "path": semantic_hit.path,
                "line_start": semantic_hit.line_start,
                "line_end": semantic_hit.line_end,
                "preview": semantic_hit.text_preview,
                "score": semantic_hit.score,
                "evidence_id": semantic_hit.evidence_id,
                "metadata": {
                    "evidence_ids": semantic_hit.evidence_ids,
                    "entity_type": semantic_hit.entity_type,
                    "entity_id": semantic_hit.entity_id,
                },
            }
        )
    for graph_hit in graph_hits:
        items.append(
            {
                "source": "graph",
                "repo_id": graph_hit.repo_id,
                "label": graph_hit.label,
                "path": graph_hit.path,
                "line_start": graph_hit.line_start,
                "line_end": graph_hit.line_end,
                "preview": graph_hit.label,
                "score": graph_hit.score,
                "evidence_id": graph_hit.evidence_id,
                "metadata": {**graph_hit.data, "evidence_ids": graph_hit.evidence_ids},
            }
        )
    for path in graph_paths:
        first_node = path.nodes[0] if path.nodes else None
        items.append(
            {
                "source": "graphrag",
                "repo_id": repo_id,
                "label": path.explanation,
                "path": first_node.path if first_node else None,
                "line_start": first_node.line_start if first_node else None,
                "line_end": first_node.line_end if first_node else None,
                "preview": path.explanation,
                "score": 1.0,
                "evidence_id": path.evidence_ids[0] if path.evidence_ids else None,
                "metadata": {
                    "graph_path_id": path.id,
                    "path_kind": "graphrag_path",
                    "seed_id": path.seed_id,
                    "evidence_ids": path.evidence_ids,
                    "nodes": [node.model_dump() for node in path.nodes[:8]],
                    "edges": [edge.model_dump() for edge in path.edges[:8]],
                },
            }
        )
    return _dedupe_evidence_items(items)


def answer_evidence_items(retrieval: AdaptiveRetrievalResult) -> list[dict[str, Any]]:
    strategy = _answer_evidence_order_strategy(retrieval.query_type)
    if strategy == "operation_graph_paths_first":
        relationship_context = _ensure_relationship_context(retrieval)
        priority = {"graphrag": 0, "operation": 1, "graph": 2, "semantic": 3, "exact": 4}
        ordered = sorted(
            retrieval.evidence_items,
            key=lambda item: (
                _operation_item_quality_bucket(item),
                _query_match_bucket(retrieval.query, item),
                priority.get(str(item.get("source") or ""), 99),
                -_item_semantic_relation_score(item),
                -float(item.get("score") or 0.0),
            ),
        )
        if relationship_context.get("enabled"):
            ordered = _balanced_relationship_evidence_items(ordered, relationship_context)
        return ordered
    elif strategy == "definition_exact_then_semantic":
        priority = {"exact": 0, "semantic": 1, "graph": 2, "graphrag": 3, "operation": 4}
    else:
        priority = {"semantic": 0, "exact": 1, "graph": 2, "graphrag": 3, "operation": 4}
    return sorted(
        retrieval.evidence_items,
        key=lambda item: (priority.get(str(item.get("source") or ""), 99), -float(item.get("score") or 0.0)),
    )


def _balanced_relationship_evidence_items(items: list[dict[str, Any]], relationship_context: dict[str, Any]) -> list[dict[str, Any]]:
    anchors = [str(anchor) for anchor in relationship_context.get("anchor_terms", []) if anchor]
    if len(anchors) < 2:
        return items
    selected: list[dict[str, Any]] = []

    def add(item: dict[str, Any] | None) -> None:
        if not item:
            return
        key = _evidence_item_identity(item)
        if any(_evidence_item_identity(existing) == key for existing in selected):
            return
        selected.append(item)

    connecting_ids = {
        evidence_id
        for path in relationship_context.get("connecting_paths", [])
        if isinstance(path, dict)
        for evidence_id in path.get("evidence_ids", [])
        if isinstance(evidence_id, str)
    }
    for item in items:
        item_ids = set(_item_evidence_ids(item))
        if connecting_ids and item_ids & connecting_ids:
            add(item)
            if len(selected) >= 2:
                break
        elif all(_item_contains_anchor(item, anchor) for anchor in anchors):
            add(item)
            if len(selected) >= 2:
                break
    for anchor in anchors[:2]:
        add(next((item for item in items if _item_contains_anchor(item, anchor)), None))
    for item in items:
        add(item)
    return selected


def _evidence_item_identity(item: dict[str, Any]) -> tuple[str, str, str]:
    return (str(item.get("source") or ""), str(item.get("evidence_id") or ""), str(item.get("path") or item.get("label") or ""))


def _item_evidence_ids(item: dict[str, Any]) -> list[str]:
    values = _evidence_ids([item])
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        evidence_ids = metadata.get("evidence_ids")
        if isinstance(evidence_ids, list):
            values.extend(str(evidence_id) for evidence_id in evidence_ids if evidence_id)
    return _unique(values)


def _operation_item_quality_bucket(item: dict[str, Any]) -> int:
    if str(item.get("source") or "") != "graphrag":
        return 1
    edge_types = _item_edge_types(item)
    if edge_types and edge_types <= {"SUPPORTED_BY", "EXTRACTED_FROM"}:
        return 2
    if edge_types:
        return 0
    return 2


def _item_semantic_relation_score(item: dict[str, Any]) -> int:
    weights = {
        "ACTIVATES": 5,
        "IMPLEMENTS": 5,
        "SPAWNS": 5,
        "READS_STATE": 4,
        "WRITES_STATE": 4,
        "LAUNCHES": 4,
        "INJECTS_CONTEXT": 3,
        "REGISTERS": 3,
        "USES_PROMPT_TEMPLATE": 2,
    }
    return sum(weights.get(edge_type, 0) for edge_type in _item_edge_types(item))


def _item_edge_types(item: dict[str, Any]) -> set[str]:
    metadata = item.get("metadata")
    if not isinstance(metadata, dict):
        return set()
    edge_types: set[str] = set()
    for edge in metadata.get("edges") or []:
        if isinstance(edge, dict) and edge.get("type"):
            edge_types.add(str(edge["type"]))
    return edge_types


def _answer_evidence_order_strategy(query_type: str) -> str:
    if query_type == "operation_flow":
        return "operation_graph_paths_first"
    if query_type == "definition":
        return "definition_exact_then_semantic"
    return "semantic_exact_graph"


_QUERY_STOPWORDS = {
    "about",
    "and",
    "are",
    "between",
    "connected",
    "connection",
    "does",
    "how",
    "relationship",
    "the",
    "their",
    "this",
    "what",
    "when",
    "where",
    "which",
    "with",
}


def _query_match_bucket(query: str, item: dict[str, Any]) -> int:
    matches = _query_term_matches(query, item)
    if matches >= 2:
        return 0
    if matches == 1:
        return 1
    return 2


def _query_term_matches(query: str, item: dict[str, Any]) -> int:
    terms = {
        token
        for token in _simple_terms(query)
        if len(token) >= 3 and token not in _QUERY_STOPWORDS
    }
    if not terms:
        return 0
    text = " ".join(_item_search_text_parts(item)).lower()
    return sum(1 for term in terms if term in text)


def _simple_terms(value: str) -> list[str]:
    terms: list[str] = []
    current: list[str] = []
    for char in value.lower():
        if char.isalnum() or char in {"_", "-"}:
            current.append(char)
            continue
        if current:
            terms.append("".join(current))
            current = []
    if current:
        terms.append("".join(current))
    return terms


def _item_search_text_parts(item: dict[str, Any]) -> list[str]:
    parts = [
        str(item.get("source") or ""),
        str(item.get("label") or ""),
        str(item.get("path") or ""),
        str(item.get("preview") or ""),
    ]
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        for key in ("entity_type", "entity_id", "path_kind", "seed_id"):
            value = metadata.get(key)
            if value is not None:
                parts.append(str(value))
        for node in metadata.get("nodes") or []:
            if isinstance(node, dict):
                parts.extend(str(node.get(key) or "") for key in ("id", "label", "kind", "path"))
        for edge in metadata.get("edges") or []:
            if isinstance(edge, dict):
                parts.extend(str(edge.get(key) or "") for key in ("type", "source", "target"))
    return parts


def _llm_answer_enabled(settings: Settings) -> bool:
    return settings.llm_provider == "openai" and bool(os.environ.get("OPENAI_API_KEY"))


async def _llm_answer_payload(
    retrieval: AdaptiveRetrievalResult,
    settings: Settings,
    evidence_items: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    timeout = _answer_llm_timeout_seconds(settings)
    observability: dict[str, Any] = {
        "llm_used": False,
        "fallback_reason": None,
        "evidence_order_strategy": _answer_evidence_order_strategy(retrieval.query_type),
    }
    try:
        payload, failure_reason = await asyncio.wait_for(
            asyncio.to_thread(_llm_answer_payload_sync, retrieval, settings, evidence_items),
            timeout=timeout,
        )
    except Exception as exc:
        observability["fallback_reason"] = f"{type(exc).__name__}: {exc}"
        return None, observability
    if payload is None:
        observability["fallback_reason"] = failure_reason or "llm_empty_response"
        return None, observability
    return payload, observability


def _llm_answer_payload_sync(
    retrieval: AdaptiveRetrievalResult,
    settings: Settings,
    evidence_items: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    from langchain_openai import ChatOpenAI

    evidence = _llm_evidence_context(evidence_items[:8])
    llm = ChatOpenAI(
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        timeout=_answer_llm_timeout_seconds(settings),
        max_completion_tokens=900,
        reasoning_effort="minimal",
        verbosity="low",
    )
    prompt = _answer_prompt(retrieval, evidence)
    parsed, metadata, failure_reason = _invoke_answer_llm(llm, prompt)
    if parsed is None:
        return None, failure_reason
    payload = _coerce_answer_payload(parsed)
    if payload is None:
        return None, "llm_invalid_schema"
    payload["_synthesis_observability"] = metadata
    payload["_response_evidence"] = evidence_items[:8]
    return payload, None


def _answer_prompt(retrieval: AdaptiveRetrievalResult, evidence: list[dict[str, Any]]) -> str:
    definition_guidance = ""
    if retrieval.query_type == "definition":
        definition_guidance = (
            "For definition questions, write at least two claim-level answer_segments when the evidence supports it. "
            "Cover the role, invocation mechanism, and typical delegated work instead of citing only one example. "
            "If multiple exact evidence records describe the same concept or invocation pattern, cite every provided exact evidence_id "
            "up to eight records across the answer. Keep evidence_ids in the same order they appear in the evidence list.\n"
        )
    operation_guidance = ""
    if retrieval.query_type == "operation_flow":
        relationship_context = retrieval.observability.get("relationship_context")
        relationship_context_text = (
            "\nRelationship context, computed deterministically from graph paths and evidence. "
            "Use it as the required structure for the answer:\n"
            f"{json.dumps(relationship_context, ensure_ascii=False, indent=2)}\n"
            if isinstance(relationship_context, dict) and relationship_context.get("enabled")
            else ""
        )
        operation_guidance = (
            "For operation-flow questions, explain the relationship path and cite evidence that shows runtime, dispatch, "
            "state, or graph edges. Prefer relationship evidence over generic file extraction evidence. "
            "If the question names two anchors, the answer must mention both anchors, cite evidence for each anchor, "
            "and either cite a connecting path or explicitly say that no direct connecting path was found.\n"
            f"{relationship_context_text}"
        )
    return (
        "You answer questions about AI coding-agent harness repositories using only the provided evidence.\n"
        "Write a direct, analyst-friendly answer in 2-3 short paragraphs. Do not dump the retrieval plan.\n"
        "Every factual claim must be backed by one or more evidence_ids in the claims array.\n"
        "Return only JSON matching this shape: {answer, answer_segments, claims, key_findings, confidence, gaps}.\n"
        "answer_segments must split the answer into short claim-level segments: {text, evidence_ids}.\n"
        "claims must be an array of {text, evidence_ids}. confidence is low, medium, or high.\n\n"
        f"{definition_guidance}"
        f"{operation_guidance}"
        f"Question type: {retrieval.query_type}\n"
        f"Question: {retrieval.query}\n"
        f"Retrieval query: {retrieval.retrieval_query}\n"
        f"Evidence:\n{json.dumps(evidence, ensure_ascii=False, indent=2)}"
    )


def _invoke_answer_llm(llm: Any, prompt: str) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
    metadata: dict[str, Any] = {"structured_output": False, "repair_used": False}
    try:
        structured_llm = llm.with_structured_output(_AnswerPayloadModel, method="json_schema", strict=True)
        structured = structured_llm.invoke(prompt)
        metadata["structured_output"] = True
        if isinstance(structured, _AnswerPayloadModel):
            return structured.model_dump(), metadata, None
        if isinstance(structured, dict):
            return structured, metadata, None
    except Exception as exc:
        metadata["structured_output_error"] = f"{type(exc).__name__}: {exc}"

    message = llm.invoke(prompt)
    content = str(getattr(message, "content", ""))
    parsed = _parse_json_object(content)
    if not parsed:
        repaired = _repair_answer_json(llm, content)
        if repaired is None:
            return None, metadata, "llm_invalid_json"
        metadata["repair_used"] = True
        parsed = repaired
    return parsed, metadata, None


def _repair_answer_json(llm: Any, content: str) -> dict[str, Any] | None:
    repair_prompt = (
        "Convert the following failed answer output into strict JSON only. "
        "Use exactly these keys: answer, answer_segments, claims, key_findings, confidence, gaps. "
        "answer_segments and claims must contain objects with text and evidence_ids.\n\n"
        f"Failed output:\n{content[:6000]}"
    )
    try:
        message = llm.invoke(repair_prompt)
    except Exception:
        return None
    return _parse_json_object(str(getattr(message, "content", "")))


def _coerce_answer_payload(parsed: dict[str, Any]) -> dict[str, Any] | None:
    try:
        model = _AnswerPayloadModel.model_validate(parsed)
    except ValidationError:
        return None
    answer = model.answer.strip()
    if not answer:
        return None
    return {
        "answer": answer,
        "answer_segments": [item.model_dump() for item in model.answer_segments],
        "answer_blocks": [
            {
                "kind": "answer",
                "title": "Evidence-backed answer",
                "text": answer,
                "metadata": {},
            }
        ],
        "claims": [item.model_dump() for item in model.claims],
        "key_findings": [item for item in model.key_findings if item.strip()],
        "confidence": model.confidence,
        "gaps": [item for item in model.gaps if item.strip()],
        "unsupported_claims": [],
    }


def _answer_segment_candidates(
    payload: dict[str, Any], supported_claims: list[dict[str, Any]], response_evidence: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    explicit_segments: list[dict[str, Any]] = []
    for item in payload.get("answer_segments", []):
        if not isinstance(item, dict):
            continue
        explicit_segments.append({"text": str(item.get("text") or ""), "evidence_ids": _evidence_id_strings(item.get("evidence_ids"))})
    explicit_segments = [item for item in explicit_segments if item["text"].strip()]
    if explicit_segments:
        return explicit_segments
    if supported_claims:
        return [
            {"text": str(item.get("text") or ""), "evidence_ids": _evidence_id_strings(item.get("evidence_ids"))}
            for item in supported_claims
            if str(item.get("text") or "").strip()
        ]
    answer = str(payload.get("answer") or "").strip()
    evidence_ids = _evidence_ids(response_evidence[:3])
    return [{"text": answer, "evidence_ids": evidence_ids}] if answer else []


def _evidence_id_strings(value: object) -> list[str]:
    return [str(evidence_id) for evidence_id in value] if isinstance(value, list) else []


def _llm_evidence_context(evidence_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    context: list[dict[str, Any]] = []
    for index, item in enumerate(evidence_items, start=1):
        evidence_ids = _evidence_ids([item])
        context.append(
            {
                "number": index,
                "evidence_ids": evidence_ids,
                "source": item.get("source"),
                "repo_id": item.get("repo_id"),
                "path": item.get("path"),
                "line_start": item.get("line_start"),
                "line_end": item.get("line_end"),
                "label": item.get("label"),
                "snippet": _truncate_text(item.get("preview"), 900),
            }
        )
    return context


def _answer_llm_timeout_seconds(settings: Settings) -> float:
    return max(45.0, float(settings.llm_timeout_ms or 3000) / 1000)


def _truncate_text(value: object, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}..."


def _evidence_block_items(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "source": item.get("source"),
            "repo_id": item.get("repo_id"),
            "label": item.get("label"),
            "path": item.get("path"),
            "line_start": item.get("line_start"),
            "line_end": item.get("line_end"),
            "evidence_id": item.get("evidence_id"),
            "preview": item.get("preview"),
            "score": item.get("score"),
        }
        for item in evidence
    ]


def _graph_path_summaries(graph_paths: list[GraphRagPath]) -> list[str]:
    return [path.explanation for path in graph_paths[:10]]


def _parse_json_object(content: str) -> dict[str, Any] | None:
    stripped = content.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(stripped[start : end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _dedupe_evidence_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in items:
        key = (str(item.get("source") or ""), str(item.get("evidence_id") or ""), str(item.get("path") or item.get("label") or ""))
        if key in seen:
            continue
        seen.add(key)
        selected.append(item)
    return selected


def _semantic_rank_reason(payload: dict) -> str:
    reason = payload.get("score_reason")
    if isinstance(reason, dict):
        parts = []
        for key in ("dense_score", "lexical_hits", "phrase_bonus", "harness_signal_bonus"):
            if key in reason:
                parts.append(f"{key.replace('_', ' ')}={reason[key]}")
        if parts:
            return ", ".join(parts)
    return "Semantic vector/hybrid score from Qdrant payload."


def _line_range_from_payload(payload: dict) -> tuple[int, int] | None:
    line_start = payload.get("line_start")
    line_end = payload.get("line_end")
    if line_start is None:
        return None
    try:
        start = int(line_start)
        end = int(line_end) if line_end is not None else start
    except (TypeError, ValueError):
        return None
    return (start, end)


def _int_payload(value: object) -> int:
    if value is None:
        return 0
    if not isinstance(value, (str, bytes, bytearray, int, float)):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
