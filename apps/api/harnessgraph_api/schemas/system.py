from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str


class DependencyHealth(BaseModel):
    status: str
    detail: str | None = None


class DependencyHealthResponse(BaseModel):
    status: str
    dependencies: dict[str, DependencyHealth]


class VersionResponse(BaseModel):
    name: str
    version: str
