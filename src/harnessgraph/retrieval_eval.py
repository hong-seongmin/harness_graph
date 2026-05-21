from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.db import Repo, create_engine, create_sessionmaker, get_database_url
from harnessgraph.embeddings import EmbeddingProvider, create_embedding_provider
from harnessgraph.exact_search import ExactSearchHit, search_repo_exact
from harnessgraph.qdrant_index import QdrantUnavailableError, SearchMode, SemanticSearchResult, create_qdrant_client, search_semantic

CURATED_QUERIES = (
    "review gate",
    "durable state",
    "planning workflow",
    "subagent delegation",
    "TDD",
)


@dataclass(frozen=True)
class RetrievalEvalRow:
    repo_id: str
    query: str
    exact_hits: int
    semantic_hits: int
    exact_top: str | None
    semantic_top: str | None
    semantic_error: str | None = None


async def evaluate_retrieval(
    *,
    database_url: str | None = None,
    repo_ids: list[str] | None = None,
    queries: list[str] | None = None,
    qdrant_url: str | None = "http://localhost:6333",
    qdrant_path: str | Path | None = None,
    collection_prefix: str = "harnessgraph",
    embedding_provider_name: str | None = None,
    embedding_dimension: int | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    mode: SearchMode = "hybrid",
    limit: int = 5,
) -> list[RetrievalEvalRow]:
    engine = create_engine(get_database_url(database_url))
    sessionmaker = create_sessionmaker(engine)
    selected_queries = queries or list(CURATED_QUERIES)
    client = create_qdrant_client(url=qdrant_url, path=qdrant_path)
    resolved_embedding_provider = embedding_provider or create_embedding_provider(embedding_provider_name, dimension=embedding_dimension)
    try:
        async with sessionmaker() as session:
            repos = await _load_repos(session, repo_ids)
            if not repos:
                raise ValueError("No repositories are registered for retrieval evaluation.")
            rows: list[RetrievalEvalRow] = []
            for repo in repos:
                repo_path = Path(repo.local_path)
                for query in selected_queries:
                    exact_hits = search_repo_exact(repo.repo_id, repo_path, query, limit=limit)
                    try:
                        semantic_hits = search_semantic(
                            client=client,
                            embedding_provider=resolved_embedding_provider,
                            repo_id=repo.repo_id,
                            query=query,
                            mode=mode,
                            limit=limit,
                            collection_prefix=collection_prefix,
                        )
                        rows.append(
                            RetrievalEvalRow(
                                repo_id=repo.repo_id,
                                query=query,
                                exact_hits=len(exact_hits),
                                semantic_hits=len(semantic_hits),
                                exact_top=_format_exact_top(exact_hits),
                                semantic_top=_format_semantic_top(semantic_hits),
                            )
                        )
                    except QdrantUnavailableError as exc:
                        rows.append(
                            RetrievalEvalRow(
                                repo_id=repo.repo_id,
                                query=query,
                                exact_hits=len(exact_hits),
                                semantic_hits=0,
                                exact_top=_format_exact_top(exact_hits),
                                semantic_top=None,
                                semantic_error=str(exc),
                            )
                        )
            return rows
    finally:
        await engine.dispose()


def render_retrieval_eval(rows: list[RetrievalEvalRow]) -> str:
    lines = [
        "Retrieval evaluation",
        "",
        "| Repo | Query | Exact | Semantic | Exact Top | Semantic Top | Status |",
        "| --- | --- | ---: | ---: | --- | --- | --- |",
    ]
    for row in rows:
        status_text = _escape_table(row.semantic_error or "ok")
        lines.append(
            "| "
            f"`{_escape_table(row.repo_id)}` | "
            f"{_escape_table(row.query)} | "
            f"{row.exact_hits} | "
            f"{row.semantic_hits} | "
            f"{_escape_table(row.exact_top or '-')} | "
            f"{_escape_table(row.semantic_top or '-')} | "
            f"{status_text} |"
        )
    return "\n".join(lines).rstrip() + "\n"


async def _load_repos(session: AsyncSession, repo_ids: list[str] | None) -> list[Repo]:
    if repo_ids:
        result = await session.scalars(select(Repo).where(Repo.repo_id.in_(repo_ids)).order_by(Repo.repo_id))
    else:
        result = await session.scalars(select(Repo).order_by(Repo.repo_id))
    return list(result)


def _format_exact_top(hits: list[ExactSearchHit]) -> str | None:
    if not hits:
        return None
    first = hits[0]
    return f"{first.path}:{first.line_start}"


def _format_semantic_top(hits: list[SemanticSearchResult]) -> str | None:
    if not hits:
        return None
    first = hits[0]
    payload = first.payload
    path = payload.get("path")
    line_start = payload.get("line_start")
    chunk_type = payload.get("chunk_type")
    if isinstance(path, str) and isinstance(line_start, int):
        return f"{path}:{line_start} ({chunk_type})"
    return None


def _escape_table(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")
