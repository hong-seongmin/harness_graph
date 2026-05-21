from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.harnessgraph_api.config import Settings
from apps.api.harnessgraph_api.dependencies import get_neo4j_client
from apps.api.harnessgraph_api.main import create_app
from harnessgraph.db import init_database
from harnessgraph.neo4j_graph import (
    NODE_LABELS,
    RELATIONSHIP_TYPES,
    GraphData,
    build_repo_graph,
    create_neo4j_client,
    get_repo_graph,
    get_repo_timeline,
    graph_data_from_rows,
    init_graph_schema,
    run_named_query,
    upsert_comparison_relationships,
    upsert_graph,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


class FakeNeo4jClient:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[str, dict[str, Any]] = {}

    def run(self, cypher: str, **parameters: Any) -> list[dict[str, Any]]:
        self.queries.append(cypher)
        if "UNWIND $nodes AS node" in cypher:
            for node in parameters["nodes"]:
                self.nodes[node["id"]] = dict(node)
            return []
        if "DETACH DELETE n" in cypher or "DETACH DELETE node" in cypher:
            repo_id = parameters["repo_id"]
            batch_size = int(parameters.get("batch_size") or len(self.nodes) or 1)
            node_ids = {
                node_id
                for node_id, node in list(self.nodes.items())
                if node.get("repo_id") == repo_id
            }
            node_ids = set(list(node_ids)[:batch_size])
            for node_id in node_ids:
                self.nodes.pop(node_id, None)
            for edge_id, edge in list(self.edges.items()):
                if edge["source"] in node_ids or edge["target"] in node_ids or edge.get("repo_id") == repo_id:
                    self.edges.pop(edge_id, None)
            return [{"deleted_count": len(node_ids)}]
        if "UNWIND $edges AS edge" in cypher:
            relationship_type = cypher.split("MERGE (source)-[r:", 1)[1].split(" ", 1)[0]
            for edge in parameters["edges"]:
                stored = dict(edge)
                stored["type"] = relationship_type
                self.edges[edge["id"]] = stored
            return []
        if "MERGE (left)-[r:SIMILAR_TO" in cypher:
            self._upsert_similar_to_edges()
            return []
        if "MERGE (left)-[r:DIFFERS_FROM" in cypher:
            self._upsert_differs_from_edges()
            return []
        if "harnessgraph:view_nodes" in cypher:
            return [
                self._filtered_nodes_row(
                    repo_id=parameters["repo_id"],
                    node_type=parameters["node_type"],
                    node_limit=parameters["node_limit"],
                )
            ]
        if "harnessgraph:view_edges" in cypher:
            return [
                self._filtered_edges_row(
                    node_ids=set(parameters["node_ids"]),
                    edge_types=set(parameters["edge_types"]),
                    edge_limit=parameters["edge_limit"],
                )
            ]
        if "harnessgraph:view_graph" in cypher:
            return [
                self._filtered_row(
                    repo_id=parameters["repo_id"],
                    node_types=set(parameters["node_types"]),
                    edge_types=set(parameters["edge_types"]),
                )
            ]
        if "harnessgraph:comparison_repos" in cypher:
            return [
                {
                    "nodes": [self._node_map(node) for node in self.nodes.values() if node["type"] == "Repo"],
                    "edges": [],
                }
            ]
        if "harnessgraph:comparison_graph" in cypher:
            return [self._comparison_edges_row(set(parameters["edge_types"]), parameters["edge_limit"])]
        if "MATCH (repo:Repo)" in cypher:
            return [{"nodes": [self._node_map(node) for node in self.nodes.values() if node["type"] == "Repo"], "edges": []}]
        if "EVOLVED_IN" in cypher:
            return [self._timeline_row(parameters["repo_node_id"])]
        if "MATCH (repo:Repo {id: $repo_node_id})" in cypher:
            return [self._repo_row(parameters["repo_node_id"])]
        return []

    def _repo_row(self, repo_node_id: str) -> dict[str, Any]:
        node_ids = {repo_node_id}
        edges = []
        for edge in self.edges.values():
            if edge["source"] == repo_node_id:
                edges.append(edge)
                node_ids.add(edge["target"])
        return {
            "nodes": [self._node_map(self.nodes[node_id]) for node_id in node_ids if node_id in self.nodes],
            "edges": [self._edge_map(edge) for edge in edges],
        }

    def _filtered_nodes_row(self, repo_id: str, node_type: str, node_limit: int) -> dict[str, Any]:
        nodes = [
            node
            for node in self.nodes.values()
            if node.get("repo_id") == repo_id and node.get("type") == node_type
        ][:node_limit]
        return {"nodes": [self._node_map(node) for node in nodes], "edges": []}

    def _filtered_edges_row(self, node_ids: set[str], edge_types: set[str], edge_limit: int) -> dict[str, Any]:
        edges = [
            edge
            for edge in self.edges.values()
            if edge["source"] in node_ids and edge["target"] in node_ids and edge["type"] in edge_types
        ][:edge_limit]
        return {"nodes": [], "edges": [self._edge_map(edge) for edge in edges]}

    def _filtered_row(self, repo_id: str, node_types: set[str], edge_types: set[str]) -> dict[str, Any]:
        node_ids = {
            node_id
            for node_id, node in self.nodes.items()
            if node.get("repo_id") == repo_id and node.get("type") in node_types
        }
        edges = [
            edge
            for edge in self.edges.values()
            if edge["source"] in node_ids and edge["target"] in node_ids and edge["type"] in edge_types
        ]
        return {
            "nodes": [self._node_map(self.nodes[node_id]) for node_id in node_ids],
            "edges": [self._edge_map(edge) for edge in edges],
        }

    def _comparison_row(self, node_types: set[str], edge_types: set[str]) -> dict[str, Any]:
        node_ids = {
            node_id
            for node_id, node in self.nodes.items()
            if node.get("type") in node_types
        }
        edges = [
            edge
            for edge in self.edges.values()
            if edge["source"] in node_ids and edge["target"] in node_ids and edge["type"] in edge_types
        ]
        return {
            "nodes": [self._node_map(self.nodes[node_id]) for node_id in node_ids],
            "edges": [self._edge_map(edge) for edge in edges],
        }

    def _comparison_edges_row(self, edge_types: set[str], edge_limit: int) -> dict[str, Any]:
        edges = [edge for edge in self.edges.values() if edge["type"] in edge_types][:edge_limit]
        node_ids = {edge["source"] for edge in edges} | {edge["target"] for edge in edges}
        return {
            "nodes": [self._node_map(self.nodes[node_id]) for node_id in node_ids if node_id in self.nodes],
            "edges": [self._edge_map(edge) for edge in edges],
        }

    def _upsert_similar_to_edges(self) -> None:
        candidates = [
            node
            for node in self.nodes.values()
            if node.get("repo_id")
            and node.get("type") in {"Skill", "Command", "Workflow", "PluginSurface"}
        ]
        for left in candidates:
            for right in candidates:
                if not str(left["repo_id"]) < str(right["repo_id"]):
                    continue
                if left["type"] != right["type"]:
                    continue
                exact_label = str(left["label"]).lower() == str(right["label"]).lower()
                shared_token = bool(set(left.get("search_tokens") or []) & set(right.get("search_tokens") or []))
                if not exact_label and not shared_token:
                    continue
                edge_id = f"similar:{left['id']}:{right['id']}"
                self.edges[edge_id] = {
                    "id": edge_id,
                    "source": left["id"],
                    "target": right["id"],
                    "type": "SIMILAR_TO",
                    "repo_id": "comparison",
                    "data_json": '{"basis":"same_type_and_label"}'
                    if exact_label
                    else '{"basis":"same_type_and_shared_token"}',
                }

    def _upsert_differs_from_edges(self) -> None:
        repos = [node for node in self.nodes.values() if node.get("type") == "Repo" and node.get("repo_id")]
        for left in repos:
            for right in repos:
                if not str(left["repo_id"]) < str(right["repo_id"]):
                    continue
                edge_id = f"differs:{left['id']}:{right['id']}"
                self.edges[edge_id] = {
                    "id": edge_id,
                    "source": left["id"],
                    "target": right["id"],
                    "type": "DIFFERS_FROM",
                    "repo_id": "comparison",
                    "data_json": '{"basis":"distinct_repo"}',
                }

    def _timeline_row(self, repo_node_id: str) -> dict[str, Any]:
        node_ids = {repo_node_id}
        edges = []
        for edge in self.edges.values():
            if edge["source"] == repo_node_id and edge["type"] == "EVOLVED_IN":
                edges.append(edge)
                node_ids.add(edge["target"])
        commit_ids = set(node_ids)
        for edge in self.edges.values():
            if edge["source"] in commit_ids and edge["target"] in self.nodes:
                if self.nodes[edge["target"]]["type"] == "ChangeEvent":
                    edges.append(edge)
                    node_ids.add(edge["target"])
        return {
            "nodes": [self._node_map(self.nodes[node_id]) for node_id in node_ids if node_id in self.nodes],
            "edges": [self._edge_map(edge) for edge in edges],
        }

    @staticmethod
    def _node_map(node: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": node["id"],
            "type": node["type"],
            "label": node["label"],
            "data_json": node["data_json"],
        }

    @staticmethod
    def _edge_map(edge: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": edge["id"],
            "source": edge["source"],
            "target": edge["target"],
            "type": edge["type"],
            "data_json": edge["data_json"],
        }


def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'neo4j.db'}"


def copy_git_fixture(tmp_path: Path) -> Path:
    repo_path = tmp_path / "fixture-oh-my-codex"
    shutil.copytree(FIXTURES / "fixture-oh-my-codex", repo_path)
    subprocess.run(["git", "init"], cwd=repo_path, check=True, capture_output=True, text=True)
    subprocess.run(["git", "config", "user.email", "test@example.test"], cwd=repo_path, check=True)
    subprocess.run(["git", "config", "user.name", "harnessGraph Test"], cwd=repo_path, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial fixture"], cwd=repo_path, check=True, capture_output=True, text=True)
    return repo_path


def test_build_repo_graph_links_entities_and_changes_to_evidence(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    graph = build_repo_graph("fixture-oh-my-codex", repo_path, run_id="run-1")

    node_types = {node.type for node in graph.nodes}
    assert {
        "Repo",
        "File",
        "Skill",
        "Command",
        "AgentRole",
        "Hook",
        "Workflow",
        "WorkflowStep",
        "PluginSurface",
        "Concept",
        "Evidence",
        "Commit",
        "ChangeEvent",
    } <= node_types

    supported_sources = {edge.source for edge in graph.edges if edge.type == "SUPPORTED_BY"}
    skill_ids = {node.id for node in graph.nodes if node.type == "Skill"}
    change_ids = {node.id for node in graph.nodes if node.type == "ChangeEvent"}
    assert skill_ids <= supported_sources
    assert change_ids <= supported_sources
    edge_types = {edge.type for edge in graph.edges}
    assert {
        "HAS_FILE",
        "HAS_SKILL",
        "DEFINES_COMMAND",
        "HAS_AGENT_ROLE",
        "HAS_HOOK",
        "HAS_WORKFLOW",
        "HAS_STEP",
        "ENFORCES",
        "IMPLEMENTS",
        "MENTIONS",
        "SUPPORTED_BY",
        "EXTRACTED_FROM",
        "TOUCHED",
        "INTRODUCED",
        "AFFECTED",
        "EVOLVED_IN",
    } <= edge_types
    assert set(RELATIONSHIP_TYPES) >= {"SIMILAR_TO", "DIFFERS_FROM", "MODIFIED"}

    evidence_nodes = [node for node in graph.nodes if node.type == "Evidence"]
    assert any(node.data.get("path", "").endswith("SKILL.md") for node in evidence_nodes)
    assert any(node.data.get("evidence_kind") == "git_change" for node in evidence_nodes)


def test_graph_schema_and_upsert_are_idempotent(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    fake = FakeNeo4jClient()
    graph = build_repo_graph("fixture-oh-my-codex", repo_path)

    constraint_count = init_graph_schema(fake)
    upsert_graph(fake, graph)
    first_counts = (len(fake.nodes), len(fake.edges))
    upsert_graph(fake, graph)

    assert constraint_count == len(NODE_LABELS) + 1
    assert any("CREATE CONSTRAINT harnessgraph_node_id" in query for query in fake.queries)
    assert any("CREATE CONSTRAINT harnessgraph_repo_id" in query for query in fake.queries)
    assert first_counts == (len(fake.nodes), len(fake.edges))

    fetched = get_repo_graph(fake, "fixture-oh-my-codex", view="overview")
    assert isinstance(fetched, GraphData)
    assert any(node.type == "Skill" for node in fetched.nodes)
    assert any(edge.type == "SUPPORTED_BY" for edge in fetched.edges)

    workflow = get_repo_graph(fake, "fixture-oh-my-codex", view="workflow")
    assert any(node.type == "WorkflowStep" for node in workflow.nodes)
    assert any(edge.type == "HAS_STEP" for edge in workflow.edges)

    skill_command = get_repo_graph(fake, "fixture-oh-my-codex", view="skill_command")
    assert any(node.type == "Command" for node in skill_command.nodes)
    assert any(edge.type == "DEFINES_COMMAND" for edge in skill_command.edges)

    operation = get_repo_graph(fake, "fixture-oh-my-codex", view="operation")
    assert isinstance(operation, GraphData)
    assert any(node.type == "Command" for node in operation.nodes)

    timeline = get_repo_timeline(fake, "fixture-oh-my-codex")
    assert any(node.type == "ChangeEvent" for node in timeline.nodes)
    assert any(node.data.get("event_type") == "skill_added" for node in timeline.nodes if node.type == "ChangeEvent")

    comparison = run_named_query(fake, "comparison_graph")
    assert any(node.type == "Repo" for node in comparison.nodes)


def test_comparison_graph_upserts_similarity_and_difference_edges(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    fake = FakeNeo4jClient()

    upsert_graph(fake, build_repo_graph("fixture-oh-my-codex", repo_path))
    upsert_graph(fake, build_repo_graph("fixture-superpowers", repo_path))
    upsert_comparison_relationships(fake)

    comparison = run_named_query(fake, "comparison_graph")
    edge_types = {edge.type for edge in comparison.edges}

    assert "SIMILAR_TO" in edge_types
    assert "DIFFERS_FROM" in edge_types
    assert any(edge.data.get("basis") == "same_type_and_label" for edge in comparison.edges)


def test_neo4j_api_import_graph_timeline_and_named_query(tmp_path: Path) -> None:
    repo_path = copy_git_fixture(tmp_path)
    database_url = sqlite_url(tmp_path)
    asyncio.run(init_database(database_url))
    fake = FakeNeo4jClient()
    app = create_app(
        Settings(
            database_url=database_url,
            artifact_root=tmp_path / "artifacts",
            qdrant_url=":memory:",
        )
    )
    app.dependency_overrides[get_neo4j_client] = lambda: fake

    with TestClient(app) as client:
        created = client.post(
            "/api/repos",
            json={
                "repo_id": "fixture-oh-my-codex",
                "display_name": "Fixture OMX",
                "local_path": str(repo_path),
            },
        )
        imported = client.post("/api/repos/fixture-oh-my-codex/index/neo4j")
        graph = client.get("/api/repos/fixture-oh-my-codex/graph")
        workflow = client.get("/api/repos/fixture-oh-my-codex/graph?view=workflow")
        evolution = client.get("/api/repos/fixture-oh-my-codex/graph?view=evolution")
        timeline = client.get("/api/repos/fixture-oh-my-codex/timeline")
        query = client.post("/api/graph/query", json={"name": "workflow_graph", "repo_id": "fixture-oh-my-codex"})
        graph_search = client.post(
            "/api/search/graph",
            json={"repo_id": "fixture-oh-my-codex", "query": "Review Skill", "limit": 10},
        )

    assert created.status_code == 201
    assert imported.status_code == 200
    assert imported.json()["node_count"] > 0
    assert imported.json()["edge_count"] > 0
    assert graph.status_code == 200
    assert any(node["type"] == "Skill" for node in graph.json()["nodes"])
    assert workflow.status_code == 200
    assert any(node["type"] == "WorkflowStep" for node in workflow.json()["nodes"])
    assert any(edge["type"] == "HAS_STEP" for edge in workflow.json()["edges"])
    assert evolution.status_code == 200
    assert any(node["type"] == "ChangeEvent" for node in evolution.json()["nodes"])
    assert timeline.status_code == 200
    assert any(node["type"] == "ChangeEvent" for node in timeline.json()["nodes"])
    assert query.status_code == 200
    assert query.json()["nodes"]
    assert graph_search.status_code == 200
    assert any(hit["node_type"] == "Skill" for hit in graph_search.json()["hits"])


def test_graph_annotation_counts_node_evidence_id_as_support() -> None:
    graph = graph_data_from_rows(
        [
            {
                "nodes": [
                    {
                        "id": "skill-1",
                        "type": "Skill",
                        "label": "Review Skill",
                        "data_json": '{"evidence_id":"evidence-1"}',
                    }
                ],
                "edges": [],
            }
        ]
    )

    assert graph.evidence_coverage["ratio"] == 1.0
    assert graph.nodes[0].data["evidence_count"] == 1
    assert not graph.quality_warnings


@pytest.mark.skipif(os.environ.get("HARNESSGRAPH_TEST_NEO4J") != "1", reason="requires a running Neo4j instance")
def test_optional_neo4j_integration_init_schema() -> None:
    client = create_neo4j_client(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        os.environ.get("NEO4J_USER", "neo4j"),
        os.environ.get("NEO4J_PASSWORD", "neo4j"),
    )
    try:
        assert init_graph_schema(client) == 15
    finally:
        client.close()
