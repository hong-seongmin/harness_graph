from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.analyst import repo_evolution_themes
from apps.api.harnessgraph_api.services.operation_map import repo_operation_map
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Repo

CLUSTERS: dict[str, tuple[str, str]] = {
    "entry": ("Entry Surfaces", "Commands, hook events, and plugin surfaces that start harness behavior."),
    "capability": ("Capabilities", "Skills, workflows, workflow steps, and concepts users or agents enter."),
    "runtime": ("Runtime / Hooks", "Runtime operations and hook handlers that route behavior."),
    "agent": ("Agents / Prompts", "Agent roles and prompt templates involved in delegation."),
    "state": ("State / Evidence", "State stores, artifacts, and evidence anchors used by the harness."),
    "other": ("Other Signals", "Additional extracted signals that do not fit the primary harness clusters."),
}

TYPE_CLUSTER = {
    "Command": "entry",
    "HookEvent": "entry",
    "PluginSurface": "entry",
    "Skill": "capability",
    "Workflow": "capability",
    "WorkflowStep": "capability",
    "Concept": "capability",
    "RuntimeOperation": "runtime",
    "HookHandler": "runtime",
    "AgentRole": "agent",
    "PromptTemplate": "agent",
    "StateStore": "state",
    "Evidence": "state",
}

STAGE_LABELS: dict[str, tuple[str, str]] = {
    "initial_surfaces": (
        "Initial Surfaces",
        "Plugin, instruction, and documentation surfaces that make the harness discoverable.",
    ),
    "skill_expansion": (
        "Skill Expansion",
        "Skill and command surface changes that expand what the harness can do.",
    ),
    "runtime_hooks": (
        "Runtime / Hook Expansion",
        "Runtime, hook, and integration changes that affect how behavior is executed.",
    ),
    "delegation": (
        "Agent Delegation Expansion",
        "Workflow and delegation changes that affect how agents or workers are coordinated.",
    ),
    "state_persistence": (
        "State / Persistence Changes",
        "State, config, and persistence changes that affect durable harness behavior.",
    ),
    "repository": (
        "Repository Evolution",
        "Other repo-level changes that still affect the harness reading path.",
    ),
}


async def repo_start_map(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    operation_map = await repo_operation_map(session, store, repo)
    operations = _operations(operation_map)
    starts: list[dict[str, Any]] = []

    for operation in operations:
        aliases = operation.get("entry_surfaces") or operation.get("activation_aliases") or []
        if not isinstance(aliases, list) or not aliases:
            starts.append(_start_entry(operation, None))
            continue
        starts.append(_start_entry(operation, aliases[0] if isinstance(aliases[0], dict) else None))

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": operation_map.get("run_id"),
        "summary": {
            "start_count": len(starts),
            "operation_count": len(operations),
            "evidence_coverage": operation_map.get("summary", {}).get("evidence_edge_coverage", 0),
        },
        "starts": starts,
        "operations": _operation_refs(operations),
        "warnings": operation_map.get("warnings", []),
    }


async def repo_system_map(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    operation_map = await repo_operation_map(session, store, repo)
    operations = _operations(operation_map)
    nodes = _node_lookup(operation_map)
    relation_counts: dict[str, int] = defaultdict(int)
    relation_evidence_counts: dict[str, int] = defaultdict(int)
    relation_confidence: dict[str, list[float]] = defaultdict(list)
    node_operation_ids: dict[str, set[str]] = defaultdict(set)
    node_relation_counts: dict[str, int] = defaultdict(int)

    for operation in operations:
        operation_id = str(operation.get("id"))
        for item in _operation_items(operation):
            if isinstance(item.get("id"), str):
                node_operation_ids[str(item["id"])].add(operation_id)
        for edge in operation.get("trace_edges", []):
            if not isinstance(edge, dict):
                continue
            source_id = str(edge.get("source") or "")
            target_id = str(edge.get("target") or "")
            source_cluster = _cluster_for_node(nodes.get(source_id), edge.get("source_type"))
            target_cluster = _cluster_for_node(nodes.get(target_id), edge.get("target_type"))
            relation_key = f"{source_cluster}:{target_cluster}:{edge.get('type')}"
            relation_counts[relation_key] += 1
            if edge.get("evidence_id"):
                relation_evidence_counts[relation_key] += 1
            relation_confidence[relation_key].append(_float(edge.get("confidence")))
            if source_id:
                node_relation_counts[source_id] += 1
            if target_id:
                node_relation_counts[target_id] += 1

    clusters = []
    for cluster_id, (label, description) in CLUSTERS.items():
        cluster_nodes: list[dict[str, Any]] = [
            _system_node(node, node_operation_ids.get(node_id, set()), node_relation_counts.get(node_id, 0))
            for node_id, node in nodes.items()
            if _cluster_for_node(node, None) == cluster_id
        ]
        cluster_nodes.sort(key=lambda item: (item["relation_count"], len(item["operation_ids"])), reverse=True)
        clusters.append(
            {
                "id": cluster_id,
                "label": label,
                "description": description,
                "node_count": len(cluster_nodes),
                "evidence_count": sum(1 for item in cluster_nodes if item.get("evidence_id")),
                "operation_count": len({operation_id for item in cluster_nodes for operation_id in item["operation_ids"]}),
                "nodes": cluster_nodes[:16],
            }
        )

    relations: list[dict[str, Any]] = []
    for relation_key, count in relation_counts.items():
        source_cluster, target_cluster, edge_type = relation_key.split(":", 2)
        confidences = relation_confidence[relation_key]
        relations.append(
            {
                "id": relation_key,
                "source_cluster": source_cluster,
                "target_cluster": target_cluster,
                "type": edge_type,
                "label": edge_type.replace("_", " ").title(),
                "count": count,
                "evidence_count": relation_evidence_counts[relation_key],
                "confidence": sum(confidences) / len(confidences) if confidences else 0,
            }
        )
    relations.sort(key=lambda item: item["count"], reverse=True)

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": operation_map.get("run_id"),
        "summary": {
            "cluster_count": len(clusters),
            "relation_count": sum(relation_counts.values()),
            "operation_count": len(operations),
        },
        "clusters": clusters,
        "relations": relations,
        "warnings": operation_map.get("warnings", []),
    }


async def repo_operation_canvas(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    operation_id: str | None,
    depth: int,
) -> dict[str, Any]:
    operation_map = await repo_operation_map(session, store, repo)
    operations = _operations(operation_map)
    operation = _select_operation(operations, operation_id)
    if operation is None:
        return _empty_canvas(repo.repo_id, operation_map, depth)

    include_inferred = depth >= 2
    edges = [
        {**edge, "evidence_preview": _edge_preview(edge)}
        for edge in operation.get("trace_edges", [])
        if isinstance(edge, dict) and (include_inferred or edge.get("display_default", True))
    ]
    incoming, outgoing = _degree_counts(edges)
    nodes = [
        _canvas_node(item, incoming.get(str(item.get("id")), 0), outgoing.get(str(item.get("id")), 0))
        for item in _dedupe_items(_operation_items(operation))
    ]

    node_ids = {node["id"] for node in nodes}
    for edge in edges:
        for endpoint, label_key, type_key in (
            ("source", "source_label", "source_type"),
            ("target", "target_label", "target_type"),
        ):
            endpoint_id = str(edge.get(endpoint) or "")
            if endpoint_id and endpoint_id not in node_ids:
                nodes.append(
                    {
                        "id": endpoint_id,
                        "type": str(edge.get(type_key) or "Unknown"),
                        "label": str(edge.get(label_key) or endpoint_id),
                        "path": edge.get("path"),
                        "line_start": edge.get("line_start"),
                        "line_end": edge.get("line_end"),
                        "evidence_id": edge.get("evidence_id"),
                        "commit_sha": None,
                        "metadata": {},
                        "group": _cluster_for_type(edge.get(type_key)),
                        "description": "",
                        "incoming_count": incoming.get(endpoint_id, 0),
                        "outgoing_count": outgoing.get(endpoint_id, 0),
                        "evidence_count": 1 if edge.get("evidence_id") else 0,
                    }
                )
                node_ids.add(endpoint_id)

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": operation_map.get("run_id"),
        "operation": operation,
        "operations": _operation_refs(operations),
        "depth": depth,
        "nodes": nodes,
        "edges": edges,
        "groups": {key: value[0] for key, value in CLUSTERS.items()},
        "warnings": operation_map.get("warnings", []),
    }


async def repo_evidence_trace(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    operation_id: str | None,
) -> dict[str, Any]:
    operation_map = await repo_operation_map(session, store, repo)
    operations = _operations(operation_map)
    operation = _select_operation(operations, operation_id)
    if operation is None:
        return {
            "schema_version": 1,
            "repo_id": repo.repo_id,
            "run_id": operation_map.get("run_id"),
            "operation": None,
            "operations": _operation_refs(operations),
            "steps": [],
            "evidence_ids": [],
            "warnings": ["No operation was available for evidence trace."],
        }
    steps = []
    evidence_ids = []
    for order, edge in enumerate(operation.get("trace_edges", []), start=1):
        if not isinstance(edge, dict):
            continue
        evidence_id = edge.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id:
            evidence_ids.append(evidence_id)
        steps.append(
            {
                "id": str(edge.get("id") or f"step-{order}"),
                "order": order,
                "source": str(edge.get("source") or ""),
                "target": str(edge.get("target") or ""),
                "source_label": str(edge.get("source_label") or edge.get("source") or ""),
                "target_label": str(edge.get("target_label") or edge.get("target") or ""),
                "source_type": str(edge.get("source_type") or ""),
                "target_type": str(edge.get("target_type") or ""),
                "edge_type": str(edge.get("type") or ""),
                "verb": str(edge.get("verb") or edge.get("label") or ""),
                "detector_id": str(edge.get("detector_id") or ""),
                "confidence": _float(edge.get("confidence")),
                "path": edge.get("path") if isinstance(edge.get("path"), str) else None,
                "line_start": edge.get("line_start") if isinstance(edge.get("line_start"), int) else None,
                "line_end": edge.get("line_end") if isinstance(edge.get("line_end"), int) else None,
                "evidence_id": evidence_id if isinstance(evidence_id, str) else None,
            }
        )

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": operation_map.get("run_id"),
        "operation": operation,
        "operations": _operation_refs(operations),
        "steps": steps,
        "evidence_ids": sorted(set(evidence_ids)),
        "warnings": operation_map.get("warnings", []),
    }


async def repo_evolution_stages(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    themes_response = await repo_evolution_themes(session, store, repo)
    stages_by_id: dict[str, dict[str, Any]] = {
        stage_id: {
            "id": stage_id,
            "label": label,
            "summary": summary,
            "event_count": 0,
            "theme_count": 0,
            "affected_paths": [],
            "representative_events": [],
            "evidence_refs": [],
        }
        for stage_id, (label, summary) in STAGE_LABELS.items()
    }

    for theme in themes_response.get("themes", []):
        if not isinstance(theme, dict):
            continue
        stage = stages_by_id[_stage_for_theme(theme)]
        stage["theme_count"] += 1
        stage["event_count"] += int(theme.get("event_count") or 0)
        stage["affected_paths"].extend(_strings(theme.get("affected_paths"))[:6])
        stage["evidence_refs"].extend(_strings(theme.get("evidence_refs"))[:8])
        events = theme.get("representative_events")
        if isinstance(events, list):
            stage["representative_events"].extend(event for event in events if isinstance(event, dict))

    stages = []
    for stage_id in STAGE_LABELS:
        stage = stages_by_id[stage_id]
        stage["affected_paths"] = sorted(set(stage["affected_paths"]))[:10]
        stage["evidence_refs"] = sorted(set(stage["evidence_refs"]))[:20]
        stage["representative_events"] = stage["representative_events"][:6]
        if stage["event_count"] or stage["theme_count"]:
            stages.append(stage)

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": themes_response.get("run_id"),
        "stages": stages,
        "warnings": themes_response.get("warnings", []),
    }


def _start_entry(operation: dict[str, Any], primary: dict[str, Any] | None) -> dict[str, Any]:
    aliases = [item for item in operation.get("entry_surfaces", []) if isinstance(item, dict)]
    relation_types = sorted({str(edge.get("type")) for edge in operation.get("trace_edges", []) if isinstance(edge, dict)})
    return {
        "id": f"{operation.get('id')}:start",
        "type": str((primary or {}).get("type") or "Operation"),
        "label": str((primary or {}).get("label") or operation.get("label") or "Unknown operation"),
        "operation_id": str(operation.get("id") or ""),
        "operation_label": str(operation.get("label") or ""),
        "summary": str(operation.get("summary") or ""),
        "path": (primary or {}).get("path"),
        "line_start": (primary or {}).get("line_start"),
        "line_end": (primary or {}).get("line_end"),
        "evidence_id": (primary or {}).get("evidence_id"),
        "confidence": _float(operation.get("confidence")),
        "completeness": str(operation.get("completeness") or "unknown"),
        "aliases": [
            {
                "id": str(alias.get("id") or ""),
                "type": str(alias.get("type") or ""),
                "label": str(alias.get("label") or ""),
                "path": alias.get("path"),
                "line_start": alias.get("line_start"),
                "line_end": alias.get("line_end"),
                "evidence_id": alias.get("evidence_id"),
            }
            for alias in aliases
        ],
        "connected_counts": {
            "capabilities": len(operation.get("capabilities", [])),
            "runtime_handlers": len(operation.get("runtime_handlers", [])),
            "agents": len(operation.get("delegated_agents", [])),
            "prompts": len(operation.get("prompt_templates", [])),
            "state_stores": len(operation.get("state_stores", [])),
            "evidence_refs": len(operation.get("evidence_ids", [])),
        },
        "relation_types": relation_types,
    }


def _operation_refs(operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": str(operation.get("id") or ""),
            "label": str(operation.get("label") or ""),
            "summary": str(operation.get("summary") or ""),
            "completeness": str(operation.get("completeness") or "unknown"),
            "confidence": _float(operation.get("confidence")),
        }
        for operation in operations
    ]


def _operations(operation_map: dict[str, Any]) -> list[dict[str, Any]]:
    operations = operation_map.get("operations")
    return [operation for operation in operations if isinstance(operation, dict)] if isinstance(operations, list) else []


def _select_operation(operations: list[dict[str, Any]], operation_id: str | None) -> dict[str, Any] | None:
    if operation_id:
        for operation in operations:
            if operation.get("id") == operation_id:
                return operation
    return operations[0] if operations else None


def _node_lookup(operation_map: dict[str, Any]) -> dict[str, dict[str, Any]]:
    nodes = operation_map.get("nodes")
    if not isinstance(nodes, list):
        return {}
    return {str(node["id"]): node for node in nodes if isinstance(node, dict) and isinstance(node.get("id"), str)}


def _operation_items(operation: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key in (
        "entry_surfaces",
        "capabilities",
        "runtime_handlers",
        "delegated_agents",
        "prompt_templates",
        "state_stores",
        "evidence_nodes",
    ):
        value = operation.get(key)
        if isinstance(value, list):
            items.extend(item for item in value if isinstance(item, dict))
    return items


def _dedupe_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for item in items:
        item_id = str(item.get("id") or "")
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        deduped.append(item)
    return deduped


def _system_node(node: dict[str, Any], operation_ids: set[str], relation_count: int) -> dict[str, Any]:
    return {
        "id": str(node.get("id") or ""),
        "type": str(node.get("type") or ""),
        "label": str(node.get("label") or ""),
        "path": node.get("path"),
        "line_start": node.get("line_start"),
        "line_end": node.get("line_end"),
        "evidence_id": node.get("evidence_id"),
        "operation_ids": sorted(operation_ids),
        "relation_count": relation_count,
    }


def _canvas_node(item: dict[str, Any], incoming: int, outgoing: int) -> dict[str, Any]:
    return {
        **item,
        "group": _cluster_for_type(item.get("type")),
        "description": _description_for_item(item),
        "incoming_count": incoming,
        "outgoing_count": outgoing,
        "evidence_count": 1 if item.get("evidence_id") else 0,
    }


def _degree_counts(edges: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    incoming: dict[str, int] = defaultdict(int)
    outgoing: dict[str, int] = defaultdict(int)
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source:
            outgoing[source] += 1
        if target:
            incoming[target] += 1
    return incoming, outgoing


def _cluster_for_node(node: dict[str, Any] | None, fallback_type: Any) -> str:
    if isinstance(node, dict):
        return _cluster_for_type(node.get("type"))
    return _cluster_for_type(fallback_type)


def _cluster_for_type(value: Any) -> str:
    return TYPE_CLUSTER.get(str(value or ""), "other")


def _edge_preview(edge: dict[str, Any]) -> str | None:
    path = edge.get("path")
    line = edge.get("line_start")
    if not path:
        return None
    if isinstance(line, int):
        return f"{path}:{line}"
    return str(path)


def _description_for_item(item: dict[str, Any]) -> str:
    item_type = str(item.get("type") or "Signal")
    label = str(item.get("label") or "this signal")
    if item_type == "Command":
        return f"Activation surface `{label}` starts or routes harness behavior."
    if item_type == "Skill":
        return f"Capability `{label}` is entered by an operation."
    if item_type == "RuntimeOperation":
        return f"Runtime handler `{label}` coordinates agents, hooks, or state."
    if item_type == "AgentRole":
        return f"Agent role `{label}` participates in execution or delegation."
    if item_type == "StateStore":
        return f"State store `{label}` is read or written by the operation."
    return f"{item_type} signal `{label}` is part of the selected operation."


def _empty_canvas(repo_id: str, operation_map: dict[str, Any], depth: int) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "repo_id": repo_id,
        "run_id": operation_map.get("run_id"),
        "operation": None,
        "operations": [],
        "depth": depth,
        "nodes": [],
        "edges": [],
        "groups": {key: value[0] for key, value in CLUSTERS.items()},
        "warnings": ["No operation map data is available."],
    }


def _stage_for_theme(theme: dict[str, Any]) -> str:
    text = f"{theme.get('label', '')} {theme.get('summary', '')}".lower()
    if any(token in text for token in ("skill", "command")):
        return "skill_expansion"
    if any(token in text for token in ("hook", "runtime")):
        return "runtime_hooks"
    if any(token in text for token in ("workflow", "delegation", "agent", "worker")):
        return "delegation"
    if any(token in text for token in ("state", "config", "persistence")):
        return "state_persistence"
    if any(token in text for token in ("plugin", "instruction", "documentation", "policy", "surface")):
        return "initial_surfaces"
    return "repository"


def _strings(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _float(value: Any) -> float:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int | float):
        return float(value)
    return 0
