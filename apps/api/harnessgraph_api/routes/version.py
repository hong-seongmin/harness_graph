from __future__ import annotations

from fastapi import APIRouter

from apps.api.harnessgraph_api.schemas.system import VersionResponse
from apps.api.harnessgraph_api.services.system import build_version_response

router = APIRouter(tags=["system"])


@router.get("/api/version", response_model=VersionResponse)
async def version() -> VersionResponse:
    return build_version_response()
