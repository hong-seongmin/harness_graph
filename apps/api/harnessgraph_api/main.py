from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.harnessgraph_api.config import Settings, get_settings
from apps.api.harnessgraph_api.lifespan import lifespan
from apps.api.harnessgraph_api.middleware import DemoPolicyMiddleware
from apps.api.harnessgraph_api.routes import (
    artifacts,
    ask,
    compare,
    dashboard,
    demo,
    evidence,
    graph,
    health,
    rag,
    reports,
    repos,
    runs,
    search,
    version,
    websockets,
)
from harnessgraph import __version__


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    app = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(DemoPolicyMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_origin_regex=resolved_settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(version.router)
    app.include_router(repos.router)
    app.include_router(runs.router)
    app.include_router(artifacts.router)
    app.include_router(evidence.router)
    app.include_router(search.router)
    app.include_router(ask.router)
    app.include_router(demo.router)
    app.include_router(dashboard.router)
    app.include_router(compare.router)
    app.include_router(reports.router)
    app.include_router(rag.router)
    app.include_router(graph.router)
    app.include_router(websockets.router)
    return app


app = create_app()
