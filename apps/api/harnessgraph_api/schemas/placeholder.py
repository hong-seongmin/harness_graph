from __future__ import annotations

from pydantic import BaseModel


class PlaceholderResponse(BaseModel):
    status: str
    route_group: str
    message: str
