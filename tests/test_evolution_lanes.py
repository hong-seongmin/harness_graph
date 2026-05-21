from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from apps.api.harnessgraph_api.services.artifacts import store_json_artifact
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Repo, create_engine, create_sessionmaker, init_database
from harnessgraph.operation_projection import OPERATION_PROJECTION_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"


def copy_git_fixture(tmp_path: Path) -> Path:
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    subprocess.run(["git", "init"], cwd=repo_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.email", "test@example.test"], cwd=repo_path, check=True)
    subprocess.run(["git", "config", "user.name", "harnessGraph Test"], cwd=repo_path, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial fixture"], cwd=repo_path, check=True, capture_output=True, text=True)
    return repo_path


def git_status(repo_path: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_path), "status", "--short"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_evolution_lanes_api_returns_tracks_and_preserves_worktree(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    before_status = git_status(repo_path)
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        response = client.get("/api/repos/fixture-oh-my-codex/evolution-lanes")
        events_response = client.get("/api/repos/fixture-oh-my-codex/evolution-events?limit=5")

    assert created.status_code == 201
    assert response.status_code == 200
    body = response.json()
    assert body["repo_id"] == "fixture-oh-my-codex"
    assert body["granularity"] in {"day", "week", "month"}
    assert body["coverage"]["source"] == "live_git"
    assert body["coverage"]["analyzed_commit_count"] >= 1
    assert body["coverage"]["history_truncated"] is False
    assert {track["id"] for track in body["tracks"]} == {
        "skills",
        "commands",
        "workflows",
        "hooks",
        "plugin_surfaces",
        "docs_policy",
    }
    assert body["events"] == []
    assert body["commits"] == []
    assert sum(track["count"] for track in body["tracks"]) > 0
    assert any(track["count"] > 0 and track["buckets"] for track in body["tracks"])
    populated_bucket = next(
        bucket for track in body["tracks"] for bucket in track["buckets"] if bucket["count"] > 0
    )
    assert populated_bucket["commit_count"] >= 1
    assert populated_bucket["event_ids"] == []
    assert populated_bucket["sample_event_ids"]
    assert populated_bucket["sample_subjects"]
    assert events_response.status_code == 200
    assert events_response.json()["events"]
    assert body["stages"]
    assert git_status(repo_path) == before_status


def test_evolution_lanes_match_operations_by_exact_path_only(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))
    asyncio.run(seed_exact_path_artifacts(database_url, artifact_root, repo_path))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=artifact_root,
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        body = client.get("/api/repos/fixture-oh-my-codex/evolution-events").json()

    matched_events = [
        event
        for event in body["events"]
        if event["path"] == "skills/review/SKILL.md" and event["impact"]["affected_operations"]
    ]
    assert matched_events
    assert all(operation["id"] for event in matched_events for operation in event["impact"]["affected_operations"])
    added_events = [event for event in matched_events if str(event["status"]).startswith("A")]
    modified_events = [event for event in matched_events if str(event["status"]).startswith(("M", "R", "C"))]
    if added_events:
        assert any(event["impact"]["introduced_relations"] for event in added_events)
    if modified_events:
        assert all(not event["impact"]["introduced_relations"] for event in modified_events)


def test_evolution_lanes_ignores_stale_artifact_without_coverage(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    target_file = repo_path / "skills" / "review" / "SKILL.md"
    target_file.write_text(target_file.read_text() + "\n## Follow-up\nReview one more thing.\n")
    subprocess.run(["git", "add", "."], cwd=repo_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "Tune review skill"],
        cwd=repo_path,
        check=True,
        capture_output=True,
        text=True,
    )
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))
    asyncio.run(
        seed_exact_path_artifacts(
            database_url,
            artifact_root,
            repo_path,
            evolution_payload=evolution_index_fixture(include_coverage=False),
        )
    )
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=artifact_root,
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        body = client.get("/api/repos/fixture-oh-my-codex/evolution-lanes").json()
        commits_body = client.get("/api/repos/fixture-oh-my-codex/evolution-commits").json()

    assert body["coverage"]["source"] == "live_git"
    assert body["coverage"]["artifact_reason"] == "missing coverage metadata"
    assert body["coverage"]["analyzed_commit_count"] >= 2
    assert any("missing coverage metadata" in warning for warning in body["warnings"])
    assert any(commit["subject"] == "Tune review skill" for commit in commits_body["commits"])
    assert all(commit["subject"] != "Add review skill" for commit in commits_body["commits"])


def test_evolution_snippet_uses_git_show_without_changing_worktree(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    commit_sha = subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    before_status = git_status(repo_path)
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        response = client.get(
            "/api/repos/fixture-oh-my-codex/evolution-snippet",
            params={"commit_sha": commit_sha, "path": "skills/review/SKILL.md", "status": "A"},
        )

    assert created.status_code == 201
    assert response.status_code == 200
    body = response.json()
    assert "# Review Skill" in body["snippet"]
    assert "Check every claim for evidence" in body["snippet"]
    assert git_status(repo_path) == before_status


async def seed_exact_path_artifacts(
    database_url: str,
    artifact_root: Path,
    repo_path: Path,
    *,
    evolution_payload: dict | None = None,
) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    store = ArtifactStore(artifact_root)
    try:
        async with sessionmaker() as session:
            repo = Repo(
                repo_id="fixture-oh-my-codex",
                display_name="Fixture OMX",
                local_path=str(repo_path),
                upstream_url=None,
                read_only=True,
            )
            run = AnalysisRun(
                run_id="run-evolution-lanes",
                repo_id=repo.repo_id,
                kind="analysis",
                status="succeeded",
                metadata_json={},
            )
            session.add(repo)
            session.add(run)
            await session.commit()
            evolution_artifact = await store_json_artifact(
                session,
                store,
                kind="evolution-index",
                payload=evolution_payload or evolution_index_fixture(),
                repo_id=repo.repo_id,
                run_id=run.run_id,
            )
            operation_artifact = await store_json_artifact(
                session,
                store,
                kind="operation-projection",
                payload=operation_projection_fixture(run.run_id),
                repo_id=repo.repo_id,
                run_id=run.run_id,
            )
            run.metadata_json = {
                "artifact_ids": {
                    "evolution_index": evolution_artifact.artifact_id,
                    "operation_projection": operation_artifact.artifact_id,
                }
            }
            await session.commit()
    finally:
        await engine.dispose()


def evolution_index_fixture(*, include_coverage: bool = True) -> dict:
    payload = {
        "schema_version": 1,
        "warnings": [],
        "events": [
            {
                "commit": "abc123",
                "date": "2026-05-01T00:00:00+00:00",
                "subject": "Add review skill",
                "changes": [
                    {
                        "status": "A",
                        "path": "skills/review/SKILL.md",
                        "category": "skills",
                        "event_type": "skill_added",
                    }
                ],
            },
            {
                "commit": "def456",
                "date": "2026-05-02T00:00:00+00:00",
                "subject": "Tune review skill",
                "changes": [
                    {
                        "status": "M",
                        "path": "skills/review/SKILL.md",
                        "category": "skills",
                        "event_type": "skill_modified",
                    }
                ],
            },
        ],
    }
    if include_coverage:
        payload["coverage"] = {"analyzed_commit_count": 2, "history_truncated": False, "history_limit": None}
    return payload


def operation_projection_fixture(run_id: str) -> dict:
    return {
        "schema_version": OPERATION_PROJECTION_SCHEMA_VERSION,
        "policy_version": "operation-projection.v2",
        "repo_id": "fixture-oh-my-codex",
        "run_id": run_id,
        "commit_sha": "def456",
        "source": "test",
        "summary": {},
        "quality": {},
        "warnings": [],
        "operations": [
            {
                "id": "operation-review",
                "label": "Review operation",
                "summary": "Review command enters review runtime.",
                "completeness": "complete",
                "confidence": 0.9,
                "rank": 1,
                "stage_counts": {"runtime": 1, "delegation": 1},
                "nodes": [
                    {
                        "id": "runtime-review",
                        "type": "RuntimeOperation",
                        "label": "review runtime",
                        "stage": "runtime",
                        "stage_label": "Runtime",
                        "path": "skills/review/SKILL.md",
                        "line_start": 8,
                        "line_end": 8,
                        "evidence_ids": ["evidence-runtime"],
                        "confidence": 0.9,
                        "commit_sha": "def456",
                        "metadata": {},
                    }
                ],
                "edges": [
                    {
                        "id": "edge-runtime-agent",
                        "source": "runtime-review",
                        "target": "agent-review",
                        "type": "SPAWNS",
                        "label": "spawns",
                        "source_label": "review runtime",
                        "target_label": "Review agent",
                        "source_stage": "runtime",
                        "target_stage": "delegation",
                        "path": "skills/review/SKILL.md",
                        "line_start": 8,
                        "line_end": 8,
                        "evidence_ids": ["evidence-runtime"],
                        "confidence": 0.9,
                        "detector_id": "test",
                        "display_role": "primary",
                        "metadata": {},
                    }
                ],
                "groups": [],
                "supporting_relations": [],
                "evidence_ids": ["evidence-runtime"],
                "warnings": [],
                "analyst_questions": [],
                "projection_quality": {},
            }
        ],
    }
