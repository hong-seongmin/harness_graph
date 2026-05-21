from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from harnessgraph.db import AnalysisRun, Repo
from harnessgraph.neo4j_graph import (
    GraphClient,
    GraphData,
    GraphView,
    Neo4jImportResult,
    get_repo_graph,
    get_repo_timeline,
    import_repo_graph,
    init_graph_schema,
    run_named_query,
)


async def latest_succeeded_run(session: AsyncSession, repo_id: str) -> AnalysisRun | None:
    result = await session.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.repo_id == repo_id,
            AnalysisRun.kind == "analysis",
            AnalysisRun.status == "succeeded",
        )
        .order_by(AnalysisRun.updated_at.desc())
        .limit(1)
    )
    return result.first()


async def index_repo_graph(*, session: AsyncSession, client: GraphClient, repo: Repo) -> Neo4jImportResult:
    latest_run = await latest_succeeded_run(session, repo.repo_id)
    init_graph_schema(client)
    return import_repo_graph(
        client,
        repo.repo_id,
        Path(repo.local_path),
        run_id=latest_run.run_id if latest_run else None,
    )


def repo_graph(*, client: GraphClient, repo_id: str, view: GraphView = "overview") -> GraphData:
    return get_repo_graph(client, repo_id, view=view)


def repo_timeline(*, client: GraphClient, repo_id: str) -> GraphData:
    return get_repo_timeline(client, repo_id)


def named_graph_query(*, client: GraphClient, name: str, repo_id: str | None) -> GraphData:
    return run_named_query(client, name, repo_id=repo_id)
