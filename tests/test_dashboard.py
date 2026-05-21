from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from apps.api.harnessgraph_api.services.artifacts import store_json_artifact
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisEvent, AnalysisRun, Evidence, Repo, create_engine, create_sessionmaker, init_database, utc_now


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'dashboard-test.db'}"


def test_dashboard_summary_answers_analyst_questions_without_unknown_repo(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    artifact_root = tmp_path / "artifacts"
    asyncio.run(init_database(database_url))
    asyncio.run(seed_dashboard_data(database_url, artifact_root, tmp_path))
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=artifact_root,
            qdrant_url=":memory:",
            health_timeout_seconds=0.5,
        )
    )

    class FakeNeo4jClient:
        def run(self, _cypher: str, **_parameters):
            return [{"ok": 1}]

        def close(self) -> None:
            return None

    with TestClient(app) as client:
        app.state.neo4j_client = FakeNeo4jClient()
        response = client.get("/api/dashboard/analyst-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["repo_count"] == 2
    assert body["summary"]["ready_repo_count"] == 1
    assert body["dependency_issues"]
    assert any(item["name"] == "worker" for item in body["dependency_issues"])

    repo = next(item for item in body["repos"] if item["repo_id"] == "oh-my-codex")
    assert repo["operation_count"] == 2
    assert repo["complete_operation_count"] == 1
    assert repo["partial_operation_count"] == 1
    assert repo["evidence_count"] == 2
    assert repo["latest_change"]["track_id"] == "skills"

    activity_labels = [item["label"] for item in body["recent_activity"]]
    assert any(label == "Compared Oh My Codex vs Superpowers" for label in activity_labels)
    assert activity_labels.count("Compared Oh My Codex vs Superpowers") == 1
    assert "unknown repo" not in str(body).lower()
    assert "3600s" not in str(body)
    assert any("1m" in item["detail"] or "0s" in item["detail"] for item in body["recent_activity"])
    assert any("Operation map missing" in item["title"] for item in body["attention_items"])
    serialized = str(body)
    assert "StructuredHarnessReport" not in serialized
    assert "Failed to parse structured output" not in serialized
    assert "unsupported structured sections" in serialized


async def seed_dashboard_data(database_url: str, artifact_root: Path, tmp_path: Path) -> None:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    store = ArtifactStore(artifact_root)
    now = utc_now()
    async with sessionmaker() as session:
        session.add_all(
            [
                Repo(
                    repo_id="oh-my-codex",
                    display_name="Oh My Codex",
                    local_path=str(tmp_path / "oh-my-codex"),
                    read_only=True,
                ),
                Repo(
                    repo_id="superpowers",
                    display_name="Superpowers",
                    local_path=str(tmp_path / "superpowers"),
                    read_only=True,
                ),
            ]
        )
        session.add_all(
            [
                Evidence(
                    evidence_id="ev-1",
                    repo_id="oh-my-codex",
                    source_path="skills/team/SKILL.md",
                    start_line=1,
                    end_line=2,
                    evidence_kind="skill",
                    metadata_json={},
                ),
                Evidence(
                    evidence_id="ev-2",
                    repo_id="oh-my-codex",
                    source_path="skills/hud/SKILL.md",
                    start_line=1,
                    end_line=2,
                    evidence_kind="skill",
                    metadata_json={},
                ),
            ]
        )
        analysis_omx = AnalysisRun(
            run_id="analysis-omx",
            repo_id="oh-my-codex",
            kind="analysis",
            status="succeeded",
            metadata_json={},
            created_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=1),
        )
        analysis_super = AnalysisRun(
            run_id="analysis-superpowers",
            repo_id="superpowers",
            kind="analysis",
            status="succeeded",
            metadata_json={"artifact_ids": {"file_index": "missing-file-index"}},
            created_at=now - timedelta(hours=3),
            updated_at=now - timedelta(hours=2),
        )
        report_omx = AnalysisRun(
            run_id="report-omx",
            repo_id="oh-my-codex",
            kind="report",
            status="succeeded",
            metadata_json={"report_type": "repo_teardown", "repo_ids": ["oh-my-codex"], "report_id": "report-1"},
            created_at=now - timedelta(minutes=50),
            updated_at=now - timedelta(minutes=49),
        )
        comparison = AnalysisRun(
            run_id="comparison-1",
            repo_id=None,
            kind="comparison_report",
            status="succeeded",
            metadata_json={"report_type": "comparison", "repo_ids": ["oh-my-codex", "superpowers"], "report_id": "comparison-report"},
            created_at=now - timedelta(minutes=20),
            updated_at=now - timedelta(minutes=19),
        )
        older_comparison = AnalysisRun(
            run_id="comparison-older",
            repo_id=None,
            kind="comparison_report",
            status="succeeded",
            metadata_json={"report_type": "comparison", "repo_ids": ["oh-my-codex", "superpowers"], "report_id": "comparison-report-older"},
            created_at=now - timedelta(minutes=40),
            updated_at=now - timedelta(minutes=39),
        )
        failed_comparison = AnalysisRun(
            run_id="comparison-failed",
            repo_id=None,
            kind="comparison_report",
            status="failed",
            metadata_json={
                "report_type": "comparison",
                "repo_ids": ["oh-my-codex", "superpowers"],
                "error": (
                    "Failed to parse structured output for tool 'StructuredHarnessReport': "
                    "sections.5.heading Input should be 'Executive Summary'"
                ),
            },
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=9),
        )
        session.add_all([analysis_omx, analysis_super, report_omx, comparison, older_comparison, failed_comparison])
        session.add(
            AnalysisEvent(
                event_id="old-event",
                run_id="analysis-omx",
                sequence=1,
                event_type="completed",
                message="Analysis completed.",
                payload_json={},
                created_at=now - timedelta(hours=2),
            )
        )
        await session.commit()

        operation_artifact = await store_json_artifact(
            session,
            store,
            kind="operation-projection",
            payload={
                "schema_version": 1,
                "policy_version": "operation-projection.v2",
                "repo_id": "oh-my-codex",
                "run_id": "analysis-omx",
                "operations": [
                    {"id": "team", "label": "Team operation", "completeness": "complete"},
                    {"id": "hud", "label": "Hud operation", "completeness": "partial"},
                ],
            },
            repo_id="oh-my-codex",
            run_id="analysis-omx",
        )
        evolution_artifact = await store_json_artifact(
            session,
            store,
            kind="evolution-index",
            payload={
                "schema_version": 1,
                "events": [
                    {
                        "commit": "abc123",
                        "date": (now - timedelta(days=1)).isoformat(),
                        "subject": "Add team skill routing",
                        "changes": [
                            {"path": "skills/team/SKILL.md", "category": "skills", "status": "M"},
                            {"path": "skills/hud/SKILL.md", "category": "skills", "status": "M"},
                        ],
                    }
                ],
            },
            repo_id="oh-my-codex",
            run_id="analysis-omx",
        )
        analysis_omx.metadata_json = {
            "artifact_ids": {
                "file_index": "file-artifact",
                "entity_index": "entity-artifact",
                "operation_projection": operation_artifact.artifact_id,
                "evolution_index": evolution_artifact.artifact_id,
                "graph_projection_index": "graph-artifact",
                "document_chunks": "chunk-artifact",
                "report_index": "report-index-artifact",
            }
        }
        await session.commit()
    await engine.dispose()
