from __future__ import annotations

from pydantic import BaseModel


class DemoStatusResponse(BaseModel):
    mode: str
    read_only: bool
    unlocked: bool = False
    daily_openai_usd_cap: float
    daily_openai_usd_used: float
    capabilities: dict[str, str]


class DemoUnlockRequest(BaseModel):
    code: str


class DemoUnlockResponse(BaseModel):
    unlocked: bool
    message: str
    capabilities: dict[str, str]
