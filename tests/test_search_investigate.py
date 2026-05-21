from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.main import create_app
from apps.api.harnessgraph_api.schemas.rag import GraphRagPath, GraphRagPathEdge, GraphRagPathNode
from apps.api.harnessgraph_api.services.investigate import (
    AdaptiveRetrievalResult,
    _build_relationship_context,
    _coerce_answer_payload,
    _invalid_evidence_refs,
    answer_evidence_items,
    graph_path_diagnostics,
    synthesize_adaptive_answer,
)
from harnessgraph.db import SearchQueryLog, create_engine, create_sessionmaker, init_database


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"


def test_investigate_endpoint_runs_exact_only_and_records_observability(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Repo\n\nSubagent delegation lives here.\n", encoding="utf-8")
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post("/api/repos", json={"repo_id": "repo", "local_path": str(repo_path)})
        response = client.post(
            "/api/search/investigate",
            json={"repo_id": "repo", "query": "subagent delegation", "force_retrievers": ["exact"], "limit": 5},
        )

    assert created.status_code == 201
    assert response.status_code == 200
    body = response.json()
    assert body["query_type"] == "definition"
    assert body["exact_hits"]
    assert body["semantic_hits"] == []
    assert body["graph_paths"] == []
    assert body["observability"]["selected_retrievers"] == ["exact"]
    assert body["observability"]["planned_retrievers"] == ["exact"]
    assert body["observability"]["executed_retrievers"] == ["exact"]
    assert body["observability"]["hit_counts"]["exact"] >= 1
    assert body["observability"]["graphrag_path_diagnostics"]["total_paths"] == 0


def test_investigate_answer_mode_uses_same_adaptive_endpoint(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Repo\n\nSubagent delegation lives here.\n", encoding="utf-8")
    app = create_app(Settings(database_url=database_url, artifact_root=tmp_path / "artifacts"))

    with TestClient(app) as client:
        created = client.post("/api/repos", json={"repo_id": "repo", "local_path": str(repo_path)})
        response = client.post(
            "/api/search/investigate",
            json={
                "repo_id": "repo",
                "query": "subagent delegation",
                "output_mode": "answer",
                "force_retrievers": ["exact"],
                "limit": 5,
            },
        )

    assert created.status_code == 201
    assert response.status_code == 200
    body = response.json()
    assert body["answer"]
    assert "Retrieval Plan:" not in body["answer"]
    assert "Key evidence:" not in body["answer"]
    assert body["retrieval_plan"]["primary"] == ["exact"]
    assert body["observability"]["selected_retrievers"] == ["exact"]
    assert body["observability"]["answer_synthesis"]["evidence_order_strategy"] == "definition_exact_then_semantic"
    assert body["evidence"]
    log_filters = asyncio.run(latest_search_log_filters(database_url))
    assert log_filters["answer_synthesis"]["evidence_order_strategy"] == "definition_exact_then_semantic"


def test_operation_answer_evidence_prioritizes_query_relevant_paths() -> None:
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="How are Team and Hud connected?",
        query_type="operation_flow",
        retrieval_query="How are Team and Hud connected?",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[],
        evidence_ids=[],
        errors=[],
        observability={},
        evidence_items=[
            {
                "source": "graphrag",
                "label": "README command reference",
                "preview": "Command /docs/REFERENCE extracted from README.",
                "score": 1.0,
                "metadata": {
                    "edges": [{"type": "EXTRACTED_FROM"}],
                },
            },
            {
                "source": "exact",
                "label": "dist/team/monitor.js",
                "preview": "Team publishes Hud updates when the monitor receives session state.",
                "score": 0.2,
            },
            {
                "source": "graphrag",
                "label": "Team to Hud operation path",
                "preview": "Team runtime routes status updates into the Hud display.",
                "score": 0.8,
                "metadata": {
                    "edges": [{"type": "SPAWNS"}],
                },
            },
        ],
    )

    ordered = answer_evidence_items(retrieval)

    assert ordered[0]["label"] == "Team to Hud operation path"
    assert ordered[1]["label"] == "dist/team/monitor.js"
    assert ordered[-1]["label"] == "README command reference"


def test_relationship_context_extracts_anchor_pair_and_connecting_path() -> None:
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="How are Team and Hud connected?",
        query_type="operation_flow",
        retrieval_query="How are Team and Hud connected?",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[
            GraphRagPath(
                id="team-hud",
                seed_id="team",
                nodes=[
                    GraphRagPathNode(id="team", type="Command", label="Team"),
                    GraphRagPathNode(id="runtime", type="Runtime", label="team runtime"),
                    GraphRagPathNode(id="hud", type="Command", label="Hud"),
                ],
                edges=[
                    GraphRagPathEdge(id="edge-1", source="team", target="runtime", type="IMPLEMENTS"),
                    GraphRagPathEdge(id="edge-2", source="runtime", target="hud", type="WRITES_STATE"),
                ],
                evidence_ids=["ev-path"],
                explanation="Team reaches Hud through team runtime state updates.",
            )
        ],
        evidence_ids=["ev-path"],
        errors=[],
        observability={},
        evidence_items=[],
    )

    context = _build_relationship_context(retrieval)

    assert context["enabled"] is True
    assert context["anchor_terms"] == ["team", "hud"]
    assert context["connecting_paths"][0]["evidence_ids"] == ["ev-path"]
    assert context["no_direct_path_reason"] is None


def test_operation_relationship_answer_repairs_one_sided_synthesis(monkeypatch) -> None:
    async def fake_llm_answer_payload(_retrieval, _settings, evidence_items):
        return (
            {
                "answer": "Hud displays runtime status from the HUD operation.",
                "answer_segments": [{"text": "Hud displays runtime status from the HUD operation.", "evidence_ids": ["ev-hud"]}],
                "claims": [{"text": "Hud displays runtime status from the HUD operation.", "evidence_ids": ["ev-hud"]}],
                "key_findings": [],
                "confidence": "medium",
                "gaps": [],
                "_response_evidence": evidence_items,
            },
            {"llm_used": True, "fallback_reason": None},
        )

    from apps.api.harnessgraph_api.services import investigate as investigate_service

    monkeypatch.setattr(investigate_service, "_llm_answer_enabled", lambda _settings: True)
    monkeypatch.setattr(investigate_service, "_llm_answer_payload", fake_llm_answer_payload)
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="How are Team and Hud connected?",
        query_type="operation_flow",
        retrieval_query="How are Team and Hud connected?",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[
            GraphRagPath(
                id="team-hud",
                seed_id="team",
                nodes=[
                    GraphRagPathNode(id="team", type="Command", label="Team"),
                    GraphRagPathNode(id="hud", type="Command", label="Hud"),
                ],
                edges=[GraphRagPathEdge(id="edge-1", source="team", target="hud", type="SPAWNS")],
                evidence_ids=["ev-path"],
                explanation="Team spawns Hud through the operation graph.",
            )
        ],
        evidence_ids=["ev-team", "ev-hud", "ev-path"],
        errors=[],
        observability={},
        evidence_items=[
            {
                "source": "exact",
                "repo_id": "repo",
                "label": "Team operation",
                "path": "agents/team.md",
                "preview": "Team operation coordinates Team runtime and team state.",
                "score": 1.0,
                "evidence_id": "ev-team",
            },
            {
                "source": "exact",
                "repo_id": "repo",
                "label": "Hud operation",
                "path": "agents/hud.md",
                "preview": "Hud operation displays runtime status.",
                "score": 1.0,
                "evidence_id": "ev-hud",
            },
            {
                "source": "graphrag",
                "repo_id": "repo",
                "label": "Team to Hud operation path",
                "preview": "Team spawns Hud through the operation graph.",
                "score": 1.0,
                "evidence_id": "ev-path",
                "metadata": {
                    "evidence_ids": ["ev-path"],
                    "nodes": [{"id": "team", "label": "Team"}, {"id": "hud", "label": "Hud"}],
                    "edges": [{"type": "SPAWNS", "source": "team", "target": "hud"}],
                },
            },
        ],
    )

    payload = asyncio.run(synthesize_adaptive_answer(retrieval=retrieval, settings=Settings()))
    cited = {evidence_id for segment in payload["answer_segments"] for evidence_id in segment["evidence_ids"]}
    final_coverage = retrieval.observability["relationship_coverage"]

    assert {"ev-team", "ev-hud", "ev-path"} <= cited
    assert retrieval.observability["answer_synthesis"]["relationship_repair_used"] is True
    assert final_coverage["needs_repair"] is False
    assert final_coverage["missing_anchor_mentions"] == []
    assert final_coverage["missing_anchor_citations"] == []


def test_operation_relationship_coverage_requires_honest_no_direct_path(monkeypatch) -> None:
    async def fake_llm_answer_payload(_retrieval, _settings, evidence_items):
        return (
            {
                "answer": "Team and Hud are both operation surfaces.",
                "answer_segments": [{"text": "Team and Hud are both operation surfaces.", "evidence_ids": ["ev-team"]}],
                "claims": [{"text": "Team and Hud are both operation surfaces.", "evidence_ids": ["ev-team"]}],
                "key_findings": [],
                "confidence": "medium",
                "gaps": [],
                "_response_evidence": evidence_items,
            },
            {"llm_used": True, "fallback_reason": None},
        )

    from apps.api.harnessgraph_api.services import investigate as investigate_service

    monkeypatch.setattr(investigate_service, "_llm_answer_enabled", lambda _settings: True)
    monkeypatch.setattr(investigate_service, "_llm_answer_payload", fake_llm_answer_payload)
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="How are Team and Hud connected?",
        query_type="operation_flow",
        retrieval_query="How are Team and Hud connected?",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[
            GraphRagPath(
                id="team-only",
                seed_id="team",
                nodes=[GraphRagPathNode(id="team", type="Command", label="Team")],
                edges=[],
                evidence_ids=["ev-team"],
                explanation="Team operation evidence.",
            ),
            GraphRagPath(
                id="hud-only",
                seed_id="hud",
                nodes=[GraphRagPathNode(id="hud", type="Command", label="Hud")],
                edges=[],
                evidence_ids=["ev-hud"],
                explanation="Hud operation evidence.",
            ),
        ],
        evidence_ids=["ev-team", "ev-hud"],
        errors=[],
        observability={},
        evidence_items=[
            {
                "source": "exact",
                "repo_id": "repo",
                "label": "Team operation",
                "path": "agents/team.md",
                "preview": "Team operation coordinates Team runtime.",
                "score": 1.0,
                "evidence_id": "ev-team",
            },
            {
                "source": "exact",
                "repo_id": "repo",
                "label": "Hud operation",
                "path": "agents/hud.md",
                "preview": "Hud operation displays status.",
                "score": 1.0,
                "evidence_id": "ev-hud",
            },
        ],
    )

    payload = asyncio.run(synthesize_adaptive_answer(retrieval=retrieval, settings=Settings()))
    coverage = retrieval.observability["relationship_coverage"]

    assert coverage["no_direct_path_required"] is True
    assert coverage["no_direct_path_stated"] is True
    assert coverage["needs_repair"] is False
    assert any("No retrieved graph path contained both" in gap for gap in payload["gaps"])


def test_graph_path_diagnostics_distinguishes_meaningful_and_structural_paths() -> None:
    paths = [
        GraphRagPath(
            id="meaningful",
            seed_id="seed",
            nodes=[
                GraphRagPathNode(id="team", type="Command", label="Team"),
                GraphRagPathNode(id="hud", type="Agent", label="Hud"),
            ],
            edges=[
                GraphRagPathEdge(id="edge-1", source="team", target="hud", type="SPAWNS"),
            ],
            evidence_ids=["ev-team"],
            explanation="Team spawns Hud.",
        ),
        GraphRagPath(
            id="structural",
            seed_id="seed",
            nodes=[
                GraphRagPathNode(id="ev", type="Evidence", label="Evidence"),
                GraphRagPathNode(id="file", type="File", label="File"),
            ],
            edges=[
                GraphRagPathEdge(id="edge-2", source="ev", target="file", type="EXTRACTED_FROM"),
            ],
            evidence_ids=["ev-file"],
            explanation="Evidence extracted from file.",
        ),
    ]

    diagnostics = graph_path_diagnostics(paths)

    assert diagnostics["total_paths"] == 2
    assert diagnostics["meaningful_paths"] == 1
    assert diagnostics["structural_only_paths"] == 1
    assert diagnostics["edge_type_counts"] == {"EXTRACTED_FROM": 1, "SPAWNS": 1}


def test_definition_answer_repair_expands_single_citation(monkeypatch) -> None:
    async def fake_llm_answer_payload(_retrieval, _settings, _evidence_items):
        return (
            {
                "answer": "A subagent is a delegated agent invoked for scoped work.",
                "answer_segments": [{"text": "A subagent is a delegated agent invoked for scoped work.", "evidence_ids": ["ev-1"]}],
                "claims": [{"text": "A subagent is delegated.", "evidence_ids": ["ev-1"]}],
                "key_findings": [],
                "confidence": "medium",
                "gaps": [],
                "_response_evidence": [
                    {"source": "exact", "repo_id": "repo", "label": "agents/a.md", "score": 1.0, "evidence_id": "ev-1"},
                    {"source": "exact", "repo_id": "repo", "label": "agents/b.md", "score": 1.0, "evidence_id": "ev-2"},
                    {"source": "exact", "repo_id": "repo", "label": "agents/c.md", "score": 1.0, "evidence_id": "ev-3"},
                    {"source": "exact", "repo_id": "repo", "label": "agents/d.md", "score": 1.0, "evidence_id": "ev-4"},
                ],
            },
            {"llm_used": True, "fallback_reason": None},
        )

    from apps.api.harnessgraph_api.services import investigate as investigate_service

    monkeypatch.setattr(investigate_service, "_llm_answer_enabled", lambda _settings: True)
    monkeypatch.setattr(investigate_service, "_llm_answer_payload", fake_llm_answer_payload)
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="What is a subagent?",
        query_type="definition",
        retrieval_query="subagent",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[],
        evidence_ids=["ev-1", "ev-2", "ev-3", "ev-4"],
        errors=[],
        observability={},
        evidence_items=[],
    )

    payload = asyncio.run(synthesize_adaptive_answer(retrieval=retrieval, settings=Settings()))
    cited = {evidence_id for segment in payload["answer_segments"] for evidence_id in segment["evidence_ids"]}

    assert cited == {"ev-1", "ev-2", "ev-3", "ev-4"}
    assert retrieval.observability["answer_synthesis"]["citation_repair_used"] is True
    assert retrieval.observability["citation_coverage"]["required"] == 4
    assert retrieval.observability["citation_coverage"]["required_reason"] == "definition_top_exact_evidence"
    assert retrieval.observability["citation_coverage"]["cited"] == 4


def test_definition_citation_coverage_ignores_hidden_claims_until_rendered(monkeypatch) -> None:
    async def fake_llm_answer_payload(_retrieval, _settings, _evidence_items):
        return (
            {
                "answer": "A subagent is a delegated agent invoked with Task subagent_type.",
                "answer_segments": [
                    {
                        "text": "A subagent is a delegated agent invoked with Task subagent_type.",
                        "evidence_ids": ["ev-1"],
                    }
                ],
                "claims": [
                    {
                        "text": "A subagent is a delegated agent invoked with Task subagent_type.",
                        "evidence_ids": ["ev-1", "ev-2", "ev-3", "ev-4"],
                    }
                ],
                "key_findings": [],
                "confidence": "medium",
                "gaps": [],
                "_response_evidence": [
                    {
                        "source": "exact",
                        "repo_id": "repo",
                        "label": "agents/a.md",
                        "path": "agents/a.md",
                        "preview": "Use Task(subagent_type=\"repo:a\") for delegated validation.",
                        "score": 1.0,
                        "evidence_id": "ev-1",
                    },
                    {
                        "source": "exact",
                        "repo_id": "repo",
                        "label": "agents/b.md",
                        "path": "agents/b.md",
                        "preview": "Use Task(subagent_type=\"repo:b\") for delegated validation.",
                        "score": 1.0,
                        "evidence_id": "ev-2",
                    },
                    {
                        "source": "exact",
                        "repo_id": "repo",
                        "label": "agents/c.md",
                        "path": "agents/c.md",
                        "preview": "Use Task(subagent_type=\"repo:c\") for delegated validation.",
                        "score": 1.0,
                        "evidence_id": "ev-3",
                    },
                    {
                        "source": "exact",
                        "repo_id": "repo",
                        "label": "agents/d.md",
                        "path": "agents/d.md",
                        "preview": "Use Task(subagent_type=\"repo:d\") for delegated validation.",
                        "score": 1.0,
                        "evidence_id": "ev-4",
                    },
                ],
            },
            {"llm_used": True, "fallback_reason": None},
        )

    from apps.api.harnessgraph_api.services import investigate as investigate_service

    monkeypatch.setattr(investigate_service, "_llm_answer_enabled", lambda _settings: True)
    monkeypatch.setattr(investigate_service, "_llm_answer_payload", fake_llm_answer_payload)
    retrieval = AdaptiveRetrievalResult(
        repo_id="repo",
        query="What is a subagent?",
        query_type="definition",
        retrieval_query="subagent",
        retrieval_plan={},
        exact_hits=[],
        semantic_hits=[],
        graph_hits=[],
        graph_paths=[],
        evidence_ids=["ev-1", "ev-2", "ev-3", "ev-4"],
        errors=[],
        observability={},
        evidence_items=[],
    )

    payload = asyncio.run(synthesize_adaptive_answer(retrieval=retrieval, settings=Settings()))
    cited = {evidence_id for segment in payload["answer_segments"] for evidence_id in segment["evidence_ids"]}
    synthesis = retrieval.observability["answer_synthesis"]

    assert cited == {"ev-1", "ev-2", "ev-3", "ev-4"}
    assert synthesis["citation_coverage_before_verification"]["cited"] == 1
    assert synthesis["claim_citation_coverage"]["cited"] == 4
    assert synthesis["citation_repair_used"] is True
    assert retrieval.observability["citation_coverage"]["cited"] == 4


def test_public_demo_allows_exact_only_investigate_without_unlock(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Repo\n\nSubagent delegation lives here.\n", encoding="utf-8")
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
        created = client.post(
            "/api/repos",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={"repo_id": "repo", "local_path": str(repo_path)},
        )
        response = client.post(
            "/api/search/investigate",
            json={"repo_id": "repo", "query": "subagent delegation", "force_retrievers": ["exact"], "limit": 5},
        )

    assert created.status_code == 201
    assert response.status_code == 200
    assert response.json()["observability"]["selected_retrievers"] == ["exact"]


def test_public_demo_meters_investigate_answer_as_ask(tmp_path: Path) -> None:
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    repo_path = tmp_path / "repo"
    repo_path.mkdir()
    (repo_path / "README.md").write_text("# Repo\n\nSubagent delegation lives here.\n", encoding="utf-8")
    code_hash = hashlib.sha256(b"reviewer-code").hexdigest()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            demo_mode="public",
            public_read_only=True,
            demo_unlock_code_hash=code_hash,
            openai_price_table_json={"ask": 0.75, "semantic": 0.33},
        )
    )

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={"repo_id": "repo", "local_path": str(repo_path)},
        )
        response = client.post(
            "/api/search/investigate",
            headers={"X-HarnessGraph-Demo-Code": "reviewer-code", "X-HarnessGraph-Demo-Session": "session-1"},
            json={
                "repo_id": "repo",
                "query": "subagent delegation",
                "output_mode": "answer",
                "force_retrievers": ["exact"],
                "limit": 5,
            },
        )
        status_response = client.get("/api/demo/status")

    assert created.status_code == 201
    assert response.status_code == 200
    assert status_response.status_code == 200
    assert status_response.json()["daily_openai_usd_used"] == 0.75


def test_answer_payload_coercion_requires_schema_and_preserves_segments() -> None:
    payload = _coerce_answer_payload(
        {
            "answer": "Subagents delegate focused work.",
            "answer_segments": [{"text": "Subagents delegate focused work.", "evidence_ids": ["ev-1"]}],
            "claims": [{"text": "They are invoked with evidence-backed instructions.", "evidence_ids": ["ev-2"]}],
            "key_findings": ["Delegation is explicit."],
            "confidence": "medium",
            "gaps": [],
        }
    )

    assert payload is not None
    assert payload["answer_segments"][0]["evidence_ids"] == ["ev-1"]
    assert _coerce_answer_payload({"answer": "", "confidence": "medium"}) is None


def test_invalid_answer_citations_are_detected_before_rendering() -> None:
    invalid = _invalid_evidence_refs(
        {
            "answer_segments": [{"text": "Supported text.", "evidence_ids": ["ev-valid", "ev-missing"]}],
            "claims": [{"text": "Another claim.", "evidence_ids": ["ev-missing", "ev-other"]}],
        },
        [{"evidence_id": "ev-valid"}],
    )

    assert invalid == ["ev-missing", "ev-other"]


async def latest_search_log_filters(database_url: str) -> dict:
    engine = create_engine(database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            result = await session.execute(select(SearchQueryLog).order_by(SearchQueryLog.created_at.desc()))
            log = result.scalars().first()
            assert log is not None
            return log.filters_json
    finally:
        await engine.dispose()
