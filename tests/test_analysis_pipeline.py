from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from harnessgraph.db import (
    AnalysisSnapshot,
    CanonicalEntity,
    CanonicalRelation,
    EvidenceLink,
    create_engine,
    create_sessionmaker,
    init_database,
)
from harnessgraph.operation_projection import OPERATION_PROJECTION_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'analysis.db'}"


def copy_git_fixture(tmp_path: Path) -> Path:
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    subprocess.run(["git", "init"], cwd=repo_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.email", "test@example.test"], cwd=repo_path, check=True)
    subprocess.run(["git", "config", "user.name", "harnessGraph Test"], cwd=repo_path, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial fixture"], cwd=repo_path, check=True, capture_output=True, text=True)
    return repo_path


def run_worker_once(
    tmp_path: Path,
    database_url: str,
    artifact_root: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["HARNESSGRAPH_DATABASE_URL"] = database_url
    env["HARNESSGRAPH_ARTIFACT_ROOT"] = str(artifact_root)
    env["HARNESSGRAPH_ROOT"] = str(tmp_path)
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "harnessgraph.cli", "worker", "run-once"],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )


async def canonical_storage_counts(database_url: str) -> dict[str, int]:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            return {
                "analysis_snapshots": int(await session.scalar(select(func.count()).select_from(AnalysisSnapshot)) or 0),
                "canonical_entities": int(await session.scalar(select(func.count()).select_from(CanonicalEntity)) or 0),
                "canonical_relations": int(await session.scalar(select(func.count()).select_from(CanonicalRelation)) or 0),
                "evidence_links": int(await session.scalar(select(func.count()).select_from(EvidenceLink)) or 0),
            }
    finally:
        await engine.dispose()


def test_analyze_run_worker_artifacts_reports_and_websocket(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))

    app = create_app(Settings(database_url=database_url, artifact_root=artifact_root))

    with TestClient(app) as client:
        created_repo = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        assert created_repo.status_code == 201

        queued = client.post("/api/repos/fixture-oh-my-codex/analyze")
        assert queued.status_code == 202
        run_id = queued.json()["run_id"]
        assert queued.json()["status"] == "queued"

        worker = run_worker_once(tmp_path, database_url, artifact_root)
        assert worker.returncode == 0, worker.stderr
        assert f"processed run: {run_id}" in worker.stdout

        run = client.get(f"/api/runs/{run_id}")
        assert run.status_code == 200
        run_body = run.json()
        assert run_body["status"] == "succeeded"

        resumed = client.post(f"/api/runs/{run_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "succeeded"

        events = client.get(f"/api/runs/{run_id}/events")
        assert events.status_code == 200
        event_types = [event["event_type"] for event in events.json()]
        assert "run_queued" in event_types
        assert "run_started" in event_types
        assert "run_succeeded" in event_types
        assert "workflow_node_update" in event_types
        assert "started" in event_types
        assert "completed" in event_types
        assert "artifact_created" in event_types
        assert "evidence_linked" in event_types
        assert event_types.count("step_succeeded") >= 6

        state_response = client.get(f"/api/runs/{run_id}/state")
        assert state_response.status_code == 200
        workflow_state = state_response.json()["state"]
        assert workflow_state["schema_version"] == 1
        assert workflow_state["run_id"] == run_id
        assert workflow_state["task_type"] == "analysis"
        assert workflow_state["target_repo_ids"] == ["fixture-oh-my-codex"]
        assert {
            "file_index",
            "entity_index",
            "evolution_index",
            "canonical_entity_index",
            "canonical_relation_index",
            "graph_projection_index",
            "operation_index",
            "operation_projection",
            "document_chunks",
            "report_index",
            "evidence_check",
        } <= set(
            workflow_state["artifact_refs"]
        )
        assert "workflow_map" in workflow_state["artifact_refs"]
        assert "files" not in workflow_state
        assert "entities" not in workflow_state
        assert "chunks" not in workflow_state
        assert all(isinstance(value, str) for value in workflow_state["artifact_refs"].values())

        report_dir = tmp_path / "reports" / "fixture-oh-my-codex"
        assert (report_dir / "file-map.md").exists()
        assert (report_dir / "entity-map.md").exists()
        assert (report_dir / "workflow-map.md").exists()
        assert (report_dir / "evolution-timeline.md").exists()
        assert "Review Skill" in (report_dir / "entity-map.md").read_text(encoding="utf-8")
        assert "Review Workflow" in (report_dir / "workflow-map.md").read_text(encoding="utf-8")

        artifact_ids = run_body["metadata_json"]["artifact_ids"]
        artifact = client.get(f"/api/artifacts/{artifact_ids['entity_index']}")
        assert artifact.status_code == 200
        entity_content = artifact.json()["content"]
        assert entity_content["entity_count"] > 0
        workflow_steps = [entity for entity in entity_content["entities"] if entity["entity_type"] == "workflow_step"]
        assert workflow_steps
        assert all(entity["evidence_ref"] for entity in entity_content["entities"])

        evidence = client.get(f"/api/evidence/{workflow_steps[0]['evidence_ref']}")
        assert evidence.status_code == 200
        assert evidence.json()["snippet"]

        projection = client.get("/api/repos/fixture-oh-my-codex/graph/projection?view=workflow")
        assert projection.status_code == 200
        projection_body = projection.json()
        assert projection_body["run_id"] == run_id
        assert projection_body["groups"]
        assert any(group["type"] == "workflow" for group in projection_body["groups"])
        assert any(item["evidence_id"] for group in projection_body["groups"] for item in group["items"])
        operation_map = client.get("/api/repos/fixture-oh-my-codex/operation-map")
        assert operation_map.status_code == 200
        operation_body = operation_map.json()
        assert operation_body["run_id"] == run_id
        assert "nodes" in operation_body
        assert "edges" in operation_body
        assert "chains" in operation_body
        assert "flows" in operation_body
        assert "operations" in operation_body
        if operation_body["operations"]:
            first_operation_evidence = operation_body["operations"][0]["evidence_ids"][0]
        else:
            first_operation_evidence = next(item["evidence_id"] for item in operation_body["nodes"] if item["evidence_id"])
        operation_evidence = client.get(f"/api/evidence/{first_operation_evidence}")
        assert operation_evidence.status_code == 200
        assert operation_evidence.json()["snippet"]
        operation_projection = client.get("/api/repos/fixture-oh-my-codex/operation-projection")
        assert operation_projection.status_code == 200
        projection_body = operation_projection.json()
        assert projection_body["schema_version"] == OPERATION_PROJECTION_SCHEMA_VERSION
        assert projection_body["policy_version"] == "operation-projection.v2"
        assert projection_body["quality"]["projection_source"] == "analysis-artifact"
        assert "MENTIONS" not in {
            edge["type"]
            for operation in projection_body["operations"]
            for edge in operation["edges"]
        }
        counts = asyncio.run(canonical_storage_counts(database_url))
        assert counts["analysis_snapshots"] == 1
        assert counts["canonical_entities"] > 0
        assert counts["canonical_relations"] > 0
        assert counts["evidence_links"] > 0

        streamed_events = []
        with client.websocket_connect(f"/ws/runs/{run_id}") as websocket:
            while True:
                try:
                    streamed_events.append(websocket.receive_json())
                except WebSocketDisconnect:
                    break
        streamed_types = [event["event_type"] for event in streamed_events]
        assert "run_succeeded" in streamed_types


def test_analysis_index_dependency_failures_preserve_artifact_state(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))

    app = create_app(Settings(database_url=database_url, artifact_root=artifact_root))

    with TestClient(app) as client:
        created_repo = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        assert created_repo.status_code == 201
        queued = client.post("/api/repos/fixture-oh-my-codex/analyze")
        assert queued.status_code == 202
        run_id = queued.json()["run_id"]

        worker = run_worker_once(
            tmp_path,
            database_url,
            artifact_root,
            {
                "HARNESSGRAPH_WORKER_ENABLE_INDEXES": "1",
                "HARNESSGRAPH_QDRANT_URL": "http://127.0.0.1:1",
                "HARNESSGRAPH_NEO4J_URI": "bolt://127.0.0.1:1",
                "HARNESSGRAPH_NEO4J_USER": "neo4j",
                "HARNESSGRAPH_NEO4J_PASSWORD": "neo4j",
            },
        )
        assert worker.returncode == 0, worker.stderr

        run = client.get(f"/api/runs/{run_id}")
        assert run.status_code == 200
        assert run.json()["status"] == "succeeded"
        state = client.get(f"/api/runs/{run_id}/state").json()["state"]
        assert "file_index" in state["artifact_refs"]
        assert "entity_index" in state["artifact_refs"]
        qdrant_outcomes = [*state["errors"], *state["decision_log"]]
        assert any(
            "Qdrant indexing failed" in outcome or "skipped qdrant indexing" in outcome
            for outcome in qdrant_outcomes
        )
        assert any("Neo4j graph import failed" in error for error in state["errors"])
        assert all(isinstance(value, str) for value in state["artifact_refs"].values())
        events = client.get(f"/api/runs/{run_id}/events").json()
        failed_steps = [event for event in events if event["event_type"] == "failed"]
        qdrant_step_events = [
            event
            for event in events
            if event["payload_json"].get("node") == "index_qdrant" or event["payload_json"].get("step") == "index_qdrant"
        ]
        assert any(event["event_type"] in {"failed", "step_skipped"} for event in qdrant_step_events)
        assert any(event["payload_json"].get("node") == "upsert_neo4j" for event in failed_steps)
