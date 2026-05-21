from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Protocol

from harnessgraph.analysis_policy import policy_dict, policy_str_set, policy_version
from harnessgraph.entities import extract_entities
from harnessgraph.evolution import mine_git_history
from harnessgraph.file_index import build_file_index, classify_path
from harnessgraph.operation_index import build_operation_index

NODE_LABELS = (
    "Repo",
    "File",
    "Skill",
    "Command",
    "AgentRole",
    "PromptTemplate",
    "RuntimeOperation",
    "HookEvent",
    "HookHandler",
    "StateStore",
    "Hook",
    "Workflow",
    "WorkflowStep",
    "PluginSurface",
    "Concept",
    "Evidence",
    "Commit",
    "ChangeEvent",
    "Report",
)

RELATIONSHIP_TYPES = (
    "HAS_FILE",
    "HAS_SKILL",
    "ACTIVATES",
    "DISPATCHES",
    "USES_PROMPT_TEMPLATE",
    "LAUNCHES",
    "SPAWNS",
    "REGISTERS",
    "HANDLES_EVENT",
    "INJECTS_CONTEXT",
    "ROUTES_KEYWORD_TO",
    "READS_STATE",
    "WRITES_STATE",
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
    "MODIFIED",
    "AFFECTED",
    "EVOLVED_IN",
    "SIMILAR_TO",
    "DIFFERS_FROM",
)

GraphView = Literal["overview", "workflow", "skill_command", "evolution", "operation", "comparison"]

VIEW_NODE_TYPES: dict[GraphView, tuple[str, ...]] = {
    "overview": (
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
    ),
    "workflow": ("Repo", "Workflow", "WorkflowStep", "AgentRole", "Skill", "Command", "Evidence", "File"),
    "skill_command": ("Repo", "Skill", "Command", "PluginSurface", "Hook", "Evidence", "File"),
    "evolution": ("Repo", "Commit", "ChangeEvent", "File", "Evidence"),
    "operation": (
        "Repo",
        "Command",
        "HookEvent",
        "PluginSurface",
        "Skill",
        "Workflow",
        "WorkflowStep",
        "RuntimeOperation",
        "HookHandler",
        "AgentRole",
        "PromptTemplate",
        "StateStore",
        "Evidence",
        "File",
    ),
    "comparison": ("Repo", "Skill", "Command", "Workflow", "PluginSurface"),
}

VIEW_EDGE_TYPES: dict[GraphView, tuple[str, ...]] = {
    "overview": RELATIONSHIP_TYPES,
    "workflow": (
        "HAS_WORKFLOW",
        "HAS_STEP",
        "HAS_AGENT_ROLE",
        "HAS_SKILL",
        "DEFINES_COMMAND",
        "ENFORCES",
        "IMPLEMENTS",
        "MENTIONS",
        "SUPPORTED_BY",
        "EXTRACTED_FROM",
    ),
    "skill_command": (
        "HAS_SKILL",
        "DEFINES_COMMAND",
        "HAS_HOOK",
        "IMPLEMENTS",
        "MENTIONS",
        "SUPPORTED_BY",
        "EXTRACTED_FROM",
    ),
    "evolution": ("HAS_FILE", "EVOLVED_IN", "TOUCHED", "INTRODUCED", "MODIFIED", "AFFECTED", "SUPPORTED_BY", "EXTRACTED_FROM"),
    "operation": (
        "HAS_SKILL",
        "DEFINES_COMMAND",
        "HAS_WORKFLOW",
        "HAS_HOOK",
        "ACTIVATES",
        "DISPATCHES",
        "USES_PROMPT_TEMPLATE",
        "LAUNCHES",
        "SPAWNS",
        "REGISTERS",
        "HANDLES_EVENT",
        "INJECTS_CONTEXT",
        "ROUTES_KEYWORD_TO",
        "READS_STATE",
        "WRITES_STATE",
        "SUPPORTED_BY",
        "EXTRACTED_FROM",
    ),
    "comparison": ("SIMILAR_TO", "DIFFERS_FROM"),
}

BASE_NODE_LABEL = "HarnessGraphNode"
SUPPORT_REQUIRED_TYPES = {
    "Skill",
    "Command",
    "AgentRole",
    "Hook",
    "HookEvent",
    "HookHandler",
    "Workflow",
    "WorkflowStep",
    "RuntimeOperation",
    "PromptTemplate",
    "StateStore",
    "PluginSurface",
    "Concept",
    "ChangeEvent",
}
DIRECT_RELATION_POLICY = policy_dict("relations.direct")
WEAK_RELATION_POLICY = policy_dict("relations.weak")
TYPE_BASE_RANK = {
    "Repo": 0,
    "Workflow": 10,
    "AgentRole": 12,
    "PluginSurface": 14,
    "Skill": 16,
    "Command": 18,
    "HookEvent": 19,
    "Hook": 20,
    "HookHandler": 21,
    "RuntimeOperation": 22,
    "PromptTemplate": 23,
    "StateStore": 24,
    "WorkflowStep": 25,
    "ChangeEvent": 35,
    "Commit": 40,
    "Concept": 55,
    "File": 70,
    "Evidence": 90,
    "Report": 95,
}
HARNESS_SIGNAL_TERMS = policy_str_set("terms.harness_signal")

ENTITY_LABELS = {
    "skill": "Skill",
    "command": "Command",
    "agent_instruction": "AgentRole",
    "agent_role": "AgentRole",
    "hook": "Hook",
    "hook_script": "Hook",
    "plugin_metadata": "PluginSurface",
    "plugin_surface": "PluginSurface",
    "workflow": "Workflow",
    "workflow_step": "WorkflowStep",
    "config": "Concept",
    "release_note": "Concept",
    "document_section": "Concept",
    "concept": "Concept",
}

REPO_ENTITY_RELATIONSHIPS = {
    "Skill": "HAS_SKILL",
    "Command": "DEFINES_COMMAND",
    "AgentRole": "HAS_AGENT_ROLE",
    "Hook": "HAS_HOOK",
    "Workflow": "HAS_WORKFLOW",
    "WorkflowStep": "HAS_STEP",
}


class Neo4jUnavailableError(RuntimeError):
    pass


class GraphClient(Protocol):
    def run(self, cypher: str, **parameters: Any) -> list[dict[str, Any]]:
        ...


@dataclass(frozen=True)
class GraphNode:
    id: str
    type: str
    label: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "type": self.type, "label": self.label, "data": self.data}


@dataclass(frozen=True)
class GraphEdge:
    id: str
    source: str
    target: str
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "target": self.target,
            "type": self.type,
            "data": self.data,
        }


@dataclass(frozen=True)
class GraphData:
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    summary: dict[str, Any] = field(default_factory=dict)
    facets: dict[str, dict[str, int]] = field(default_factory=dict)
    evidence_coverage: dict[str, Any] = field(default_factory=dict)
    quality_warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [node.to_dict() for node in self.nodes],
            "edges": [edge.to_dict() for edge in self.edges],
            "summary": self.summary,
            "facets": self.facets,
            "evidence_coverage": self.evidence_coverage,
            "quality_warnings": self.quality_warnings,
        }


@dataclass(frozen=True)
class Neo4jImportResult:
    repo_id: str
    node_count: int
    edge_count: int


class Neo4jGraphClient:
    def __init__(self, uri: str, user: str, password: str) -> None:
        from neo4j import GraphDatabase

        self._driver = GraphDatabase.driver(uri, auth=(user, password))

    def run(self, cypher: str, **parameters: Any) -> list[dict[str, Any]]:
        try:
            with self._driver.session() as session:
                result = session.run(cypher, **parameters)
                return [dict(record.data()) for record in result]
        except Exception as exc:
            raise Neo4jUnavailableError(f"Neo4j query failed: {exc}") from exc

    def close(self) -> None:
        self._driver.close()


def create_neo4j_client(uri: str, user: str, password: str) -> Neo4jGraphClient:
    return Neo4jGraphClient(uri, user, password)


def init_graph_schema(client: GraphClient) -> int:
    client.run(
        f"CREATE CONSTRAINT harnessgraph_node_id IF NOT EXISTS "
        f"FOR (n:{BASE_NODE_LABEL}) REQUIRE n.id IS UNIQUE"
    )
    for label in NODE_LABELS:
        client.run(
            f"CREATE CONSTRAINT harnessgraph_{label.lower()}_id IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.id IS UNIQUE"
        )
    return len(NODE_LABELS) + 1


def build_repo_graph(repo_id: str, repo_path: Path, *, run_id: str | None = None) -> GraphData:
    root = repo_path.expanduser().resolve()
    file_index = build_file_index(repo_id, root)
    entity_index = extract_entities(root, file_index)
    evolution_index = mine_git_history(root)
    commit_sha = current_commit_sha(root)

    builder = _GraphBuilder()
    repo_node_id = _repo_node_id(repo_id)
    builder.add_node(
        GraphNode(
            id=repo_node_id,
            type="Repo",
            label=repo_id,
            data={
                "repo_id": repo_id,
                "path": str(root),
                "run_id": run_id,
                "commit_sha": commit_sha,
            },
        )
    )

    file_nodes = _add_file_nodes(builder, repo_node_id, repo_id, file_index, commit_sha)
    _add_entity_nodes(builder, repo_node_id, repo_id, entity_index, file_nodes, commit_sha)
    _add_evolution_nodes(builder, repo_node_id, repo_id, evolution_index, file_nodes)
    operation_index = build_operation_index(repo_id, root, entity_index=entity_index, file_index=file_index, run_id=run_id)
    _add_operation_nodes(builder, repo_node_id, repo_id, operation_index, file_nodes, commit_sha)
    return builder.graph()


def import_repo_graph(client: GraphClient, repo_id: str, repo_path: Path, *, run_id: str | None = None) -> Neo4jImportResult:
    graph = build_repo_graph(repo_id, repo_path, run_id=run_id)
    delete_repo_graph(client, repo_id)
    upsert_graph(client, graph)
    upsert_comparison_relationships(client)
    return Neo4jImportResult(repo_id=repo_id, node_count=len(graph.nodes), edge_count=len(graph.edges))


def delete_repo_graph(client: GraphClient, repo_id: str, *, batch_size: int = 250) -> int:
    total_deleted = 0
    while True:
        rows = client.run(
            """
MATCH (n:HarnessGraphNode {repo_id: $repo_id})
WITH n
LIMIT $batch_size
DETACH DELETE n
RETURN count(n) AS deleted_count
""".strip(),
            repo_id=repo_id,
            batch_size=batch_size,
        )
        if not rows:
            return total_deleted
        value = rows[0].get("deleted_count")
        deleted_count = int(value) if isinstance(value, int) else 0
        total_deleted += deleted_count
        if deleted_count < batch_size:
            return total_deleted


def upsert_graph(client: GraphClient, graph: GraphData) -> None:
    nodes_by_type: dict[str, list[dict[str, Any]]] = {label: [] for label in NODE_LABELS}
    for node in graph.nodes:
        if node.type not in nodes_by_type:
            raise ValueError(f"Unsupported graph node type: {node.type}")
        nodes_by_type[node.type].append(_node_params(node))

    for label, nodes in nodes_by_type.items():
        if not nodes:
            continue
        client.run(
            f"""
UNWIND $nodes AS node
MERGE (n:{BASE_NODE_LABEL} {{id: node.id}})
SET n:{label},
    n.type = node.type,
    n.label = node.label,
    n.repo_id = node.repo_id,
    n.search_tokens = node.search_tokens,
    n.path = node.path,
    n.line_start = node.line_start,
    n.line_end = node.line_end,
    n.evidence_id = node.evidence_id,
    n.commit_sha = node.commit_sha,
    n.source_role = node.source_role,
    n.display_rank = node.display_rank,
    n.harness_signal_score = node.harness_signal_score,
    n.evidence_count = node.evidence_count,
    n.data_json = node.data_json,
    n.updated_at = datetime()
""".strip(),
            nodes=nodes,
        )

    edges_by_type: dict[str, list[dict[str, Any]]] = {relationship: [] for relationship in RELATIONSHIP_TYPES}
    for edge in graph.edges:
        if edge.type not in edges_by_type:
            raise ValueError(f"Unsupported graph relationship type: {edge.type}")
        edges_by_type[edge.type].append(_edge_params(edge))

    for relationship_type, edges in edges_by_type.items():
        if not edges:
            continue
        client.run(
            f"""
UNWIND $edges AS edge
MATCH (source:{BASE_NODE_LABEL} {{id: edge.source}})
MATCH (target:{BASE_NODE_LABEL} {{id: edge.target}})
MERGE (source)-[r:{relationship_type} {{id: edge.id}}]->(target)
SET r.repo_id = edge.repo_id,
    r.data_json = edge.data_json,
    r.updated_at = datetime()
""".strip(),
            edges=edges,
        )


def upsert_comparison_relationships(client: GraphClient) -> None:
    try:
        client.run(
            """
MATCH (left:HarnessGraphNode), (right:HarnessGraphNode)
WHERE left.repo_id IS NOT NULL
  AND right.repo_id IS NOT NULL
  AND left.repo_id < right.repo_id
  AND left.type = right.type
  AND left.type IN ['Skill', 'Command', 'Workflow', 'PluginSurface']
  AND (
    toLower(left.label) = toLower(right.label)
    OR (
      left.type IN ['Skill', 'Command', 'PluginSurface']
      AND any(token IN coalesce(left.search_tokens, []) WHERE token IN coalesce(right.search_tokens, []))
    )
  )
WITH left, right,
  CASE
    WHEN toLower(left.label) = toLower(right.label) THEN '{"basis":"same_type_and_label"}'
    ELSE '{"basis":"same_type_and_shared_token"}'
  END AS data_json
ORDER BY left.type, left.repo_id, left.label, right.repo_id, right.label
LIMIT 2000
MERGE (left)-[r:SIMILAR_TO {id: 'similar:' + left.id + ':' + right.id}]->(right)
SET r.repo_id = 'comparison',
    r.data_json = data_json,
    r.updated_at = datetime()
""".strip()
        )
        client.run(
            """
MATCH (left:Repo), (right:Repo)
WHERE left.repo_id IS NOT NULL
  AND right.repo_id IS NOT NULL
  AND left.repo_id < right.repo_id
MERGE (left)-[r:DIFFERS_FROM {id: 'differs:' + left.id + ':' + right.id}]->(right)
SET r.repo_id = 'comparison',
    r.data_json = '{"basis":"distinct_repo"}',
    r.updated_at = datetime()
""".strip()
        )
    except Exception as exc:
        raise Neo4jUnavailableError(f"Neo4j comparison relationship upsert failed: {exc}") from exc


def get_repo_graph(client: GraphClient, repo_id: str, *, view: GraphView = "overview") -> GraphData:
    if view == "comparison":
        return get_comparison_graph(client)
    return _query_repo_view_graph(client, repo_id=repo_id, view=view)


def get_repo_direct_graph(client: GraphClient, repo_id: str) -> GraphData:
    rows = client.run(
        """
MATCH (repo:Repo {id: $repo_node_id})
OPTIONAL MATCH (repo)-[r]->(target)
WITH repo, collect(DISTINCT target) AS target_nodes, collect(DISTINCT r) AS rel_list
WITH [repo] + target_nodes AS node_list, rel_list
RETURN
  [node IN node_list WHERE node IS NOT NULL |
    {id: node.id, type: node.type, label: node.label, data_json: node.data_json}] AS nodes,
  [rel IN rel_list WHERE rel IS NOT NULL |
    {id: rel.id, source: startNode(rel).id, target: endNode(rel).id, type: type(rel), data_json: rel.data_json}] AS edges
""".strip(),
        repo_node_id=_repo_node_id(repo_id),
    )
    return graph_data_from_rows(rows)


def get_repo_timeline(client: GraphClient, repo_id: str) -> GraphData:
    rows = client.run(
        """
MATCH (repo:Repo {id: $repo_node_id})
OPTIONAL MATCH (repo)-[evolved:EVOLVED_IN]->(commit:Commit)
OPTIONAL MATCH (commit)-[change_rel]->(change:ChangeEvent)
WITH
  repo,
  collect(DISTINCT commit) AS commit_nodes,
  collect(DISTINCT change) AS change_nodes,
  collect(DISTINCT evolved) AS evolved_rels,
  collect(DISTINCT change_rel) AS change_rels
WITH [repo] + commit_nodes + change_nodes AS node_list, evolved_rels + change_rels AS rel_list
RETURN
  [node IN node_list WHERE node IS NOT NULL |
    {id: node.id, type: node.type, label: node.label, data_json: node.data_json}] AS nodes,
  [rel IN rel_list WHERE rel IS NOT NULL |
    {id: rel.id, source: startNode(rel).id, target: endNode(rel).id, type: type(rel), data_json: rel.data_json}] AS edges
""".strip(),
        repo_node_id=_repo_node_id(repo_id),
    )
    return graph_data_from_rows(rows)


def get_comparison_graph(client: GraphClient, *, edge_limit: int = 500) -> GraphData:
    rows = client.run(
        """
/* harnessgraph:comparison_repos */
MATCH (repo:Repo)
RETURN
  collect({id: repo.id, type: repo.type, label: repo.label, data_json: repo.data_json}) AS nodes,
  [] AS edges
""".strip()
    )
    rows.extend(
        client.run(
            """
/* harnessgraph:comparison_graph */
MATCH (source:HarnessGraphNode)-[rel]->(target:HarnessGraphNode)
WHERE type(rel) IN $edge_types
WITH DISTINCT source, rel, target
ORDER BY type(rel), source.repo_id, source.label, target.repo_id, target.label
LIMIT $edge_limit
RETURN
  collect(DISTINCT {id: source.id, type: source.type, label: source.label, data_json: source.data_json})
  + collect(DISTINCT {id: target.id, type: target.type, label: target.label, data_json: target.data_json}) AS nodes,
  collect(DISTINCT {id: rel.id, source: startNode(rel).id, target: endNode(rel).id, type: type(rel), data_json: rel.data_json}) AS edges
""".strip(),
            edge_types=list(VIEW_EDGE_TYPES["comparison"]),
            edge_limit=edge_limit,
        )
    )
    return graph_data_from_rows(rows)


def _query_repo_view_graph(client: GraphClient, *, repo_id: str, view: GraphView, node_limit: int = 500) -> GraphData:
    rows: list[dict[str, Any]] = []
    per_type_limit = max(20, node_limit // max(len(VIEW_NODE_TYPES[view]), 1))
    for node_type in VIEW_NODE_TYPES[view]:
        rows.extend(
            client.run(
                """
/* harnessgraph:view_nodes */
MATCH (n:HarnessGraphNode {repo_id: $repo_id})
WHERE n.type = $node_type
WITH n
ORDER BY coalesce(n.display_rank, 100000), n.label
LIMIT $node_limit
RETURN
  collect({id: n.id, type: n.type, label: n.label, data_json: n.data_json}) AS nodes,
  [] AS edges
""".strip(),
                repo_id=repo_id,
                node_type=node_type,
                node_limit=1 if node_type == "Repo" else per_type_limit,
            )
        )

    node_graph = graph_data_from_rows(rows)
    node_ids = [node.id for node in node_graph.nodes]
    if not node_ids:
        return node_graph

    rows.extend(
        client.run(
            """
/* harnessgraph:view_edges */
MATCH (source:HarnessGraphNode)-[rel]->(target:HarnessGraphNode)
WHERE source.id IN $node_ids
  AND target.id IN $node_ids
  AND type(rel) IN $edge_types
WITH DISTINCT rel
LIMIT $edge_limit
RETURN
  [] AS nodes,
  collect({id: rel.id, source: startNode(rel).id, target: endNode(rel).id, type: type(rel), data_json: rel.data_json}) AS edges
""".strip(),
            node_ids=node_ids,
            edge_types=list(VIEW_EDGE_TYPES[view]),
            edge_limit=node_limit * 4,
        )
    )
    return graph_data_from_rows(rows)


def run_named_query(client: GraphClient, name: str, *, repo_id: str | None = None) -> GraphData:
    if name in {"repo_graph", "repo_overview", "overview"}:
        if repo_id is None:
            raise ValueError(f"{name} query requires repo_id.")
        return get_repo_graph(client, repo_id, view="overview")
    if name in {"workflow_graph", "workflow"}:
        if repo_id is None:
            raise ValueError(f"{name} query requires repo_id.")
        return get_repo_graph(client, repo_id, view="workflow")
    if name in {"skill_command_graph", "skill_command"}:
        if repo_id is None:
            raise ValueError(f"{name} query requires repo_id.")
        return get_repo_graph(client, repo_id, view="skill_command")
    if name in {"evolution_graph", "timeline", "evolution"}:
        if repo_id is None:
            raise ValueError(f"{name} query requires repo_id.")
        return get_repo_graph(client, repo_id, view="evolution")
    if name in {"comparison_graph", "comparison"}:
        return get_comparison_graph(client)
    if name == "repos":
        rows = client.run(
            """
MATCH (repo:Repo)
RETURN
  collect({id: repo.id, type: repo.type, label: repo.label, data_json: repo.data_json}) AS nodes,
  [] AS edges
""".strip()
        )
        return graph_data_from_rows(rows)
    raise ValueError(f"Unknown graph query: {name}")


def graph_schema_metadata() -> dict[str, Any]:
    return {
        "node_labels": list(NODE_LABELS),
        "relationship_types": list(RELATIONSHIP_TYPES),
    }


def _annotate_graph(nodes: list[GraphNode], edges: list[GraphEdge]) -> GraphData:
    degree_counts: Counter[str] = Counter()
    supported_node_ids: set[str] = set()
    for edge in edges:
        degree_counts[edge.source] += 1
        degree_counts[edge.target] += 1
        if edge.type == "SUPPORTED_BY":
            supported_node_ids.add(edge.source)

    annotated_nodes: list[GraphNode] = []
    for node in nodes:
        data = dict(node.data)
        evidence_count = _int_or_zero(data.get("evidence_count"))
        if isinstance(data.get("evidence_id"), str) and data.get("evidence_id"):
            evidence_count = max(evidence_count, 1)
        if node.id in supported_node_ids:
            evidence_count = max(evidence_count, 1)
        harness_signal_score = _int_or_zero(data.get("harness_signal_score")) or _harness_signal_score(node)
        display_rank = _display_rank(node, harness_signal_score, evidence_count, degree_counts[node.id])
        data.update(
            {
                "degree": degree_counts[node.id],
                "evidence_count": evidence_count,
                "harness_signal_score": harness_signal_score,
                "display_rank": display_rank,
            }
        )
        annotated_nodes.append(GraphNode(id=node.id, type=node.type, label=node.label, data=data))

    annotated_edges = [
        GraphEdge(
            id=edge.id,
            source=edge.source,
            target=edge.target,
            type=edge.type,
            data={
                **edge.data,
                "analysis_role": _edge_analysis_role(edge.type),
                "confidence": edge.data.get("confidence", 1.0),
                "evidence_count": edge.data.get("evidence_count", 1 if edge.type in {"SUPPORTED_BY", "EXTRACTED_FROM"} else 0),
            },
        )
        for edge in edges
    ]
    supportable_nodes = [node for node in annotated_nodes if node.type in SUPPORT_REQUIRED_TYPES]
    supported_count = sum(1 for node in supportable_nodes if node.data.get("evidence_count"))
    evidence_ratio = supported_count / len(supportable_nodes) if supportable_nodes else 1.0
    node_type_counts = Counter(node.type for node in annotated_nodes)
    edge_type_counts = Counter(edge.type for edge in annotated_edges)
    quality_warnings = []
    if evidence_ratio < 0.95:
        quality_warnings.append(f"Evidence coverage is {evidence_ratio:.0%}; some claim-like nodes lack SUPPORT_BY edges.")
    if node_type_counts.get("File", 0) > sum(node_type_counts.get(node_type, 0) for node_type in SUPPORT_REQUIRED_TYPES):
        quality_warnings.append("File nodes outnumber extracted harness entities; use typed filters for analyst review.")
    return GraphData(
        nodes=sorted(annotated_nodes, key=lambda node: (int(node.data.get("display_rank", 100000)), node.type, node.label)),
        edges=sorted(annotated_edges, key=lambda edge: (edge.type, edge.source, edge.target)),
        summary={
            "node_count": len(annotated_nodes),
            "edge_count": len(annotated_edges),
            "top_node_types": dict(node_type_counts.most_common(8)),
            "top_edge_types": dict(edge_type_counts.most_common(8)),
        },
        facets={
            "node_types": dict(sorted(node_type_counts.items())),
            "edge_types": dict(sorted(edge_type_counts.items())),
        },
        evidence_coverage={
            "supportable_node_count": len(supportable_nodes),
            "supported_node_count": supported_count,
            "ratio": evidence_ratio,
        },
        quality_warnings=quality_warnings,
    )


def graph_data_from_rows(rows: list[dict[str, Any]]) -> GraphData:
    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}

    for row in rows:
        for raw_node in row.get("nodes") or []:
            node = _node_from_query_value(raw_node)
            nodes[node.id] = node
        for raw_edge in row.get("edges") or []:
            edge = _edge_from_query_value(raw_edge)
            edges[edge.id] = edge

    return _annotate_graph(list(nodes.values()), list(edges.values()))


def current_commit_sha(repo_path: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            check=True,
            text=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    commit = result.stdout.strip()
    return commit or None


class _GraphBuilder:
    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[str, GraphEdge] = {}

    def add_node(self, node: GraphNode) -> None:
        existing = self.nodes.get(node.id)
        if existing is None:
            self.nodes[node.id] = node
            return
        merged_data = {**existing.data, **node.data}
        self.nodes[node.id] = GraphNode(id=node.id, type=node.type, label=node.label, data=merged_data)

    def add_edge(self, source: str, relationship_type: str, target: str, data: dict[str, Any] | None = None) -> None:
        edge = GraphEdge(
            id=_edge_id(source, relationship_type, target),
            source=source,
            target=target,
            type=relationship_type,
            data=data or {},
        )
        self.edges[edge.id] = edge

    def graph(self) -> GraphData:
        return _annotate_graph(list(self.nodes.values()), list(self.edges.values()))


def _add_file_nodes(
    builder: _GraphBuilder,
    repo_node_id: str,
    repo_id: str,
    file_index: dict[str, Any],
    commit_sha: str | None,
) -> dict[str, str]:
    file_nodes: dict[str, str] = {}
    for file_record in file_index.get("files", []):
        path = str(file_record.get("path", ""))
        if not path:
            continue
        node_id = _file_node_id(repo_id, path)
        file_nodes[path] = node_id
        builder.add_node(
            GraphNode(
                id=node_id,
                type="File",
                label=path,
                data={
                    "repo_id": repo_id,
                    "path": path,
                    "commit_sha": commit_sha,
                    "category": file_record.get("category"),
                    "extension": file_record.get("extension"),
                    "size_bytes": file_record.get("size_bytes"),
                    "is_markdown": file_record.get("is_markdown"),
                    "is_source": file_record.get("is_source"),
                    "is_config": file_record.get("is_config"),
                },
            )
        )
        builder.add_edge(repo_node_id, "HAS_FILE", node_id, {"repo_id": repo_id, "path": path})
    return file_nodes


def _add_entity_nodes(
    builder: _GraphBuilder,
    repo_node_id: str,
    repo_id: str,
    entity_index: dict[str, Any],
    file_nodes: dict[str, str],
    commit_sha: str | None,
) -> None:
    entity_node_ids = {
        str(entity.get("entity_id")): _entity_node_id(repo_id, str(entity.get("entity_id")))
        for entity in entity_index.get("entities", [])
        if entity.get("entity_id")
    }
    entities_by_path: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}
    for entity in entity_index.get("entities", []):
        path = str(entity.get("path", ""))
        if not path:
            continue
        label = _entity_node_label(entity)
        node_id = _entity_node_id(repo_id, str(entity.get("entity_id") or path))
        entities_by_path.setdefault(path, []).append((node_id, label, entity))
        builder.add_node(
            GraphNode(
                id=node_id,
                type=label,
                label=str(entity.get("name") or path),
                data={
                    "repo_id": repo_id,
                    "entity_id": entity.get("entity_id"),
                    "entity_type": entity.get("entity_type"),
                    "path": path,
                    "line_start": entity.get("line_start") or entity.get("start_line"),
                    "line_end": entity.get("line_end") or entity.get("end_line"),
                    "category": entity.get("category"),
                    "commit_sha": commit_sha,
                    "evidence_id": entity.get("evidence_ref"),
                    "metadata": entity.get("metadata", {}),
                },
            )
        )
        builder.add_edge(
            repo_node_id,
            REPO_ENTITY_RELATIONSHIPS.get(label, "MENTIONS"),
            node_id,
            {"repo_id": repo_id, "path": path, "entity_type": entity.get("entity_type")},
        )
        file_node_id = file_nodes.get(path)
        if file_node_id is not None:
            builder.add_edge(file_node_id, "MENTIONS", node_id, {"repo_id": repo_id, "path": path})

        parent_entity_id = entity.get("parent_entity_id") or entity.get("workflow_entity_id")
        parent_node_id = entity_node_ids.get(str(parent_entity_id)) if parent_entity_id else None
        if parent_node_id is not None and node_id != parent_node_id:
            relation_type = "HAS_STEP" if label == "WorkflowStep" else "MENTIONS"
            policy = _direct_relation_policy("HAS_STEP") if relation_type == "HAS_STEP" else _weak_relation_policy()
            builder.add_edge(parent_node_id, relation_type, node_id, {"repo_id": repo_id, **policy, "policy_version": policy_version()})

        evidence_node_id = _add_source_evidence_node(builder, repo_id, entity, commit_sha)
        if evidence_node_id is not None:
            builder.add_edge(node_id, "SUPPORTED_BY", evidence_node_id, {"repo_id": repo_id})
            builder.add_edge(node_id, "EXTRACTED_FROM", evidence_node_id, {"repo_id": repo_id})
            if file_node_id is not None:
                builder.add_edge(evidence_node_id, "EXTRACTED_FROM", file_node_id, {"repo_id": repo_id, "path": path})

    _add_same_file_entity_relationships(builder, repo_id, entities_by_path)


def _add_evolution_nodes(
    builder: _GraphBuilder,
    repo_node_id: str,
    repo_id: str,
    evolution_index: dict[str, Any],
    file_nodes: dict[str, str],
) -> None:
    for event in evolution_index.get("events", []):
        commit = str(event.get("commit") or "")
        if not commit:
            continue
        commit_node_id = _commit_node_id(repo_id, commit)
        builder.add_node(
            GraphNode(
                id=commit_node_id,
                type="Commit",
                label=commit[:12],
                data={
                    "repo_id": repo_id,
                    "commit_sha": commit,
                    "date": event.get("date"),
                    "subject": event.get("subject"),
                },
            )
        )
        builder.add_edge(repo_node_id, "EVOLVED_IN", commit_node_id, {"repo_id": repo_id, "commit_sha": commit})

        for index, change in enumerate(event.get("changes", []), start=1):
            path = str(change.get("path") or "")
            if not path:
                continue
            file_node_id = file_nodes.get(path)
            if file_node_id is None:
                file_node_id = _file_node_id(repo_id, path)
                file_nodes[path] = file_node_id
                builder.add_node(
                    GraphNode(
                        id=file_node_id,
                        type="File",
                        label=path,
                        data={
                            "repo_id": repo_id,
                            "path": path,
                            "category": classify_path(path),
                            "commit_sha": commit,
                        },
                    )
                )
                builder.add_edge(repo_node_id, "HAS_FILE", file_node_id, {"repo_id": repo_id, "path": path})

            status = str(change.get("status") or "")
            event_type = str(change.get("event_type") or "")
            change_node_id = _change_event_node_id(repo_id, commit, path, status, index)
            builder.add_node(
                GraphNode(
                    id=change_node_id,
                    type="ChangeEvent",
                    label=f"{event_type or status} {path}".strip(),
                    data={
                        "repo_id": repo_id,
                        "commit_sha": commit,
                        "date": event.get("date"),
                        "subject": event.get("subject"),
                        "status": status,
                        "path": path,
                        "event_type": event_type or None,
                        "category": change.get("category"),
                    },
                )
            )
            builder.add_edge(commit_node_id, "TOUCHED", file_node_id, {"repo_id": repo_id, "path": path})
            builder.add_edge(
                commit_node_id,
                _relationship_for_git_status(status),
                change_node_id,
                {"repo_id": repo_id, "status": status, "path": path},
            )
            builder.add_edge(change_node_id, "AFFECTED", file_node_id, {"repo_id": repo_id, "path": path})
            builder.add_edge(change_node_id, "EVOLVED_IN", commit_node_id, {"repo_id": repo_id, "commit_sha": commit})

            evidence_node_id = _add_change_evidence_node(builder, repo_id, commit, path, status)
            builder.add_edge(change_node_id, "SUPPORTED_BY", evidence_node_id, {"repo_id": repo_id})
            builder.add_edge(change_node_id, "EXTRACTED_FROM", evidence_node_id, {"repo_id": repo_id})


def _add_operation_nodes(
    builder: _GraphBuilder,
    repo_node_id: str,
    repo_id: str,
    operation_index: dict[str, Any],
    file_nodes: dict[str, str],
    commit_sha: str | None,
) -> None:
    op_node_ids: set[str] = set()
    for node in operation_index.get("nodes", []):
        if not isinstance(node, dict):
            continue
        node_id = str(node.get("id") or "")
        node_type = str(node.get("type") or "")
        label = str(node.get("label") or node_type)
        if not node_id or node_type not in NODE_LABELS:
            continue
        op_node_ids.add(node_id)
        path = node.get("path") if isinstance(node.get("path"), str) else None
        builder.add_node(
            GraphNode(
                id=node_id,
                type=node_type,
                label=label,
                data={
                    "repo_id": repo_id,
                    "path": path,
                    "line_start": node.get("line_start"),
                    "line_end": node.get("line_end"),
                    "commit_sha": node.get("commit_sha") if isinstance(node.get("commit_sha"), str) else commit_sha,
                    "evidence_id": node.get("evidence_id"),
                    "source_role": "operation_map",
                    "metadata": node.get("metadata", {}),
                },
            )
        )
        repo_relation = REPO_ENTITY_RELATIONSHIPS.get(node_type, "MENTIONS")
        builder.add_edge(repo_node_id, repo_relation, node_id, {"repo_id": repo_id, "source_role": "operation_map"})
        if path and path in file_nodes:
            builder.add_edge(file_nodes[path], "MENTIONS", node_id, {"repo_id": repo_id, "path": path, "source_role": "operation_map"})
        evidence_id = node.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id:
            evidence_node_id = _add_operation_evidence_node(builder, repo_id, node, commit_sha)
            builder.add_edge(node_id, "SUPPORTED_BY", evidence_node_id, {"repo_id": repo_id, "source_role": "operation_map"})
            if path and path in file_nodes:
                builder.add_edge(evidence_node_id, "EXTRACTED_FROM", file_nodes[path], {"repo_id": repo_id, "path": path})

    for edge in operation_index.get("edges", []):
        if not isinstance(edge, dict):
            continue
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        edge_type = str(edge.get("type") or "")
        if source not in op_node_ids or target not in op_node_ids or edge_type not in RELATIONSHIP_TYPES:
            continue
        data = {
            "repo_id": repo_id,
            "source_role": "operation_map",
            "path": edge.get("path"),
            "line_start": edge.get("line_start"),
            "line_end": edge.get("line_end"),
            "evidence_id": edge.get("evidence_id"),
            "detector_id": edge.get("detector_id"),
            "confidence": edge.get("confidence", 1.0),
            "display_default": edge.get("display_default", True),
            "metadata": edge.get("metadata", {}),
        }
        builder.add_edge(source, edge_type, target, data)
        evidence_id = edge.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id:
            evidence_node_id = _add_operation_evidence_node(builder, repo_id, edge, commit_sha)
            builder.add_edge(source, "SUPPORTED_BY", evidence_node_id, {"repo_id": repo_id, "source_role": "operation_map"})


def _add_operation_evidence_node(
    builder: _GraphBuilder,
    repo_id: str,
    subject: dict[str, Any],
    commit_sha: str | None,
) -> str:
    evidence_id = str(subject.get("evidence_id") or _evidence_node_id(repo_id, "operation", str(subject.get("id") or "")))
    path = subject.get("path") if isinstance(subject.get("path"), str) else None
    line_start = subject.get("line_start")
    line_end = subject.get("line_end")
    label = f"{path}:{line_start}-{line_end}" if path and line_start else str(subject.get("label") or evidence_id)
    builder.add_node(
        GraphNode(
            id=evidence_id,
            type="Evidence",
            label=label,
            data={
                "repo_id": repo_id,
                "evidence_kind": "operation",
                "path": path,
                "line_start": line_start,
                "line_end": line_end,
                "commit_sha": subject.get("commit_sha") if isinstance(subject.get("commit_sha"), str) else commit_sha,
                "evidence_id": evidence_id,
                "subject_id": subject.get("id"),
                "subject_type": subject.get("type"),
            },
        )
    )
    return evidence_id


def _add_source_evidence_node(
    builder: _GraphBuilder,
    repo_id: str,
    entity: dict[str, Any],
    commit_sha: str | None,
) -> str | None:
    path = str(entity.get("path") or "")
    start_line = entity.get("line_start") or entity.get("start_line")
    end_line = entity.get("line_end") or entity.get("end_line")
    if not path or start_line is None or end_line is None:
        return None
    node_id = str(entity.get("evidence_ref") or _evidence_node_id(repo_id, "source", path, str(start_line), str(end_line), commit_sha or ""))
    raw_evidence = entity.get("evidence")
    evidence: dict[str, Any] = raw_evidence if isinstance(raw_evidence, dict) else {}
    builder.add_node(
        GraphNode(
            id=node_id,
            type="Evidence",
            label=f"{path}:{start_line}-{end_line}",
            data={
                "repo_id": repo_id,
                "evidence_kind": "source",
                "path": path,
                "line_start": start_line,
                "line_end": end_line,
                "commit_sha": commit_sha,
                "entity_id": entity.get("entity_id"),
                "entity_type": entity.get("entity_type"),
                "evidence_id": node_id,
                "snippet_hash": evidence.get("snippet_hash"),
            },
        )
    )
    return node_id


def _add_change_evidence_node(
    builder: _GraphBuilder,
    repo_id: str,
    commit: str,
    path: str,
    status: str,
) -> str:
    node_id = _evidence_node_id(repo_id, "git_change", commit, path, status)
    builder.add_node(
        GraphNode(
            id=node_id,
            type="Evidence",
            label=f"{commit[:12]} {path}",
            data={
                "repo_id": repo_id,
                "evidence_kind": "git_change",
                "path": path,
                "commit_sha": commit,
                "status": status,
            },
        )
    )
    return node_id


def _add_same_file_entity_relationships(
    builder: _GraphBuilder,
    repo_id: str,
    entities_by_path: dict[str, list[tuple[str, str, dict[str, Any]]]],
) -> None:
    for path, records in entities_by_path.items():
        by_label: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for node_id, label, entity in records:
            by_label.setdefault(label, []).append((node_id, entity))

        for skill_id, _skill in by_label.get("Skill", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for command_id, command in by_label.get("Command", []):
                builder.add_edge(skill_id, "DEFINES_COMMAND", command_id, {**_entity_edge_data(repo_id, path, command), **weak})
            for workflow_id, workflow in by_label.get("Workflow", []):
                policy = _direct_relation_policy("IMPLEMENTS") if _is_skill_file(path) else _weak_relation_policy()
                builder.add_edge(skill_id, "IMPLEMENTS", workflow_id, {**_entity_edge_data(repo_id, path, workflow), **_edge_policy_data(policy, repo_id)})

        for workflow_id, _workflow in by_label.get("Workflow", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for command_id, command in by_label.get("Command", []):
                builder.add_edge(workflow_id, "MENTIONS", command_id, {**_entity_edge_data(repo_id, path, command), **weak})
            for step_id, step in by_label.get("WorkflowStep", []):
                builder.add_edge(workflow_id, "HAS_STEP", step_id, {**_entity_edge_data(repo_id, path, step), **weak})

        for agent_id, _agent in by_label.get("AgentRole", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for target_label in ("Workflow", "WorkflowStep", "Skill", "Command", "Hook"):
                for target_id, target in by_label.get(target_label, []):
                    builder.add_edge(agent_id, "ENFORCES", target_id, {**_entity_edge_data(repo_id, path, target), **weak})

        for plugin_id, _plugin in by_label.get("PluginSurface", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for target_label in ("Skill", "Command", "Hook"):
                for target_id, target in by_label.get(target_label, []):
                    builder.add_edge(plugin_id, "IMPLEMENTS", target_id, {**_entity_edge_data(repo_id, path, target), **weak})
            for agent_id, agent in by_label.get("AgentRole", []):
                builder.add_edge(
                    plugin_id,
                    "HAS_AGENT_ROLE",
                    agent_id,
                    {**_entity_edge_data(repo_id, path, agent), **_edge_policy_data(_direct_relation_policy("EXPOSES"), repo_id)},
                )

        for hook_id, _hook in by_label.get("Hook", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for workflow_id, workflow in by_label.get("Workflow", []):
                builder.add_edge(hook_id, "IMPLEMENTS", workflow_id, {**_entity_edge_data(repo_id, path, workflow), **weak})

        for concept_id, _concept in by_label.get("Concept", []):
            weak = _edge_policy_data(_weak_relation_policy(), repo_id)
            for target_label in ("Skill", "Command", "AgentRole", "Hook", "Workflow", "WorkflowStep", "PluginSurface"):
                for target_id, target in by_label.get(target_label, []):
                    builder.add_edge(concept_id, "MENTIONS", target_id, {**_entity_edge_data(repo_id, path, target), **weak})


def _entity_edge_data(repo_id: str, path: str, entity: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo_id": repo_id,
        "path": path,
        "entity_id": entity.get("entity_id"),
        "entity_type": entity.get("entity_type"),
        "evidence_id": entity.get("evidence_ref"),
    }


def _direct_relation_policy(relation_type: str) -> dict[str, Any]:
    raw = DIRECT_RELATION_POLICY.get(relation_type)
    if isinstance(raw, dict):
        return {
            "confidence": float(raw.get("confidence", 1.0)),
            "relation_source": str(raw.get("relation_source") or "direct_extraction"),
            "evidence_kind": str(raw.get("evidence_kind") or "source"),
            "display_default": bool(raw.get("display_default", True)),
        }
    return {"confidence": 1.0, "relation_source": "direct_extraction", "evidence_kind": "source", "display_default": True}


def _weak_relation_policy() -> dict[str, Any]:
    return {
        "confidence": float(WEAK_RELATION_POLICY.get("confidence", 0.4)),
        "relation_source": str(WEAK_RELATION_POLICY.get("relation_source") or "co_location"),
        "evidence_kind": str(WEAK_RELATION_POLICY.get("evidence_kind") or "shared_path"),
        "display_default": bool(WEAK_RELATION_POLICY.get("display_default", False)),
    }


def _edge_policy_data(policy: dict[str, Any], repo_id: str) -> dict[str, Any]:
    return {
        "repo_id": repo_id,
        "confidence": float(policy.get("confidence") or 0),
        "relation_source": str(policy.get("relation_source") or "unknown"),
        "evidence_kind": str(policy.get("evidence_kind") or "unknown"),
        "display_default": bool(policy.get("display_default", True)),
        "policy_version": policy_version(),
    }


def _is_skill_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return PurePosixPath(path).name.lower() == "skill.md" and "skills" in {part.lower() for part in parts}


def _entity_node_label(entity: dict[str, Any]) -> str:
    entity_type = str(entity.get("entity_type") or "")
    name = str(entity.get("name") or "").lower()
    path = str(entity.get("path") or "").lower()
    if entity_type == "workflow_step":
        return "WorkflowStep"
    if "workflow" in name or "workflow" in path:
        return "Workflow"
    if name.startswith("step ") or "/steps/" in path:
        return "WorkflowStep"
    return ENTITY_LABELS.get(entity_type, "Concept")


def _relationship_for_git_status(status: str) -> str:
    normalized = status.upper()
    if normalized.startswith("A"):
        return "INTRODUCED"
    if normalized.startswith(("M", "R", "C")):
        return "MODIFIED"
    return "AFFECTED"


def _node_params(node: GraphNode) -> dict[str, Any]:
    return {
        "id": node.id,
        "type": node.type,
        "label": node.label,
        "repo_id": node.data.get("repo_id"),
        "search_tokens": _search_tokens(node.label),
        "path": node.data.get("path"),
        "line_start": node.data.get("line_start"),
        "line_end": node.data.get("line_end"),
        "evidence_id": node.data.get("evidence_id"),
        "commit_sha": node.data.get("commit_sha"),
        "source_role": node.data.get("source_role") or node.data.get("entity_type"),
        "display_rank": node.data.get("display_rank"),
        "harness_signal_score": node.data.get("harness_signal_score"),
        "evidence_count": node.data.get("evidence_count"),
        "data_json": json.dumps(node.data, sort_keys=True),
    }


def _edge_params(edge: GraphEdge) -> dict[str, Any]:
    return {
        "id": edge.id,
        "source": edge.source,
        "target": edge.target,
        "repo_id": edge.data.get("repo_id"),
        "data_json": json.dumps(edge.data, sort_keys=True),
    }


def _node_from_query_value(value: dict[str, Any]) -> GraphNode:
    return GraphNode(
        id=str(value.get("id")),
        type=str(value.get("type")),
        label=str(value.get("label")),
        data=_decode_data_json(value.get("data_json")),
    )


def _edge_from_query_value(value: dict[str, Any]) -> GraphEdge:
    return GraphEdge(
        id=str(value.get("id")),
        source=str(value.get("source")),
        target=str(value.get("target")),
        type=str(value.get("type")),
        data=_decode_data_json(value.get("data_json")),
    )


def _decode_data_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value:
        return {}
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _repo_node_id(repo_id: str) -> str:
    return f"repo:{repo_id}"


def _file_node_id(repo_id: str, path: str) -> str:
    return f"file:{repo_id}:{_digest(path)}"


def _entity_node_id(repo_id: str, entity_id: str) -> str:
    return f"entity:{repo_id}:{_digest(entity_id)}"


def _evidence_node_id(repo_id: str, *parts: str) -> str:
    return f"evidence:{repo_id}:{_digest('|'.join(parts))}"


def _commit_node_id(repo_id: str, commit: str) -> str:
    return f"commit:{repo_id}:{commit}"


def _change_event_node_id(repo_id: str, commit: str, path: str, status: str, index: int) -> str:
    return f"change:{repo_id}:{_digest(f'{commit}|{path}|{status}|{index}')}"


def _edge_id(source: str, relationship_type: str, target: str) -> str:
    return f"edge:{_digest(f'{source}|{relationship_type}|{target}')}"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def _search_tokens(label: str) -> list[str]:
    stopwords = {
        "agent",
        "agents",
        "claude",
        "codex",
        "command",
        "commands",
        "config",
        "docs",
        "guide",
        "harness",
        "mode",
        "plugin",
        "plugins",
        "readme",
        "skill",
        "skills",
        "workflow",
        "workflows",
    }
    normalized = "".join(character.lower() if character.isalnum() else " " for character in label)
    tokens = []
    for token in normalized.split():
        if len(token) < 4 or token in stopwords or token in tokens:
            continue
        tokens.append(token)
    return tokens[:6]


def _int_or_zero(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return 0


def _harness_signal_score(node: GraphNode) -> int:
    material = f"{node.type} {node.label} {node.data.get('path', '')} {json.dumps(node.data.get('metadata', {}), sort_keys=True, default=str)}"
    normalized = "".join(character.lower() if character.isalnum() else " " for character in material)
    tokens = set(normalized.split())
    score = 0
    score += 20 if node.type in SUPPORT_REQUIRED_TYPES else 0
    score += 10 if node.type in {"Workflow", "Skill", "Command", "Hook", "PluginSurface", "AgentRole"} else 0
    score += min(50, 5 * len(tokens & HARNESS_SIGNAL_TERMS))
    path = str(node.data.get("path") or "").lower()
    if any(part in path for part in ("/skills/", "/commands/", "/hooks/", ".codex-plugin", ".claude-plugin", ".cursor-plugin")):
        score += 20
    if path.endswith(("agents.md", "claude.md", "gemini.md", "skill.md")):
        score += 20
    if "changelog" in path or "release" in path:
        score -= 15
    if node.type == "Evidence":
        score -= 30
    return max(0, min(100, score))


def _display_rank(node: GraphNode, harness_signal_score: int, evidence_count: int, degree: int) -> int:
    base_rank = TYPE_BASE_RANK.get(node.type, 80) * 1000
    signal_bonus = harness_signal_score * 8
    evidence_bonus = min(evidence_count, 5) * 30
    degree_bonus = min(degree, 20) * 8
    return max(0, base_rank - signal_bonus - evidence_bonus - degree_bonus)


def _edge_analysis_role(edge_type: str) -> str:
    if edge_type in {"SUPPORTED_BY", "EXTRACTED_FROM"}:
        return "evidence"
    if edge_type in {"HAS_WORKFLOW", "HAS_STEP", "IMPLEMENTS", "ENFORCES"}:
        return "workflow_structure"
    if edge_type in {"HAS_SKILL", "DEFINES_COMMAND", "HAS_HOOK", "HAS_AGENT_ROLE"}:
        return "harness_surface"
    if edge_type in {"EVOLVED_IN", "TOUCHED", "INTRODUCED", "MODIFIED", "AFFECTED"}:
        return "evolution"
    if edge_type in {"SIMILAR_TO", "DIFFERS_FROM"}:
        return "comparison"
    return "context"
