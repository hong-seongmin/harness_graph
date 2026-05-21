from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from qdrant_client import QdrantClient
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_embedding_provider,
    get_embedding_provider_optional,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
)
from apps.api.harnessgraph_api.schemas.ask import AskRetrievalPlanResponse
from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse
from apps.api.harnessgraph_api.schemas.qdrant import SemanticSearchHit, SemanticSearchRequest, SemanticSearchResponse
from apps.api.harnessgraph_api.schemas.rag import GraphRagRequest, GraphRagResponse
from apps.api.harnessgraph_api.schemas.search import (
    ExactSearchHitResponse,
    ExactSearchRequest,
    ExactSearchResponse,
    GraphSearchHitResponse,
    GraphSearchRequest,
    GraphSearchResponse,
    HybridSearchRequest,
    HybridSearchResponse,
    InvestigateSearchRequest,
    InvestigateSearchResponse,
    SearchInvestigationCreate,
    SearchInvestigationResponse,
    SearchInvestigationUpdate,
)
from apps.api.harnessgraph_api.services.investigate import run_adaptive_retrieval, synthesize_adaptive_answer
from apps.api.harnessgraph_api.services.neo4j import repo_graph
from apps.api.harnessgraph_api.services.placeholders import placeholder
from apps.api.harnessgraph_api.services.qdrant import search_repo
from apps.api.harnessgraph_api.services.rag import retrieve_graph_rag
from apps.api.harnessgraph_api.services.repos import get_repo as get_repo_record
from apps.api.harnessgraph_api.services.retrieval_observability import update_retrieval_log_observability
from apps.api.harnessgraph_api.services.search import exact_search_repo, graph_search_hits
from harnessgraph.db import SearchInvestigation, utc_now
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError
from harnessgraph.qdrant_index import QdrantCollectionMissingError, QdrantUnavailableError, collection_name_for_repo

router = APIRouter(prefix="/api/search", tags=["search"])


def _mark_deprecated(response: Response, successor: str = "/api/search/investigate") -> None:
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = f'<{successor}>; rel="successor-version"'
    response.headers["X-HarnessGraph-Deprecated"] = f"use {successor}"


@router.get("", response_model=PlaceholderResponse)
async def search_status(response: Response) -> PlaceholderResponse:
    _mark_deprecated(response)
    return placeholder("search")


@router.post("", response_model=PlaceholderResponse, status_code=status.HTTP_501_NOT_IMPLEMENTED)
async def search(response: Response) -> PlaceholderResponse:
    _mark_deprecated(response)
    return placeholder("search")


@router.post("/exact", response_model=ExactSearchResponse)
async def exact_search(
    request: ExactSearchRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> ExactSearchResponse:
    _mark_deprecated(response)
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        hits = await exact_search_repo(session=session, repo=repo, query=request.query, limit=request.limit)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ExactSearchResponse(repo_id=request.repo_id, query=request.query, hits=hits)


@router.post("/semantic", response_model=SemanticSearchResponse)
async def semantic_search(
    request: SemanticSearchRequest,
    response: Response,
    client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    settings: Settings = Depends(get_app_settings),
) -> SemanticSearchResponse:
    _mark_deprecated(response)
    try:
        results = search_repo(
            client=client,
            embedding_provider=embedding_provider,
            repo_id=request.repo_id,
            query=request.query,
            mode=request.mode,
            limit=request.effective_limit,
            entity_type=request.entity_type,
            chunk_type=request.chunk_type,
            collection_prefix=settings.qdrant_collection_prefix,
        )
    except QdrantCollectionMissingError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "semantic_index_missing",
                "repo_id": request.repo_id,
                "collection_name": exc.collection_name,
                "message": "Semantic index has not been built for this repository.",
            },
        ) from exc
    except QdrantUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    collection_name = collection_name_for_repo(request.repo_id, prefix=settings.qdrant_collection_prefix)
    hits = [semantic_hit_from_payload(result.score, result.payload) for result in results]
    return SemanticSearchResponse(
        repo_id=request.repo_id,
        query=request.query,
        mode=request.mode,
        collection_name=collection_name,
        hits=hits,
    )


@router.post("/graph", response_model=GraphSearchResponse)
async def graph_search(
    request: GraphSearchRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphSearchResponse:
    _mark_deprecated(response)
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    try:
        graph = repo_graph(client=client, repo_id=request.repo_id)
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    hits = graph_search_hits(graph=graph, repo_id=request.repo_id, query=request.query, limit=request.limit)
    return GraphSearchResponse(repo_id=request.repo_id, query=request.query, hits=hits)


@router.post("/hybrid", response_model=HybridSearchResponse)
async def hybrid_search(
    request: HybridSearchRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    settings: Settings = Depends(get_app_settings),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
) -> HybridSearchResponse:
    _mark_deprecated(response)
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

    errors: list[str] = []
    try:
        exact_hits = await exact_search_repo(session=session, repo=repo, query=request.query, limit=request.limit)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        semantic_results = search_repo(
            client=qdrant_client,
            embedding_provider=embedding_provider,
            repo_id=request.repo_id,
            query=request.query,
            mode=request.semantic_mode,
            limit=request.effective_limit,
            entity_type=request.entity_type,
            chunk_type=request.chunk_type,
            collection_prefix=settings.qdrant_collection_prefix,
        )
        semantic_hits = [semantic_hit_from_payload(result.score, result.payload) for result in semantic_results]
    except QdrantCollectionMissingError as exc:
        semantic_hits = []
        errors.append(f"semantic_index_missing:{exc.collection_name}")
    except QdrantUnavailableError as exc:
        semantic_hits = []
        errors.append(str(exc))

    try:
        graph = repo_graph(client=neo4j_client, repo_id=request.repo_id)
        graph_hits = graph_search_hits(graph=graph, repo_id=request.repo_id, query=request.query, limit=request.limit)
    except Neo4jUnavailableError as exc:
        graph_hits = []
        errors.append(str(exc))

    return HybridSearchResponse(
        repo_id=request.repo_id,
        query=request.query,
        exact_hits=exact_hits,
        semantic_hits=semantic_hits,
        graph_hits=graph_hits,
        errors=errors,
    )


@router.post("/graphrag", response_model=GraphRagResponse)
async def graph_rag_search(
    request: GraphRagRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> GraphRagResponse:
    _mark_deprecated(response)
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
    semantic_hits, graph_paths, errors = retrieve_graph_rag(
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=neo4j_client,
        repo_id=request.repo_id,
        query=request.query,
        collection_prefix=settings.qdrant_collection_prefix,
        semantic_mode=request.semantic_mode,
        limit=request.limit,
        entity_type=request.entity_type,
        chunk_type=request.chunk_type,
        path_limit=request.path_limit,
    )
    evidence_ids = list(
        dict.fromkeys(
            [
                *[hit.evidence_id for hit in semantic_hits if hit.evidence_id],
                *[evidence_id for path in graph_paths for evidence_id in path.evidence_ids],
            ]
        )
    )
    return GraphRagResponse(
        repo_id=request.repo_id,
        query=request.query,
        semantic_hits=semantic_hits,
        graph_paths=graph_paths,
        evidence_ids=evidence_ids,
        errors=errors,
    )


@router.post("/investigate", response_model=InvestigateSearchResponse)
async def investigate_search(
    request: InvestigateSearchRequest,
    session: AsyncSession = Depends(get_session),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider | None = Depends(get_embedding_provider_optional),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> InvestigateSearchResponse:
    repo = await get_repo_record(session, request.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

    retrieval = await run_adaptive_retrieval(
        session=session,
        repo=repo,
        query=request.query,
        output_mode=request.output_mode,
        limit=request.limit,
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=neo4j_client,
        settings=settings,
        force_retrievers=request.force_retrievers,
    )
    answer_payload = await synthesize_adaptive_answer(retrieval=retrieval, settings=settings) if request.output_mode == "answer" else {}
    if request.output_mode == "answer":
        await update_retrieval_log_observability(
            session,
            query_id=retrieval.query_log_id,
            observability=retrieval.observability,
        )
    answer_fields = {
        key: answer_payload[key]
        for key in (
            "answer",
            "answer_segments",
            "answer_blocks",
            "claims",
            "key_findings",
            "confidence",
            "gaps",
            "evidence",
            "retrieval_errors",
            "unsupported_claims",
        )
        if key in answer_payload
    }
    return InvestigateSearchResponse(
        repo_id=retrieval.repo_id,
        query=retrieval.query,
        query_type=retrieval.query_type,
        retrieval_query=retrieval.retrieval_query,
        retrieval_plan=AskRetrievalPlanResponse.model_validate(retrieval.retrieval_plan),
        exact_hits=retrieval.exact_hits,
        semantic_hits=retrieval.semantic_hits,
        graph_hits=retrieval.graph_hits,
        graph_paths=retrieval.graph_paths,
        evidence_ids=retrieval.evidence_ids,
        errors=retrieval.errors,
        observability=retrieval.observability,
        **answer_fields,
    )


@router.get("/investigations", response_model=list[SearchInvestigationResponse])
async def list_investigations(
    response: Response,
    repo_id: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[SearchInvestigationResponse]:
    _mark_deprecated(response)
    statement = select(SearchInvestigation).order_by(desc(SearchInvestigation.updated_at))
    if repo_id:
        statement = statement.where(SearchInvestigation.repo_id == repo_id)
    investigations = await session.scalars(statement)
    return [SearchInvestigationResponse.model_validate(investigation) for investigation in investigations]


@router.post("/investigations", response_model=SearchInvestigationResponse, status_code=status.HTTP_201_CREATED)
async def create_investigation(
    request: SearchInvestigationCreate,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> SearchInvestigationResponse:
    _mark_deprecated(response)
    investigation = SearchInvestigation(
        investigation_id=uuid.uuid4().hex,
        title=request.title,
        repo_id=request.repo_id,
        query=request.query,
        mode=request.mode,
        filters_json=request.filters_json,
        selected_results_json=[item.model_dump() for item in request.selected_results_json],
    )
    session.add(investigation)
    await session.commit()
    await session.refresh(investigation)
    return SearchInvestigationResponse.model_validate(investigation)


@router.get("/investigations/{investigation_id}", response_model=SearchInvestigationResponse)
async def get_investigation(
    investigation_id: str,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> SearchInvestigationResponse:
    _mark_deprecated(response)
    investigation = await session.get(SearchInvestigation, investigation_id)
    if investigation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found.")
    return SearchInvestigationResponse.model_validate(investigation)


@router.patch("/investigations/{investigation_id}", response_model=SearchInvestigationResponse)
async def update_investigation(
    investigation_id: str,
    request: SearchInvestigationUpdate,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> SearchInvestigationResponse:
    _mark_deprecated(response)
    investigation = await session.get(SearchInvestigation, investigation_id)
    if investigation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found.")
    update_data = request.model_dump(exclude_unset=True)
    if "title" in update_data:
        investigation.title = request.title or investigation.title
    if "repo_id" in update_data:
        investigation.repo_id = request.repo_id
    if "query" in update_data and request.query is not None:
        investigation.query = request.query
    if "mode" in update_data and request.mode is not None:
        investigation.mode = request.mode
    if "filters_json" in update_data and request.filters_json is not None:
        investigation.filters_json = request.filters_json
    if "selected_results_json" in update_data and request.selected_results_json is not None:
        investigation.selected_results_json = [item.model_dump() for item in request.selected_results_json]
    investigation.updated_at = utc_now()
    await session.commit()
    await session.refresh(investigation)
    return SearchInvestigationResponse.model_validate(investigation)


@router.delete("/investigations/{investigation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_investigation(
    investigation_id: str,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> None:
    _mark_deprecated(response)
    investigation = await session.get(SearchInvestigation, investigation_id)
    if investigation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found.")
    await session.delete(investigation)
    await session.commit()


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


def _search_evidence_ids(
    exact_hits: list[ExactSearchHitResponse],
    semantic_hits: list[SemanticSearchHit],
    graph_hits: list[GraphSearchHitResponse],
    graph_paths: list,
) -> list[str]:
    values: list[str] = []
    for exact_hit in exact_hits:
        values.extend(exact_hit.evidence_ids or ([exact_hit.evidence_id] if exact_hit.evidence_id else []))
    for semantic_hit in semantic_hits:
        values.extend(semantic_hit.evidence_ids or ([semantic_hit.evidence_id] if semantic_hit.evidence_id else []))
    for graph_hit in graph_hits:
        values.extend(graph_hit.evidence_ids or ([graph_hit.evidence_id] if graph_hit.evidence_id else []))
    for path in graph_paths:
        values.extend(getattr(path, "evidence_ids", []) or [])
    return list(dict.fromkeys(str(value) for value in values if value))


def _semantic_graphrag_overlap(semantic_hits: list[SemanticSearchHit], graph_paths: list) -> dict[str, int]:
    semantic_ids = {
        evidence_id
        for hit in semantic_hits
        for evidence_id in (hit.evidence_ids or ([hit.evidence_id] if hit.evidence_id else []))
        if evidence_id
    }
    graph_ids = {
        evidence_id
        for path in graph_paths
        for evidence_id in (getattr(path, "evidence_ids", []) or [])
        if evidence_id
    }
    overlap = semantic_ids & graph_ids
    return {
        "semantic_evidence": len(semantic_ids),
        "graphrag_evidence": len(graph_ids),
        "overlap": len(overlap),
        "new_from_graphrag": len(graph_ids - semantic_ids),
    }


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
