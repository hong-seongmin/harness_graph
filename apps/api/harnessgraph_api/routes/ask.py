from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_embedding_provider_optional,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
)
from apps.api.harnessgraph_api.schemas.ask import (
    AskAnswerBlockResponse,
    AskAnswerSegmentResponse,
    AskClaimResponse,
    AskEvidenceResponse,
    AskRequest,
    AskResponse,
)
from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse
from apps.api.harnessgraph_api.services.investigate import run_adaptive_retrieval, synthesize_adaptive_answer
from apps.api.harnessgraph_api.services.repos import get_repo as get_repo_record
from harnessgraph.db import AnalysisRun, Repo, utc_now
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient

router = APIRouter(prefix="/api/ask", tags=["ask"])


def _mark_deprecated(response: Response) -> None:
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = '</api/search/investigate>; rel="successor-version"'
    response.headers["X-HarnessGraph-Deprecated"] = "use /api/search/investigate with output_mode=answer"


@router.get("", response_model=PlaceholderResponse)
async def ask_status(response: Response) -> PlaceholderResponse:
    _mark_deprecated(response)
    return PlaceholderResponse(
        status="ok",
        route_group="ask",
        message="POST /api/ask runs adaptive retrieval plus evidence-backed answer synthesis. Use this endpoint only for route health.",
    )


@router.post("", response_model=AskResponse)
async def ask(
    request: AskRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    qdrant_client=Depends(get_qdrant_client),
    embedding_provider: EmbeddingProvider | None = Depends(get_embedding_provider_optional),
    settings: Settings = Depends(get_app_settings),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
) -> AskResponse:
    _mark_deprecated(response)
    repos = await _selected_repos(session, request.repo_id)
    if not repos:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No repositories are registered.")

    run = AnalysisRun(
        run_id=_uuid_hex(),
        repo_id=request.repo_id,
        kind="ask",
        status="running",
        metadata_json={"question": request.question, "repo_ids": [repo.repo_id for repo in repos]},
    )
    session.add(run)
    await session.commit()

    repo = repos[0]
    retrieval = await run_adaptive_retrieval(
        session=session,
        repo=repo,
        query=request.question,
        output_mode="answer",
        limit=request.limit,
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=neo4j_client,
        settings=settings,
    )
    payload = await synthesize_adaptive_answer(retrieval=retrieval, settings=settings, run_id=run.run_id)
    run.status = "succeeded"
    run.updated_at = utc_now()
    run.metadata_json = {
        "question": request.question,
        "repo_ids": [repo.repo_id for repo in repos],
        "retrieval_plan": retrieval.retrieval_plan,
        "observability": retrieval.observability,
    }
    await session.commit()
    return AskResponse(
        run_id=run.run_id,
        question=str(payload["question"]),
        repo_ids=[str(repo_id) for repo_id in payload["repo_ids"]],
        question_type=str(payload.get("question_type", "general")),
        retrieval_plan=payload.get("retrieval_plan", {}),
        answer=str(payload["answer"]),
        answer_segments=[AskAnswerSegmentResponse(**item) for item in payload.get("answer_segments", []) if isinstance(item, dict)],
        answer_blocks=[AskAnswerBlockResponse(**item) for item in payload.get("answer_blocks", []) if isinstance(item, dict)],
        claims=[AskClaimResponse(**item) for item in payload.get("claims", []) if isinstance(item, dict)],
        key_findings=[str(item) for item in payload.get("key_findings", [])],
        graph_paths=[str(item) for item in payload.get("graph_paths", [])],
        confidence=str(payload.get("confidence", "low")),
        gaps=[str(item) for item in payload.get("gaps", [])],
        evidence=[AskEvidenceResponse(**item) for item in payload["evidence"]],
        retrieval_errors=[str(error) for error in payload.get("retrieval_errors", [])],
        unsupported_claims=[str(claim) for claim in payload.get("unsupported_claims", [])],
    )


async def _selected_repos(session: AsyncSession, repo_id: str | None) -> list[Repo]:
    if repo_id:
        repo = await get_repo_record(session, repo_id)
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
        return [repo]
    result = await session.scalars(select(Repo).order_by(Repo.repo_id))
    return list(result)


def _uuid_hex() -> str:
    import uuid

    return uuid.uuid4().hex
