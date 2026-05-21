from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from fastapi.exceptions import HTTPException

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import get_app_settings
from apps.api.harnessgraph_api.schemas.demo import DemoStatusResponse, DemoUnlockRequest, DemoUnlockResponse
from apps.api.harnessgraph_api.services.usage import daily_spend_usd, unlock_code_valid

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.get("/status", response_model=DemoStatusResponse)
async def demo_status(request: Request, settings: Settings = Depends(get_app_settings)) -> DemoStatusResponse:
    used = await daily_spend_usd(request.app.state.sessionmaker)
    read_only = settings.demo_mode.lower() == "public" or settings.public_read_only
    unlocked = unlock_code_valid(request.headers.get("x-harnessgraph-demo-code"), settings.demo_unlock_code_hash)
    return DemoStatusResponse(
        mode=settings.demo_mode,
        read_only=read_only,
        unlocked=unlocked,
        daily_openai_usd_cap=settings.daily_openai_usd_cap,
        daily_openai_usd_used=used,
        capabilities=_capabilities(settings, used, unlocked=unlocked),
    )


@router.post("/unlock", response_model=DemoUnlockResponse)
async def demo_unlock(
    request: DemoUnlockRequest,
    http_request: Request,
    settings: Settings = Depends(get_app_settings),
) -> DemoUnlockResponse:
    if not unlock_code_valid(request.code, settings.demo_unlock_code_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid demo unlock code.")
    used = await daily_spend_usd(http_request.app.state.sessionmaker)
    return DemoUnlockResponse(
        unlocked=True,
        message="AI demo access unlocked for this browser tab.",
        capabilities=_capabilities(settings, used, unlocked=True),
    )


def _capabilities(settings: Settings, used: float, *, unlocked: bool) -> dict[str, str]:
    ai_status = "available" if unlocked and used < settings.daily_openai_usd_cap else "locked"
    if used >= settings.daily_openai_usd_cap:
        ai_status = "quota_exhausted"
    return {
        "read_only": "available",
        "exact_search": "available",
        "graph": "available",
        "timeline": "available",
        "semantic_search": ai_status,
        "ask": ai_status,
        "report_regeneration": ai_status,
    }
