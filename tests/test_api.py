from __future__ import annotations

import asyncio
import hashlib
import shutil
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.harnessgraph_api.config import Settings, get_settings
from apps.api.harnessgraph_api.main import create_app
from apps.api.harnessgraph_api.services.artifacts import store_json_artifact
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import (
    AnalysisEvent,
    AnalysisRun,
    Evidence,
    Repo,
    WorkerHeartbeat,
    create_engine,
    create_sessionmaker,
    init_database,
    utc_now,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def sqlite_url(tmp_path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'harnessgraph-test.db'}"


def test_health_endpoint_returns_ok() -> None:
    get_settings.cache_clear()
    app = create_app(Settings())

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_health_endpoint_returns_ok() -> None:
    get_settings.cache_clear()
    app = create_app(Settings())

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_demo_policy_responses_include_cors_headers() -> None:
    settings = Settings(
        demo_mode="public",
        public_read_only=True,
        demo_unlock_code_hash=hashlib.sha256(b"test-demo-code").hexdigest(),
        cors_origins=["https://public-demo.example"],
        cors_origin_regex=None,
    )
    test_app = create_app(settings)

    with TestClient(test_app) as client:
        response = client.post(
            "/api/search/semantic",
            headers={"Origin": "https://public-demo.example"},
            json={"repo_id": "superpowers", "query": "subagent"},
        )

    assert response.status_code == 403
    assert response.headers["access-control-allow-origin"] == "https://public-demo.example"
    assert response.json()["code"] == "demo_unlock_required"


def test_dependency_health_endpoint_reports_services(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    class FakeNeo4jClient:
        def run(self, _cypher: str, **_parameters):
            return [{"ok": 1}]

        def close(self) -> None:
            return None

    with TestClient(app) as client:
        app.state.neo4j_client = FakeNeo4jClient()
        response = client.get("/api/health/dependencies")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["qdrant"]["status"] == "ok"
    assert body["dependencies"]["neo4j"]["status"] == "ok"
    assert body["dependencies"]["embedding_provider"]["status"] == "unavailable"
    assert "worker" in body["dependencies"]


def test_dependency_health_endpoint_reports_openai_model_settings(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
            embedding_provider="openai",
            openai_embedding_model="text-embedding-3-small",
            llm_provider="openai",
            llm_model="gpt-5-nano",
            llm_classifier_enabled=True,
            report_agent_mode="deepagents",
            report_model="gpt-5-nano",
            report_critic_model="gpt-4.1-nano",
        )
    )

    class FakeNeo4jClient:
        def run(self, _cypher: str, **_parameters):
            return [{"ok": 1}]

        def close(self) -> None:
            return None

    with TestClient(app) as client:
        app.state.neo4j_client = FakeNeo4jClient()
        response = client.get("/api/health/dependencies")

    assert response.status_code == 200
    dependencies = response.json()["dependencies"]
    assert dependencies["embedding_provider"]["status"] == "ok"
    assert "openai:text-embedding-3-small" in dependencies["embedding_provider"]["detail"]
    assert dependencies["llm_provider"]["status"] == "ok"
    assert "openai:gpt-5-nano" in dependencies["llm_provider"]["detail"]
    assert dependencies["report_agent"] == {
        "status": "ok",
        "detail": (
            "deepagents:gpt-5-nano critic:gpt-4.1-nano "
            "routes(surface:gpt-5-nano, behavior:gpt-5-mini, implication:gpt-5-mini, "
            "writer:gpt-5-mini, checker:gpt-5-nano)"
        ),
    }


def test_dependency_health_uses_worker_heartbeat_instead_of_latest_event(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    asyncio.run(seed_fresh_worker_heartbeat_with_stale_event(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    class FakeNeo4jClient:
        def run(self, _cypher: str, **_parameters):
            return [{"ok": 1}]

        def close(self) -> None:
            return None

    with TestClient(app) as client:
        app.state.neo4j_client = FakeNeo4jClient()
        response = client.get("/api/health/dependencies")

    assert response.status_code == 200
    worker = response.json()["dependencies"]["worker"]
    assert worker["status"] == "ok"
    assert "Worker heartbeat" in worker["detail"]
    assert "Latest event" not in worker["detail"]


async def seed_fresh_worker_heartbeat_with_stale_event(database_url: str) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    now = utc_now()
    try:
        async with sessionmaker() as session:
            session.add(
                AnalysisRun(
                    run_id="old-run",
                    repo_id=None,
                    kind="analysis",
                    status="succeeded",
                    metadata_json={},
                    created_at=now - timedelta(hours=8),
                    updated_at=now - timedelta(hours=8),
                )
            )
            session.add(
                AnalysisEvent(
                    event_id="old-event",
                    run_id="old-run",
                    sequence=1,
                    event_type="run.completed",
                    message="old event",
                    payload_json={},
                    created_at=now - timedelta(hours=8),
                )
            )
            session.add(
                WorkerHeartbeat(
                    worker_id="test-worker",
                    hostname="test-host",
                    pid=123,
                    last_seen_at=now,
                    metadata_json={"state": "idle"},
                )
            )
            await session.commit()
    finally:
        await engine.dispose()


def test_worker_heartbeat_record_upserts_idle_state(tmp_path) -> None:
    from harnessgraph.worker import record_worker_heartbeat

    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))

    async def exercise() -> WorkerHeartbeat | None:
        engine = create_engine(database_url)
        sessionmaker = create_sessionmaker(engine)
        try:
            await record_worker_heartbeat(sessionmaker, "test-worker", state="polling")
            await record_worker_heartbeat(
                sessionmaker,
                "test-worker",
                state="idle",
                last_processed_run_id="run-1",
            )
            async with sessionmaker() as session:
                return await session.get(WorkerHeartbeat, "test-worker")
        finally:
            await engine.dispose()

    heartbeat = asyncio.run(exercise())

    assert heartbeat is not None
    assert heartbeat.metadata_json == {"state": "idle", "last_processed_run_id": "run-1"}


def test_version_endpoint_returns_package_version() -> None:
    get_settings.cache_clear()
    app = create_app(Settings())

    with TestClient(app) as client:
        response = client.get("/api/version")

    assert response.status_code == 200
    assert response.json() == {"name": "harnessgraph", "version": "0.0.0"}


def test_repo_create_list_and_get(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-repo"
    repo_path.mkdir()
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-repo",
                "display_name": "Fixture Repo",
                "local_path": str(repo_path),
            },
        )
        listed = client.get("/api/repos")
        fetched = client.get("/api/repos/fixture-repo")

    assert created.status_code == 201
    assert created.json()["repo_id"] == "fixture-repo"
    assert created.json()["read_only"] is True
    assert listed.status_code == 200
    assert [repo["repo_id"] for repo in listed.json()] == ["fixture-repo"]
    assert fetched.status_code == 200
    assert fetched.json()["display_name"] == "Fixture Repo"


def test_repo_readiness_reports_registered_but_unindexed_repo(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-repo"
    repo_path.mkdir()
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    class FakeNeo4jClient:
        def run(self, _cypher: str, **_parameters):
            return [{"node_count": 0, "edge_count": 0}]

        def close(self) -> None:
            return None

    with TestClient(app) as client:
        app.state.neo4j_client = FakeNeo4jClient()
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-repo",
                "display_name": "Fixture Repo",
                "local_path": str(repo_path),
            },
        )
        readiness = client.get("/api/repos/fixture-repo/readiness")

    assert created.status_code == 201
    assert readiness.status_code == 200
    body = readiness.json()
    assert body["analysis"]["status"] == "not_started"
    assert body["repo_path_exists"] is True
    assert body["qdrant"]["status"] == "missing"
    assert body["neo4j"]["status"] == "missing"
    assert body["search_modes"]["exact"] == {"enabled": True, "reason": None}
    assert body["search_modes"]["semantic"]["enabled"] is False
    assert body["search_modes"]["semantic"]["reason"] == "semantic_index_missing"
    assert body["search_modes"]["graph"]["reason"] == "graph_index_missing"


def test_repo_create_from_github_url_clones_to_cache(tmp_path, monkeypatch) -> None:
    database_url = sqlite_url(tmp_path)
    repo_cache_root = tmp_path / "repos"
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            repo_cache_root=repo_cache_root,
        )
    )

    clone_calls = []

    def fake_clone(upstream_url: str, local_path: Path) -> None:
        clone_calls.append((upstream_url, local_path))
        local_path.mkdir(parents=True)

    monkeypatch.setattr("apps.api.harnessgraph_api.services.repos._clone_repo", fake_clone)

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={"upstream_url": "https://github.com/yeachan-heo/oh-my-claudecode"},
        )

    assert created.status_code == 201
    body = created.json()
    assert body["repo_id"] == "oh-my-claudecode"
    assert body["display_name"] == "Oh My Claudecode"
    assert body["local_path"] == str((repo_cache_root / "oh-my-claudecode").resolve())
    assert body["upstream_url"] == "https://github.com/yeachan-heo/oh-my-claudecode.git"
    assert clone_calls == [
        (
            "https://github.com/yeachan-heo/oh-my-claudecode.git",
            (repo_cache_root / "oh-my-claudecode").resolve(),
        )
    ]


def test_repo_create_rejects_non_github_url_without_local_path(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post("/api/repos", json={"upstream_url": "https://example.test/repo"})

    assert created.status_code == 400
    assert "GitHub" in created.json()["detail"]


def test_search_investigation_crud(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    payload = {
        "title": "delegation notes",
        "repo_id": "oh-my-codex",
        "query": "delegation",
        "mode": "all",
        "filters_json": {"result_type": ["semantic"]},
        "selected_results_json": [
            {
                "source": "semantic",
                "result_type": "semantic_chunk",
                "evidence_id": "evidence-1",
                "evidence_ids": ["evidence-1"],
                "repo_id": "oh-my-codex",
                "path": "skills/code-review/SKILL.md",
                "line_start": 68,
                "line_end": 120,
                "label": "Agent Delegation",
                "score": 4.2,
                "entity_id": "skills/code-review/SKILL.md:68",
            }
        ],
    }

    with TestClient(app) as client:
        created = client.post("/api/search/investigations", json=payload)
        investigation_id = created.json()["investigation_id"]
        listed = client.get("/api/search/investigations?repo_id=oh-my-codex")
        fetched = client.get(f"/api/search/investigations/{investigation_id}")
        updated = client.patch(
            f"/api/search/investigations/{investigation_id}",
            json={"title": "delegation review", "selected_results_json": []},
        )
        deleted = client.delete(f"/api/search/investigations/{investigation_id}")
        missing = client.get(f"/api/search/investigations/{investigation_id}")

    assert created.status_code == 201
    assert created.json()["selected_results_json"][0]["label"] == "Agent Delegation"
    assert listed.status_code == 200
    assert [item["investigation_id"] for item in listed.json()] == [investigation_id]
    assert fetched.status_code == 200
    assert updated.status_code == 200
    assert updated.json()["title"] == "delegation review"
    assert updated.json()["selected_results_json"] == []
    assert deleted.status_code == 204
    assert missing.status_code == 404


def test_repo_harness_map_endpoint_returns_analyst_lanes(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    skill_dir = repo_path / "plugins" / "oh-my-codex" / "skills" / "team"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Team",
                "",
                "Use `$team` or `omx team` to start the team runtime.",
                "The runtime starts Codex CLI workers and Claude CLI workers.",
                "Persist team state in `.omx/state/team/<team>/manifest.v2.json`.",
            ]
        ),
        encoding="utf-8",
    )
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        response = client.get("/api/repos/fixture-oh-my-codex/harness-map")

    assert created.status_code == 201
    assert response.status_code == 200
    body = response.json()
    lane_ids = {lane["id"] for lane in body["lanes"]}
    assert {"entry_surfaces", "agent_roles", "workflows", "capabilities", "evolution_signals"} <= lane_ids
    assert any(item["evidence_id"] for lane in body["lanes"] for item in lane["items"] if lane["id"] != "evolution_signals")
    assert any(item["type"] == "workflow" for lane in body["lanes"] for item in lane["items"])
    assert body["summary_cards"]


def test_repo_analyst_projection_endpoints_return_readable_views(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        brief = client.get("/api/repos/fixture-oh-my-codex/analyst-brief")
        workflows = client.get("/api/repos/fixture-oh-my-codex/workflow-sequences")
        themes = client.get("/api/repos/fixture-oh-my-codex/evolution-themes")

    assert created.status_code == 201
    assert brief.status_code == 200
    brief_body = brief.json()
    assert brief_body["control_surfaces"]
    assert brief_body["primary_capabilities"]
    assert "workflow" in brief_body["overview"].lower()
    assert workflows.status_code == 200
    assert "sequences" in workflows.json()
    assert themes.status_code == 200
    assert "themes" in themes.json()


def test_repo_graph_workbench_endpoints_return_operation_views(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    skill_dir = repo_path / "plugins" / "oh-my-codex" / "skills" / "team"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Team",
                "",
                "Use `$team` or `omx team` to start the team runtime.",
                "The runtime starts Codex CLI workers and Claude CLI workers.",
                "Persist team state in `.omx/state/team/<team>/manifest.v2.json`.",
            ]
        ),
        encoding="utf-8",
    )
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        start_map = client.get("/api/repos/fixture-oh-my-codex/start-map")
        system_map = client.get("/api/repos/fixture-oh-my-codex/system-map")
        operation_id = start_map.json()["starts"][0]["operation_id"]
        canvas = client.get(f"/api/repos/fixture-oh-my-codex/operation-canvas?operation_id={operation_id}&depth=2")
        trace = client.get(f"/api/repos/fixture-oh-my-codex/evidence-trace?operation_id={operation_id}")
        stages = client.get("/api/repos/fixture-oh-my-codex/evolution-stages")

    assert created.status_code == 201
    assert start_map.status_code == 200
    assert start_map.json()["starts"]
    assert start_map.json()["starts"][0]["connected_counts"]["evidence_refs"] >= 1
    assert system_map.status_code == 200
    assert {cluster["id"] for cluster in system_map.json()["clusters"]} >= {"entry", "capability", "runtime"}
    assert canvas.status_code == 200
    assert canvas.json()["operation"]["id"] == operation_id
    assert canvas.json()["nodes"]
    assert canvas.json()["edges"]
    assert trace.status_code == 200
    assert trace.json()["steps"]
    assert any(step["evidence_id"] for step in trace.json()["steps"])
    assert stages.status_code == 200
    assert "stages" in stages.json()


def test_write_endpoints_are_open_in_local_api(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "accepted"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Accepted\n\nReview gate docs.\n", encoding="utf-8")
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        accepted = client.post(
            "/api/repos",
            json={"repo_id": "accepted", "local_path": str(repo_path)},
        )
        read_only_search = client.post("/api/search/exact", json={"repo_id": "accepted", "query": "review gate"})
        read_only_graphrag = client.post(
            "/api/search/graphrag",
            json={"repo_id": "accepted", "query": "review gate"},
        )
        read_only_rag = client.post(
            "/api/rag/retrieve",
            json={"repo_id": "accepted", "query": "review gate"},
        )

    assert accepted.status_code == 201
    assert read_only_search.status_code == 200
    assert read_only_search.json()["hits"]
    assert read_only_search.headers["deprecation"] == "true"
    assert read_only_search.headers["x-harnessgraph-deprecated"] == "use /api/search/investigate"
    assert read_only_graphrag.status_code != 401
    assert read_only_rag.status_code != 401


def test_public_demo_policy_blocks_write_endpoints_without_unlock(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "accepted"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Accepted\n\nReview gate docs.\n", encoding="utf-8")
    code_hash = hashlib.sha256(b"reviewer-code").hexdigest()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            demo_mode="public",
            public_read_only=True,
            demo_unlock_code_hash=code_hash,
        )
    )

    with TestClient(app) as client:
        blocked = client.post("/api/repos", json={"repo_id": "accepted", "local_path": str(repo_path)})
        unlocked = client.post(
            "/api/repos",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={"repo_id": "accepted", "local_path": str(repo_path)},
        )
        exact = client.post("/api/search/exact", json={"repo_id": "accepted", "query": "review gate"})
        ask_blocked = client.post("/api/ask", json={"repo_id": "accepted", "question": "Review gate?"})

    assert blocked.status_code == 403
    assert blocked.json()["code"] == "demo_unlock_required"
    assert unlocked.status_code == 201
    assert exact.status_code == 200
    assert ask_blocked.status_code == 403


def test_public_demo_policy_enforces_daily_ai_budget(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    code_hash = hashlib.sha256(b"reviewer-code").hexdigest()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            demo_mode="public",
            public_read_only=True,
            demo_unlock_code_hash=code_hash,
            daily_openai_usd_cap=0,
        )
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/ask",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={"question": "How does Team execute?"},
        )

    assert response.status_code == 429
    assert response.json()["code"] == "demo_daily_budget_exhausted"


def test_demo_status_reflects_unlock_header(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    code_hash = hashlib.sha256(b"reviewer-code").hexdigest()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            demo_mode="public",
            public_read_only=True,
            demo_unlock_code_hash=code_hash,
        )
    )

    with TestClient(app) as client:
        locked = client.get("/api/demo/status")
        unlocked = client.get("/api/demo/status", headers={"X-HarnessGraph-Demo-Code": "reviewer-code"})

    assert locked.status_code == 200
    assert locked.json()["unlocked"] is False
    assert locked.json()["capabilities"]["ask"] == "locked"
    assert unlocked.status_code == 200
    assert unlocked.json()["unlocked"] is True
    assert unlocked.json()["capabilities"]["ask"] == "available"


def test_public_demo_policy_uses_configured_price_table(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    code_hash = hashlib.sha256(b"reviewer-code").hexdigest()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            demo_mode="public",
            public_read_only=True,
            demo_unlock_code_hash=code_hash,
            openai_price_table_json={"ask": 0.75},
        )
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/ask",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={"question": "How does Team execute?"},
        )
        status_response = client.get("/api/demo/status")

    assert response.status_code in {200, 400, 422}
    assert status_response.status_code == 200
    assert status_response.json()["daily_openai_usd_used"] == 0.75


async def seed_run(database_url: str) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        session.add(AnalysisRun(run_id="run-1", repo_id=None, kind="ingest", status="running"))
        session.add(
            AnalysisEvent(
                event_id="event-1",
                run_id="run-1",
                sequence=1,
                event_type="started",
                message="Run started.",
                payload_json={"step": "start"},
            )
        )
        await session.commit()
    await engine.dispose()


def test_runs_and_events_endpoints(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    asyncio.run(seed_run(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        runs = client.get("/api/runs")
        run = client.get("/api/runs/run-1")
        events = client.get("/api/runs/run-1/events")

    assert runs.status_code == 200
    assert runs.json()[0]["run_id"] == "run-1"
    assert run.status_code == 200
    assert run.json()["status"] == "running"
    assert events.status_code == 200
    assert events.json()[0]["message"] == "Run started."


async def seed_json_artifact(database_url: str, artifact_root) -> str:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        artifact = await store_json_artifact(
            session,
            ArtifactStore(artifact_root),
            kind="test-json",
            payload={"hello": "world"},
        )
        artifact_id = artifact.artifact_id
    await engine.dispose()
    return artifact_id


def test_artifact_write_and_read_endpoint(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))
    artifact_id = asyncio.run(seed_json_artifact(database_url, artifact_root))
    app = create_app(Settings(database_url=database_url, artifact_root=artifact_root))

    with TestClient(app) as client:
        response = client.get(f"/api/artifacts/{artifact_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["artifact"]["artifact_id"] == artifact_id
    assert body["artifact"]["sha256"]
    assert body["content"] == {"hello": "world"}


async def seed_evidence(database_url: str, repo_path) -> str:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    evidence_id = "evidence-fixture"
    async with sessionmaker() as session:
        session.add(
            Repo(
                repo_id="fixture-repo",
                display_name="Fixture Repo",
                local_path=str(repo_path),
                read_only=True,
            )
        )
        session.add(
            Evidence(
                evidence_id=evidence_id,
                repo_id="fixture-repo",
                source_path="README.md",
                start_line=1,
                end_line=2,
                evidence_kind="readme",
                metadata_json={"name": "README"},
            )
        )
        await session.commit()
    await engine.dispose()
    return evidence_id


def test_evidence_endpoint_reads_source_snippet(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-repo"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Fixture\n\nDocumented repo.\n", encoding="utf-8")
    asyncio.run(init_database(database_url))
    evidence_id = asyncio.run(seed_evidence(database_url, repo_path))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        response = client.get(f"/api/evidence/{evidence_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["evidence_id"] == evidence_id
    assert body["path"] == "README.md"
    assert "1: # Fixture" in body["snippet"]


def test_evidence_endpoint_resolves_operation_map_fallback(tmp_path) -> None:
    database_url = sqlite_url(tmp_path)
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    asyncio.run(init_database(database_url))
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        operation_map = client.get("/api/repos/fixture-oh-my-codex/operation-map")

        assert created.status_code == 201
        assert operation_map.status_code == 200
        operation_body = operation_map.json()
        evidence_id = next(item["evidence_id"] for item in operation_body["nodes"] if item["evidence_id"])
        response = client.get(f"/api/evidence/{evidence_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["repo_id"] == "fixture-oh-my-codex"
    assert body["snippet"]
    assert body["metadata_json"]["resolution_source"] in {
        "operation-artifact",
        "operation-live-fallback",
    }
