from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

OPERATION_PROJECTION_SCHEMA_VERSION = 2
OPERATION_PROJECTION_POLICY_VERSION = "operation-projection.v2"

STAGE_ORDER = ("trigger", "resolver", "capability", "runtime", "delegation", "state")
STAGE_RANK = {stage: index for index, stage in enumerate(STAGE_ORDER)}

STAGE_LABELS = {
    "trigger": "Trigger",
    "resolver": "Resolver",
    "capability": "Capability",
    "runtime": "Runtime",
    "delegation": "Delegation",
    "state": "State",
}

NODE_STAGE = {
    "Command": "trigger",
    "HookEvent": "trigger",
    "PluginSurface": "trigger",
    "HookHandler": "resolver",
    "Skill": "capability",
    "Workflow": "capability",
    "WorkflowStep": "capability",
    "RuntimeOperation": "runtime",
    "AgentRole": "delegation",
    "PromptTemplate": "delegation",
    "StateStore": "state",
    "Evidence": "state",
}

PRIMARY_EDGE_TYPES = {
    "REGISTERS",
    "ROUTES_KEYWORD_TO",
    "ACTIVATES",
    "IMPLEMENTS",
    "LAUNCHES",
    "INJECTS_CONTEXT",
}

GROUP_EDGE_TYPES = {
    "DISPATCHES",
    "SPAWNS",
    "USES_PROMPT_TEMPLATE",
    "READS_STATE",
    "WRITES_STATE",
}

SEMANTIC_EDGE_TYPES = PRIMARY_EDGE_TYPES | GROUP_EDGE_TYPES | {"HANDLES_EVENT"}
RECURSIVE_EDGE_TYPES = {"INVOKES_SKILL", "HANDOFFS_TO_AGENT"}
SEMANTIC_EDGE_TYPES = SEMANTIC_EDGE_TYPES | RECURSIVE_EDGE_TYPES


@dataclass(frozen=True)
class OperationProjectionPolicy:
    policy_version: str = OPERATION_PROJECTION_POLICY_VERSION
    group_min_target_count: dict[str, int] = field(
        default_factory=lambda: {
            "DISPATCHES": 2,
            "SPAWNS": 2,
            "USES_PROMPT_TEMPLATE": 2,
            "STATE_ACCESS": 3,
        }
    )
    hidden_edge_types: frozenset[str] = frozenset({"MENTIONS", "SUPPORTED_BY"})


def build_operation_projection(
    operation_index: dict[str, Any],
    *,
    source: str = "operation_index",
    policy: OperationProjectionPolicy | None = None,
) -> dict[str, Any]:
    """Build an analyst-facing operation projection from the deterministic operation index.

    The projection keeps exact evidence references but changes display semantics: causality stays
    on the primary spine, high-cardinality delegation/state fanout is grouped, and noisy shortcuts
    are carried as supporting relations for the inspector instead of rendered as crossing edges.
    """

    active_policy = policy or OperationProjectionPolicy()
    operations = [
        _project_operation(operation, active_policy)
        for operation in operation_index.get("operations", [])
        if isinstance(operation, dict)
    ]
    operations = [operation for operation in operations if operation["nodes"] or operation["groups"]]
    operations.sort(key=lambda item: (-float(item.get("rank") or 0), item["label"]))
    operations = _enrich_operations(operations)

    group_count = sum(len(operation["groups"]) for operation in operations)
    recursive_group_count = sum(len(operation.get("recursive_groups", [])) for operation in operations)
    visible_edge_count = sum(len(operation["edges"]) for operation in operations)
    supporting_count = sum(len(operation["supporting_relations"]) for operation in operations)
    stage_counts = Counter(
        str(node.get("stage") or "unknown")
        for operation in operations
        for node in operation.get("nodes", [])
        if isinstance(node, dict)
    )
    warnings = [str(item) for item in operation_index.get("warnings", []) if item]
    if any(
        relation.get("type") == "MENTIONS"
        for operation in operations
        for relation in operation.get("supporting_relations", [])
        if isinstance(relation, dict)
    ):
        warnings.append("MENTIONS relations are excluded from the operation projection.")

    return {
        "schema_version": OPERATION_PROJECTION_SCHEMA_VERSION,
        "policy_version": active_policy.policy_version,
        "repo_id": str(operation_index.get("repo_id") or ""),
        "run_id": operation_index.get("run_id") if isinstance(operation_index.get("run_id"), str) else None,
        "commit_sha": operation_index.get("commit_sha") if isinstance(operation_index.get("commit_sha"), str) else None,
        "source": source,
        "summary": {
            "operation_count": len(operations),
            "visible_edge_count": visible_edge_count,
            "group_count": group_count,
            "recursive_group_count": recursive_group_count,
            "supporting_relation_count": supporting_count,
            "stage_counts": dict(sorted(stage_counts.items())),
        },
        "operations": operations,
        "quality": _projection_quality(operation_index, operations, source, active_policy),
        "warnings": _unique(warnings),
    }


def _project_operation(operation: dict[str, Any], policy: OperationProjectionPolicy) -> dict[str, Any]:
    raw_nodes = _operation_nodes(operation)
    node_lookup = {node["id"]: node for node in raw_nodes}
    raw_edges = [
        _edge(edge, node_lookup)
        for edge in operation.get("trace_edges", [])
        if isinstance(edge, dict) and str(edge.get("type") or "") in SEMANTIC_EDGE_TYPES
    ]
    raw_edges = [edge for edge in raw_edges if edge["source"] in node_lookup and edge["target"] in node_lookup]
    recursive_groups = _recursive_groups(raw_edges, node_lookup, operation)
    recursive_group_nodes = {group["id"]: _recursive_group_node(group) for group in recursive_groups}
    lookup_with_groups = {**node_lookup, **recursive_group_nodes}
    recursive_member_to_group = {
        member_id: group
        for group in recursive_groups
        for member_id in group.get("member_ids", [])
        if isinstance(member_id, str)
    }
    recursive_internal_edge_ids = {
        str(edge.get("id") or "")
        for group in recursive_groups
        for edge in group.get("relations", [])
        if isinstance(edge, dict)
    }
    raw_edges = [
        _remap_recursive_edge(edge, recursive_member_to_group, lookup_with_groups)
        for edge in raw_edges
        if edge["id"] not in recursive_internal_edge_ids
    ]
    raw_edges = [edge for edge in raw_edges if edge["source"] in lookup_with_groups and edge["target"] in lookup_with_groups]

    visible_node_ids = set(node_lookup) | set(recursive_group_nodes)
    visible_node_ids.difference_update(recursive_member_to_group)
    primary_edges: list[dict[str, Any]] = []
    supporting_relations: list[dict[str, Any]] = []
    grouped_edge_ids: set[str] = set()
    groups: list[dict[str, Any]] = []
    grouped_target_ids: set[str] = set()
    ungrouped_candidate_ids: set[str] = set()

    runtime_present = any(node["stage"] == "runtime" for node in raw_nodes)
    group_candidates: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for edge in raw_edges:
        source = lookup_with_groups[edge["source"]]
        target = lookup_with_groups[edge["target"]]
        edge_type = str(edge["type"])
        if _should_group_edge(edge_type, source["stage"], target["stage"], runtime_present):
            family = _edge_family(edge_type)
            group_candidates[(edge["source"], family, target["stage"])].append(edge)

    for (source_id, family, target_stage), edges in sorted(group_candidates.items(), key=lambda item: item[0]):
        if not edges:
            continue
        targets = [lookup_with_groups[edge["target"]] for edge in edges if edge["target"] in lookup_with_groups]
        if not targets:
            continue
        target_ids = {target["id"] for target in targets}
        min_count = policy.group_min_target_count.get(family, 2)
        if len(target_ids) < min_count:
            ungrouped_candidate_ids.update(str(edge.get("id") or "") for edge in edges)
            continue
        grouped_target_ids.update(target_ids)
        groups.append(_group(source_id, family, target_stage, edges, targets, operation))

    groups = [group for group in groups if group["source"] not in grouped_target_ids]
    grouped_edge_ids = {
        str(edge.get("id") or "")
        for group in groups
        for edge in group.get("relations", [])
        if isinstance(edge, dict)
    }
    visible_node_ids.difference_update(
        {
            str(edge.get("target") or "")
            for group in groups
            for edge in group.get("relations", [])
            if isinstance(edge, dict)
        }
    )

    for edge in raw_edges:
        if edge["id"] in grouped_edge_ids:
            continue
        if edge["source"] not in visible_node_ids or edge["target"] not in visible_node_ids:
            supporting_relations.append(
                _supporting_relation(edge, "Grouped fanout target hidden from the primary canvas.")
            )
            continue
        source = lookup_with_groups[edge["source"]]
        target = lookup_with_groups[edge["target"]]
        if _is_primary_edge(edge, source, target, runtime_present):
            edge_metadata = dict(edge.get("metadata", {})) if isinstance(edge.get("metadata"), dict) else {}
            if edge_metadata.get("recursive_projection"):
                display_role = "recursive_group"
            elif edge["id"] in ungrouped_candidate_ids:
                display_role = "direct_fanout"
            else:
                display_role = "primary"
            primary_edges.append({**edge, "display_role": display_role})
        else:
            supporting_relations.append(_supporting_relation(edge, _supporting_reason(edge, source, target)))

    connected_visible_node_ids = {
        *[str(edge.get("source") or "") for edge in primary_edges],
        *[str(edge.get("target") or "") for edge in primary_edges],
        *[str(group.get("source") or "") for group in groups],
    }
    if connected_visible_node_ids:
        visible_node_ids.intersection_update(connected_visible_node_ids)

    visible_nodes = [node for node in raw_nodes if node["id"] in visible_node_ids]
    stage_counts = Counter(node["stage"] for node in visible_nodes)
    stage_counts.update(str(group.get("stage") or "unknown") for group in recursive_groups)
    evidence_ids = _unique(
        [
            *[value for value in operation.get("evidence_ids", []) if isinstance(value, str)],
            *[evidence_id for node in visible_nodes for evidence_id in node["evidence_ids"]],
            *[evidence_id for edge in primary_edges for evidence_id in edge["evidence_ids"]],
            *[evidence_id for group in groups for evidence_id in group["evidence_ids"]],
            *[evidence_id for group in recursive_groups for evidence_id in group["evidence_ids"]],
        ]
    )
    warnings = [str(item) for item in operation.get("warnings", []) if item]
    if recursive_groups:
        warnings.append("Recursive call group detected. The canvas shows the dominant path with recursive edges grouped.")

    return {
        "id": str(operation.get("id") or ""),
        "label": str(operation.get("label") or "Operation"),
        "summary": str(operation.get("summary") or ""),
        "completeness": str(operation.get("completeness") or "unknown"),
        "confidence": float(operation.get("confidence") or 0),
        "rank": float(operation.get("rank") or 0),
        "stage_counts": {stage: stage_counts.get(stage, 0) for stage in STAGE_ORDER},
        "nodes": sorted(visible_nodes, key=lambda node: (STAGE_RANK.get(node["stage"], 99), node["label"])),
        "edges": sorted(primary_edges, key=lambda edge: (STAGE_RANK.get(edge["source_stage"], 99), edge["label"], edge["target_label"])),
        "groups": groups,
        "recursive_groups": recursive_groups,
        "supporting_relations": supporting_relations,
        "evidence_ids": evidence_ids,
        "warnings": _unique(warnings),
        "analyst_questions": [str(item) for item in operation.get("analyst_questions", []) if item],
        "projection_quality": _operation_projection_quality(raw_edges, primary_edges, groups, recursive_groups, supporting_relations),
    }


def _enrich_operations(operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add repo-relative interpretation and cross-operation relation metadata."""

    metrics = [_operation_reading_metrics(operation) for operation in operations]
    state_values = [metric["state_signal_count"] for metric in metrics]
    fanout_values = [metric["fanout_target_count"] for metric in metrics]
    evidence_values = [metric["evidence_count"] for metric in metrics]
    related_by_id = _related_operations_by_id(operations)

    enriched: list[dict[str, Any]] = []
    for operation, metric in zip(operations, metrics, strict=True):
        next_operation = dict(operation)
        next_operation["confidence_breakdown"] = _confidence_breakdown(operation, metric)
        next_operation["interpretation"] = _operation_interpretation(
            operation,
            metric,
            operation_count=len(operations),
            state_rank=_rank_desc(metric["state_signal_count"], state_values),
            fanout_rank=_rank_desc(metric["fanout_target_count"], fanout_values),
            evidence_rank=_rank_desc(metric["evidence_count"], evidence_values),
        )
        next_operation["related_operations"] = related_by_id.get(str(operation.get("id") or ""), [])
        enriched.append(next_operation)
    return enriched


def _operation_reading_metrics(operation: dict[str, Any]) -> dict[str, Any]:
    groups = [group for group in operation.get("groups", []) if isinstance(group, dict)]
    recursive_groups = [
        group for group in operation.get("recursive_groups", []) if isinstance(group, dict)
    ]
    stage_counts = dict(operation.get("stage_counts", {})) if isinstance(operation.get("stage_counts"), dict) else {}
    grouped_state_count = sum(
        int(group.get("count") or 0) for group in groups if group.get("target_stage") == "state"
    )
    grouped_agent_count = sum(
        int(group.get("count") or 0) for group in groups if group.get("target_stage") == "delegation"
    )
    fanout_target_count = sum(int(group.get("count") or 0) for group in groups)
    fanout_breakdown = [
        {
            "label": str(group.get("label") or f"{group.get('target_stage') or 'fanout'} x{int(group.get('count') or 0)}"),
            "count": int(group.get("count") or 0),
            "target_stage": str(group.get("target_stage") or ""),
            "type": str(group.get("type") or ""),
        }
        for group in groups
        if int(group.get("count") or 0) > 0
    ]
    return {
        "entry_count": int(stage_counts.get("trigger") or 0) + int(stage_counts.get("resolver") or 0),
        "capability_count": int(stage_counts.get("capability") or 0),
        "runtime_count": int(stage_counts.get("runtime") or 0),
        "agent_count": int(stage_counts.get("delegation") or 0) + grouped_agent_count,
        "state_signal_count": int(stage_counts.get("state") or 0) + grouped_state_count,
        "fanout_group_count": len(groups),
        "fanout_target_count": fanout_target_count,
        "fanout_breakdown": fanout_breakdown,
        "recursive_group_count": len(recursive_groups),
        "visible_edge_count": len(operation.get("edges", [])),
        "evidence_count": len(operation.get("evidence_ids", [])),
        "supporting_relation_count": len(operation.get("supporting_relations", [])),
    }


def _confidence_breakdown(operation: dict[str, Any], metric: dict[str, Any]) -> dict[str, Any]:
    edges = [edge for edge in operation.get("edges", []) if isinstance(edge, dict)]
    edge_confidences = [float(edge.get("confidence") or 0) for edge in edges]
    visible_average = sum(edge_confidences) / len(edge_confidences) if edge_confidences else None
    low_confidence_edges = [
        {
            "id": str(edge.get("id") or ""),
            "label": str(edge.get("label") or edge.get("type") or "relation"),
            "source_label": str(edge.get("source_label") or edge.get("source") or ""),
            "target_label": str(edge.get("target_label") or edge.get("target") or ""),
            "confidence": round(float(edge.get("confidence") or 0), 3),
        }
        for edge in sorted(edges, key=lambda item: float(item.get("confidence") or 0))[:3]
        if float(edge.get("confidence") or 0) < 0.85
    ]
    lane_items = [
        _confidence_lane("entry", "Entry surface", metric["entry_count"], "command, hook, or plugin surface"),
        _confidence_lane("capability", "Capability", metric["capability_count"], "skill, workflow, or workflow step"),
        _confidence_lane("runtime", "Runtime handler", metric["runtime_count"], "runtime operation or hook handler"),
        _confidence_lane("agent", "Agent handoff", metric["agent_count"], "delegated role, prompt, or agent bundle"),
        _confidence_lane("state", "State access", metric["state_signal_count"], "state, artifact, or evidence access"),
    ]
    notes = [
        "Confidence is inherited from the operation index and reflects extracted trace relation confidence.",
        "Completeness means the required execution lanes were detected; it is not a claim that the harness is fully understood.",
    ]
    if low_confidence_edges:
        notes.append("Lower-confidence visible relations are listed so the uncertain part is inspectable.")
    return {
        "score": round(float(operation.get("confidence") or 0), 3),
        "method": "operation_index_trace_relation_confidence",
        "visible_edge_count": len(edges),
        "visible_edge_average": round(visible_average, 3) if visible_average is not None else None,
        "completeness": str(operation.get("completeness") or "unknown"),
        "complete_when": "entry, capability, runtime, and at least one downstream agent/state/evidence lane are present",
        "lanes": lane_items,
        "low_confidence_edges": low_confidence_edges,
        "notes": notes,
    }


def _confidence_lane(lane_id: str, label: str, count: int, detail: str) -> dict[str, Any]:
    return {
        "id": lane_id,
        "label": label,
        "status": "detected" if count > 0 else "missing",
        "count": count,
        "detail": detail,
    }


def _operation_interpretation(
    operation: dict[str, Any],
    metric: dict[str, Any],
    *,
    operation_count: int,
    state_rank: int,
    fanout_rank: int,
    evidence_rank: int,
) -> dict[str, Any]:
    shape = _operation_shape(metric)
    label = str(operation.get("label") or "This operation")
    summary = _operation_interpretation_summary(label, shape, metric, operation_count, state_rank, fanout_rank)
    signals = [
        {
            "id": "state_rank",
            "label": "state access rank",
            "value": f"#{state_rank} of {operation_count}" if operation_count else "n/a",
            "detail": f"{metric['state_signal_count']} state signal(s)",
        },
        {
            "id": "fanout_rank",
            "label": "fanout rank",
            "value": f"#{fanout_rank} of {operation_count}" if operation_count else "n/a",
            "detail": _fanout_breakdown_text(metric) or f"{metric['fanout_target_count']} grouped target(s)",
        },
        {
            "id": "evidence_rank",
            "label": "evidence rank",
            "value": f"#{evidence_rank} of {operation_count}" if operation_count else "n/a",
            "detail": f"{metric['evidence_count']} evidence ref(s)",
        },
    ]
    return {
        "shape": shape,
        "summary": summary,
        "method": "deterministic_stage_relation_counts",
        "signals": signals,
        "metrics": metric,
    }


def _operation_shape(metric: dict[str, Any]) -> str:
    if metric["recursive_group_count"] > 0:
        return "recursive"
    if metric["state_signal_count"] >= 4 and metric["state_signal_count"] >= metric["fanout_target_count"]:
        return "state-heavy"
    if metric["fanout_group_count"] > 0 or metric["fanout_target_count"] >= 3:
        return "fanout"
    if metric["visible_edge_count"] <= 3 and metric["fanout_group_count"] == 0:
        return "linear"
    return "mixed"


def _operation_interpretation_summary(
    label: str,
    shape: str,
    metric: dict[str, Any],
    operation_count: int,
    state_rank: int,
    fanout_rank: int,
) -> str:
    if shape == "recursive":
        return (
            f"{label} contains a recursive call group. Read the lane flow as the dominant path, "
            "with cyclic skill/agent behavior grouped for inspection."
        )
    if shape == "state-heavy":
        return (
            f"{label} is state-heavy for this repo: it ranks #{state_rank} of {operation_count} "
            f"for state/evidence access with {metric['state_signal_count']} state signal(s)."
        )
    if shape == "fanout":
        fanout_text = _fanout_breakdown_text(metric) or f"{metric['fanout_target_count']} grouped target(s)"
        return (
            f"{label} is a fanout flow: one path branches into {fanout_text}, "
            f"ranking #{fanout_rank} of {operation_count} for fanout."
        )
    if shape == "linear":
        return (
            f"{label} is a mostly linear flow: entry surfaces converge through capability and "
            "runtime lanes without large delegation or state fanout."
        )
    fanout_text = _fanout_breakdown_text(metric) or f"{metric['fanout_target_count']} grouped target(s)"
    return (
        f"{label} is a mixed operation flow with {metric['visible_edge_count']} visible edge(s), "
        f"{fanout_text}, and {metric['state_signal_count']} state signal(s)."
    )


def _rank_desc(value: int, values: list[int]) -> int:
    return 1 + sum(1 for other in values if other > value)


def _fanout_breakdown_text(metric: dict[str, Any]) -> str:
    breakdown = metric.get("fanout_breakdown")
    if not isinstance(breakdown, list):
        return ""
    labels = [
        str(item.get("label") or "")
        for item in breakdown
        if isinstance(item, dict) and str(item.get("label") or "")
    ]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f", and {labels[-1]}" if len(labels) > 2 else " and ".join(labels)


def _related_operations_by_id(operations: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    shareable_by_operation = {
        str(operation.get("id") or ""): _shareable_operation_nodes(operation)
        for operation in operations
    }
    labels_by_operation = {str(operation.get("id") or ""): str(operation.get("label") or "") for operation in operations}
    related: dict[str, list[dict[str, Any]]] = {operation_id: [] for operation_id in shareable_by_operation}
    operation_ids = list(shareable_by_operation)
    for index, left_id in enumerate(operation_ids):
        for right_id in operation_ids[index + 1 :]:
            shared_ids = set(shareable_by_operation[left_id]) & set(shareable_by_operation[right_id])
            if not shared_ids:
                continue
            left_items = [shareable_by_operation[left_id][node_id] for node_id in sorted(shared_ids)]
            right_items = [shareable_by_operation[right_id][node_id] for node_id in sorted(shared_ids)]
            related[left_id].append(
                _related_operation_entry(right_id, labels_by_operation[right_id], left_items)
            )
            related[right_id].append(
                _related_operation_entry(left_id, labels_by_operation[left_id], right_items)
            )
    for operation_id, entries in related.items():
        related[operation_id] = sorted(
            entries,
            key=lambda entry: (-int(entry.get("shared_count") or 0), str(entry.get("label") or "")),
        )[:5]
    return related


def _shareable_operation_nodes(operation: dict[str, Any]) -> dict[str, dict[str, Any]]:
    values: dict[str, dict[str, Any]] = {}
    for node in operation.get("nodes", []):
        if not isinstance(node, dict):
            continue
        stage = str(node.get("stage") or "")
        relation_type = _related_relation_type(stage)
        if not relation_type:
            continue
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        values[node_id] = {
            "id": node_id,
            "label": str(node.get("label") or node_id),
            "stage": stage,
            "relation_type": relation_type,
        }
    for group in operation.get("groups", []):
        if not isinstance(group, dict):
            continue
        stage = str(group.get("target_stage") or "")
        relation_type = _related_relation_type(stage)
        if not relation_type:
            continue
        for target in group.get("target_summaries", []):
            if not isinstance(target, dict):
                continue
            node_id = str(target.get("id") or "")
            if not node_id:
                continue
            values[node_id] = {
                "id": node_id,
                "label": str(target.get("label") or node_id),
                "stage": stage,
                "relation_type": relation_type,
            }
    return values


def _related_relation_type(stage: str) -> str | None:
    return {
        "capability": "shared_capability",
        "runtime": "shared_runtime",
        "delegation": "shared_agent",
        "state": "shared_state",
    }.get(stage)


def _related_operation_entry(
    operation_id: str,
    label: str,
    shared_items: list[dict[str, Any]],
) -> dict[str, Any]:
    relation_types = _unique([str(item.get("relation_type") or "") for item in shared_items])
    readable_types = ", ".join(relation_type.replace("shared_", "") for relation_type in relation_types[:3])
    return {
        "operation_id": operation_id,
        "label": label,
        "shared_count": len(shared_items),
        "relation_types": relation_types,
        "shared_items": shared_items[:8],
        "summary": f"Shares {readable_types or 'operation'} node(s) with {label}.",
    }


def _operation_nodes(operation: dict[str, Any]) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for collection_name in (
        "entry_surfaces",
        "capabilities",
        "runtime_handlers",
        "delegated_agents",
        "prompt_templates",
        "state_stores",
        "evidence_nodes",
    ):
        collection = operation.get(collection_name)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict):
                continue
            node = _node(item)
            if node:
                values.append(node)
    return _dedupe_nodes(values)


def _node(item: dict[str, Any]) -> dict[str, Any] | None:
    node_type = str(item.get("type") or "")
    stage = NODE_STAGE.get(node_type)
    if not stage:
        return None
    evidence_id = item.get("evidence_id") if isinstance(item.get("evidence_id"), str) else None
    evidence_ids = [evidence_id] if evidence_id else []
    return {
        "id": str(item.get("id") or ""),
        "type": node_type,
        "label": str(item.get("label") or ""),
        "stage": stage,
        "stage_label": STAGE_LABELS[stage],
        "path": item.get("path") if isinstance(item.get("path"), str) else None,
        "line_start": item.get("line_start") if isinstance(item.get("line_start"), int) else None,
        "line_end": item.get("line_end") if isinstance(item.get("line_end"), int) else None,
        "evidence_ids": evidence_ids,
        "confidence": None,
        "commit_sha": item.get("commit_sha") if isinstance(item.get("commit_sha"), str) else None,
        "metadata": dict(item.get("metadata", {})) if isinstance(item.get("metadata"), dict) else {},
    }


def _edge(edge: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    source = nodes.get(str(edge.get("source") or ""))
    target = nodes.get(str(edge.get("target") or ""))
    evidence_id = edge.get("evidence_id") if isinstance(edge.get("evidence_id"), str) else None
    evidence_ids = [evidence_id] if evidence_id else []
    return {
        "id": str(edge.get("id") or ""),
        "source": str(edge.get("source") or ""),
        "target": str(edge.get("target") or ""),
        "type": str(edge.get("type") or ""),
        "label": str(edge.get("verb") or edge.get("label") or edge.get("type") or "").lower(),
        "source_label": source["label"] if source else str(edge.get("source_label") or ""),
        "target_label": target["label"] if target else str(edge.get("target_label") or ""),
        "source_stage": source["stage"] if source else "",
        "target_stage": target["stage"] if target else "",
        "path": edge.get("path") if isinstance(edge.get("path"), str) else None,
        "line_start": edge.get("line_start") if isinstance(edge.get("line_start"), int) else None,
        "line_end": edge.get("line_end") if isinstance(edge.get("line_end"), int) else None,
        "evidence_ids": evidence_ids,
        "confidence": float(edge.get("confidence") or 0),
        "detector_id": str(edge.get("detector_id") or ""),
        "metadata": dict(edge.get("metadata", {})) if isinstance(edge.get("metadata"), dict) else {},
    }


def _should_group_edge(edge_type: str, source_stage: str, target_stage: str, runtime_present: bool) -> bool:
    if edge_type not in GROUP_EDGE_TYPES:
        return False
    if edge_type == "DISPATCHES" and runtime_present:
        return True
    return target_stage in {"delegation", "state"}


def _is_primary_edge(edge: dict[str, Any], source: dict[str, Any], target: dict[str, Any], runtime_present: bool) -> bool:
    edge_type = str(edge["type"])
    if edge_type not in PRIMARY_EDGE_TYPES and edge_type not in GROUP_EDGE_TYPES:
        return False
    if STAGE_RANK.get(source["stage"], 99) > STAGE_RANK.get(target["stage"], 99):
        return False
    if runtime_present and source["stage"] == "trigger" and target["stage"] == "runtime":
        return False
    return True


def _supporting_reason(edge: dict[str, Any], source: dict[str, Any], target: dict[str, Any]) -> str:
    if STAGE_RANK.get(source["stage"], 99) > STAGE_RANK.get(target["stage"], 99):
        return "Back-reference hidden to preserve left-to-right execution causality."
    if edge["type"] == "HANDLES_EVENT":
        return "Hook handler detail retained as supporting evidence."
    return "Shortcut or fanout relation hidden from the primary canvas."


def _group(
    source_id: str,
    family: str,
    target_stage: str,
    edges: list[dict[str, Any]],
    targets: list[dict[str, Any]],
    operation: dict[str, Any],
) -> dict[str, Any]:
    labels = _unique([target["label"] for target in targets])
    evidence_ids = _unique([evidence_id for edge in edges for evidence_id in edge["evidence_ids"]])
    source_label = str(edges[0].get("source_label") or source_id)
    target_stage_label = STAGE_LABELS.get(target_stage, target_stage.title())
    label = _group_label(family, target_stage, len(labels))
    return {
        "id": f"{operation.get('id')}:group:{source_id}:{family}:{target_stage}",
        "source": source_id,
        "target_stage": target_stage,
        "type": family,
        "label": label,
        "source_label": source_label,
        "target_stage_label": target_stage_label,
        "count": len(labels),
        "target_labels": labels,
        "target_summaries": [_target_summary(target) for target in targets],
        "evidence_ids": evidence_ids,
        "confidence": max((float(edge.get("confidence") or 0) for edge in edges), default=0),
        "relations": edges,
        "display_role": "fanout",
    }


def _group_label(family: str, target_stage: str, count: int) -> str:
    if family == "STATE_ACCESS":
        return f"state access x{count}"
    if family == "USES_PROMPT_TEMPLATE":
        return f"prompt templates x{count}"
    if family == "DISPATCHES":
        return f"delegation bundle x{count}"
    if family == "SPAWNS":
        return f"spawns x{count}"
    return f"{target_stage} x{count}"


def _recursive_groups(edges: list[dict[str, Any]], nodes: dict[str, dict[str, Any]], operation: dict[str, Any]) -> list[dict[str, Any]]:
    components = _strongly_connected_components(set(nodes), edges)
    groups: list[dict[str, Any]] = []
    for component in components:
        component_ids = set(component)
        internal_edges = [
            edge
            for edge in edges
            if edge["source"] in component_ids and edge["target"] in component_ids
        ]
        if not internal_edges or not any(str(edge.get("type") or "") in RECURSIVE_EDGE_TYPES for edge in internal_edges):
            continue
        member_nodes = [nodes[node_id] for node_id in component if node_id in nodes]
        if not member_nodes:
            continue
        stage = max((str(node.get("stage") or "") for node in member_nodes), key=lambda value: STAGE_RANK.get(value, -1))
        labels = _unique([str(node.get("label") or node.get("id") or "") for node in member_nodes])
        group_id = f"{operation.get('id')}:recursive:{_stable_group_key(component)}"
        relations = sorted(internal_edges, key=lambda edge: (edge["source_label"], edge["type"], edge["target_label"]))
        evidence_ids = _unique(
            [
                *[evidence_id for node in member_nodes for evidence_id in node.get("evidence_ids", [])],
                *[evidence_id for edge in relations for evidence_id in edge.get("evidence_ids", [])],
            ]
        )
        groups.append(
            {
                "id": group_id,
                "label": f"recursive group x{len(labels)}",
                "stage": stage,
                "stage_label": STAGE_LABELS.get(stage, stage.title()),
                "count": len(labels),
                "member_ids": sorted(component),
                "member_labels": labels,
                "member_summaries": [_target_summary(node) for node in member_nodes],
                "relations": relations,
                "evidence_ids": evidence_ids,
                "confidence": max((float(edge.get("confidence") or 0) for edge in relations), default=0),
                "display_role": "recursive_group",
            }
        )
    return sorted(groups, key=lambda group: (STAGE_RANK.get(str(group.get("stage") or ""), 99), group["label"]))


def _strongly_connected_components(node_ids: set[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    graph: dict[str, list[str]] = defaultdict(list)
    self_loop_nodes: set[str] = set()
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if not source or not target:
            continue
        graph[source].append(target)
        if source == target:
            self_loop_nodes.add(source)

    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indexes: dict[str, int] = {}
    lows: dict[str, int] = {}
    components: list[list[str]] = []

    def visit(node_id: str) -> None:
        nonlocal index
        indexes[node_id] = index
        lows[node_id] = index
        index += 1
        stack.append(node_id)
        on_stack.add(node_id)
        for target_id in graph.get(node_id, []):
            if target_id not in indexes:
                visit(target_id)
                lows[node_id] = min(lows[node_id], lows[target_id])
            elif target_id in on_stack:
                lows[node_id] = min(lows[node_id], indexes[target_id])
        if lows[node_id] != indexes[node_id]:
            return
        component: list[str] = []
        while stack:
            value = stack.pop()
            on_stack.remove(value)
            component.append(value)
            if value == node_id:
                break
        if len(component) > 1 or any(value in self_loop_nodes for value in component):
            components.append(sorted(component))

    for node_id in sorted(node_ids):
        if node_id not in indexes:
            visit(node_id)
    return components


def _recursive_group_node(group: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(group.get("id") or ""),
        "type": "RecursiveGroup",
        "label": str(group.get("label") or "recursive group"),
        "stage": str(group.get("stage") or "delegation"),
        "stage_label": str(group.get("stage_label") or "Delegation"),
        "path": None,
        "line_start": None,
        "line_end": None,
        "evidence_ids": [str(value) for value in group.get("evidence_ids", []) if value],
        "confidence": float(group.get("confidence") or 0),
        "commit_sha": None,
        "metadata": {"display_role": "recursive_group"},
    }


def _remap_recursive_edge(
    edge: dict[str, Any],
    member_to_group: dict[str, dict[str, Any]],
    lookup: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    source_group = member_to_group.get(edge["source"])
    target_group = member_to_group.get(edge["target"])
    source_id = str(source_group["id"]) if source_group else edge["source"]
    target_id = str(target_group["id"]) if target_group else edge["target"]
    source = lookup.get(source_id)
    target = lookup.get(target_id)
    return {
        **edge,
        "id": _stable_group_key([edge["id"], source_id, target_id]),
        "source": source_id,
        "target": target_id,
        "source_label": str(source.get("label") or source_id) if source else edge["source_label"],
        "target_label": str(target.get("label") or target_id) if target else edge["target_label"],
        "source_stage": str(source.get("stage") or "") if source else edge["source_stage"],
        "target_stage": str(target.get("stage") or "") if target else edge["target_stage"],
        "metadata": {**edge.get("metadata", {}), "recursive_projection": bool(source_group or target_group)},
    }


def _stable_group_key(values: list[str]) -> str:
    material = "\0".join(sorted(str(value) for value in values))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _target_summary(target: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": target["id"],
        "type": target["type"],
        "label": target["label"],
        "path": target.get("path"),
        "line_start": target.get("line_start"),
        "line_end": target.get("line_end"),
        "evidence_ids": target.get("evidence_ids", []),
    }


def _supporting_relation(edge: dict[str, Any], reason: str) -> dict[str, Any]:
    metadata = dict(edge.get("metadata", {})) if isinstance(edge.get("metadata"), dict) else {}
    metadata["reason"] = reason
    return {**edge, "display_role": "supporting", "metadata": metadata}


def _edge_family(edge_type: str) -> str:
    if edge_type in {"READS_STATE", "WRITES_STATE"}:
        return "STATE_ACCESS"
    return edge_type


def _dedupe_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for node in nodes:
        node_id = node["id"]
        existing = merged.get(node_id)
        if existing is None:
            merged[node_id] = node
            continue
        existing["evidence_ids"] = _unique([*existing["evidence_ids"], *node["evidence_ids"]])
        existing["path"] = existing["path"] or node["path"]
        existing["line_start"] = existing["line_start"] or node["line_start"]
        existing["line_end"] = existing["line_end"] or node["line_end"]
    return list(merged.values())


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys([value for value in values if value]))


def _projection_quality(
    operation_index: dict[str, Any],
    operations: list[dict[str, Any]],
    source: str,
    policy: OperationProjectionPolicy,
) -> dict[str, Any]:
    quality = dict(operation_index.get("quality", {})) if isinstance(operation_index.get("quality"), dict) else {}
    quality.update(
        {
            "projection_policy_version": policy.policy_version,
            "projection_source": source,
            "operation_projection_count": len(operations),
            "operation_projection_group_count": sum(len(operation["groups"]) for operation in operations),
            "operation_projection_direct_fanout_count": sum(
                1
                for operation in operations
                for edge in operation.get("edges", [])
                if isinstance(edge, dict) and edge.get("display_role") == "direct_fanout"
            ),
            "operation_projection_supporting_relation_count": sum(
                len(operation["supporting_relations"]) for operation in operations
            ),
        }
    )
    return quality


def _operation_projection_quality(
    raw_edges: list[dict[str, Any]],
    primary_edges: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    recursive_groups: list[dict[str, Any]],
    supporting_relations: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "raw_semantic_edge_count": len(raw_edges),
        "visible_edge_count": len(primary_edges),
        "group_count": len(groups),
        "recursive_group_count": len(recursive_groups),
        "recursive_relation_count": sum(len(group.get("relations", [])) for group in recursive_groups),
        "supporting_relation_count": len(supporting_relations),
        "direct_fanout_edge_count": sum(1 for edge in primary_edges if edge.get("display_role") == "direct_fanout"),
    }
