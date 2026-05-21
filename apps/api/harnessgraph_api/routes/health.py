from __future__ import annotations

from fastapi import APIRouter, Request

from apps.api.harnessgraph_api.schemas.system import DependencyHealthResponse, HealthResponse
from apps.api.harnessgraph_api.services.system import build_dependency_health_response, build_health_response

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    return build_health_response(request.app.state.settings)


@router.get("/api/health", response_model=HealthResponse)
async def api_health(request: Request) -> HealthResponse:
    return build_health_response(request.app.state.settings)


@router.get("/api/health/dependencies", response_model=DependencyHealthResponse)
async def dependency_health(request: Request) -> DependencyHealthResponse:
    return await build_dependency_health_response(
        settings=request.app.state.settings,
        sessionmaker=request.app.state.sessionmaker,
        qdrant_client=request.app.state.qdrant_client,
        neo4j_client=request.app.state.neo4j_client,
    )
