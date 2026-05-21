from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket
from sqlalchemy import select

from apps.api.harnessgraph_api.schemas.runs import AnalysisEventResponse
from harnessgraph.analysis import TERMINAL_STATUSES
from harnessgraph.db import AnalysisEvent, AnalysisRun

router = APIRouter(tags=["runs"])


@router.websocket("/ws/runs/{run_id}")
async def run_updates(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()
    last_sequence = 0

    while True:
        async with websocket.app.state.sessionmaker() as session:
            run = await session.get(AnalysisRun, run_id)
            if run is None:
                await websocket.send_json({"type": "error", "run_id": run_id, "message": "Run not found."})
                await websocket.close()
                return

            result = await session.scalars(
                select(AnalysisEvent)
                .where(AnalysisEvent.run_id == run_id, AnalysisEvent.sequence > last_sequence)
                .order_by(AnalysisEvent.sequence)
            )
            events = list(result)
            for event in events:
                last_sequence = max(last_sequence, event.sequence)
                await websocket.send_json(AnalysisEventResponse.model_validate(event).model_dump(mode="json"))

            if run.status in TERMINAL_STATUSES and not events:
                await websocket.close()
                return

        await asyncio.sleep(0.25)
