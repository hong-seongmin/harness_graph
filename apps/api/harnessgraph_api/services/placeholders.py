from __future__ import annotations

from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse


def placeholder(route_group: str) -> PlaceholderResponse:
    return PlaceholderResponse(
        status="placeholder",
        route_group=route_group,
        message=f"{route_group} API route group is reachable; this operation has no configured handler in the current release.",
    )
