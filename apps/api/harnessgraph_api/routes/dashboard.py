from __future__ import annotations

from fastapi import APIRouter, Depends
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import (
    get_app_settings,
    get_artifact_store,
    get_neo4j_client,
    get_qdrant_client,
    get_session,
    get_sessionmaker,
)
from apps.api.harnessgraph_api.schemas.dashboard import DashboardSummaryResponse
from apps.api.harnessgraph_api.services.dashboard import build_dashboard_summary
from apps.api.harnessgraph_api.services.system import build_dependency_health_response
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.neo4j_graph import GraphClient

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/analyst-summary", response_model=DashboardSummaryResponse)
async def analyst_summary(
    session: AsyncSession = Depends(get_session),
    sessionmaker: async_sessionmaker = Depends(get_sessionmaker),
    store: ArtifactStore = Depends(get_artifact_store),
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    neo4j_client: GraphClient = Depends(get_neo4j_client),
    settings: Settings = Depends(get_app_settings),
) -> DashboardSummaryResponse:
    dependency_health = await build_dependency_health_response(
        settings=settings,
        sessionmaker=sessionmaker,
        qdrant_client=qdrant_client,
        neo4j_client=neo4j_client,
    )
    return DashboardSummaryResponse(
        **await build_dashboard_summary(
            session,
            store,
            dependency_health,
        )
    )
