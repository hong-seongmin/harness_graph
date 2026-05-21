from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.services.usage import (
    classify_metered_capability,
    client_hash,
    daily_count,
    daily_spend_usd,
    record_usage,
    session_count,
    unlock_code_valid,
)

READ_ONLY_POST_ROUTES = {
    "/api/search/exact",
    "/api/search/graph",
    "/api/graph/query",
}

PUBLIC_BYPASS_PREFIXES = (
    "/health",
    "/api/health",
    "/api/version",
    "/api/demo",
    "/ws/",
)


class DemoPolicyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        settings: Settings = request.app.state.settings
        if not _public_policy_enabled(settings) or _bypass(request.url.path):
            return await call_next(request)

        request_payload = await _metering_payload(request)
        capability = classify_metered_capability(request.url.path, settings, request_payload)
        if (
            request.method in {"GET", "HEAD", "OPTIONS"}
            or request.url.path in READ_ONLY_POST_ROUTES
            or _read_only_investigate(request.url.path, capability)
        ):
            return await call_next(request)

        raw_code = request.headers.get("x-harnessgraph-demo-code")
        if not unlock_code_valid(raw_code, settings.demo_unlock_code_hash):
            return JSONResponse(
                {
                    "detail": "This public demo is read-only until a valid demo unlock code is supplied.",
                    "code": "demo_unlock_required",
                },
                status_code=status.HTTP_403_FORBIDDEN,
            )

        session_marker = request.headers.get("x-harnessgraph-demo-session")
        if session_marker is None and request.client is not None:
            session_marker = request.client.host
        requester_hash = client_hash(f"{client_hash(raw_code)}:{session_marker}")

        if capability is not None:
            daily_spend = await daily_spend_usd(request.app.state.sessionmaker)
            if daily_spend >= settings.daily_openai_usd_cap:
                return JSONResponse(
                    {
                        "detail": "The public demo AI quota is exhausted for today. Read-only graph, timeline, reports, and evidence remain available.",
                        "code": "demo_daily_budget_exhausted",
                    },
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            if capability.daily_limit is not None and await daily_count(request.app.state.sessionmaker, capability.name) >= capability.daily_limit:
                return JSONResponse(
                    {"detail": f"The public demo daily {capability.name} quota is exhausted.", "code": "demo_daily_limit_exhausted"},
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            if (
                capability.per_session_limit is not None
                and await session_count(request.app.state.sessionmaker, capability.name, requester_hash) >= capability.per_session_limit
            ):
                return JSONResponse(
                    {"detail": f"The public demo session {capability.name} quota is exhausted.", "code": "demo_session_limit_exhausted"},
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )

        response = await call_next(request)
        if capability is not None and response.status_code < 500:
            metadata = {"method": request.method}
            run_id = getattr(request.state, "harnessgraph_run_id", None)
            if isinstance(run_id, str) and run_id:
                metadata["run_id"] = run_id
            if capability.name == "report":
                metadata["phase"] = "reserved"
            await record_usage(
                sessionmaker=request.app.state.sessionmaker,
                route=request.url.path,
                capability=capability,
                status_code=response.status_code,
                client_hash=requester_hash,
                metadata=metadata,
            )
        return response


def _public_policy_enabled(settings: Settings) -> bool:
    return settings.demo_mode.lower() == "public" or settings.public_read_only


def _bypass(path: str) -> bool:
    return any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in PUBLIC_BYPASS_PREFIXES)


def _read_only_investigate(path: str, capability: object | None) -> bool:
    return path == "/api/search/investigate" and capability is None


async def _metering_payload(request: Request) -> dict[str, Any] | None:
    if request.method != "POST" or request.url.path != "/api/search/investigate":
        return None
    try:
        payload = await request.json()
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None
