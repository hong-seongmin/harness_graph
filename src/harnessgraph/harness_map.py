from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from typing import Any

from harnessgraph.analysis_policy import policy_dict, policy_int, policy_list, policy_str_set, policy_version

MAX_ITEMS_PER_LANE = policy_int("display_limits.harness_items_per_lane", 80)
MAX_FLOWS = policy_int("display_limits.harness_flows", 260)
SNIPPET_LINE_LIMIT = policy_int("display_limits.snippet_lines", 8)
LANE_DEFINITIONS = [lane for lane in policy_list("lanes") if isinstance(lane, dict)]
ENTITY_TYPE_TO_LANE = policy_dict("entity_type_to_lane")
ENTITY_PRIORITY = policy_dict("entity_priority")
HARNESS_SIGNAL_TERMS = policy_str_set("terms.harness_signal")
WEAK_RELATION_POLICY = policy_dict("relations.weak")
DIRECT_RELATION_POLICY = policy_dict("relations.direct")


def build_harness_map(
    repo_id: str,
    *,
    entity_index: dict[str, Any] | None = None,
    evolution_index: dict[str, Any] | None = None,
    repo_path: Path | None = None,
    run_id: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Project deterministic extraction artifacts into an analyst-oriented harness map."""

    source_warnings = list(warnings or [])
    entities = _entity_records(entity_index)
    entity_items = _dedupe_items_for_map([_entity_item(entity, repo_path) for entity in entities if _include_entity(entity)])
    lane_totals = Counter(item["lane_id"] for item in entity_items)

    selected_entity_items: list[dict[str, Any]] = []
    for lane_id in [lane["id"] for lane in LANE_DEFINITIONS if lane["id"] != "evolution_signals"]:
        selected_entity_items.extend(_top_lane_items([item for item in entity_items if item["lane_id"] == lane_id]))

    evolution_items = _evolution_items(repo_id, evolution_index, repo_path)
    lane_totals["evolution_signals"] = len(evolution_items)
    selected_evolution_items = evolution_items[:MAX_ITEMS_PER_LANE]
    all_items = selected_entity_items + selected_evolution_items
    item_ids = {item["id"] for item in all_items}

    flows = _entity_flows(selected_entity_items, item_ids)
    if selected_evolution_items:
        flows.extend(_evolution_flows(selected_evolution_items, selected_entity_items))
    flows = flows[:MAX_FLOWS]

    supported_entities = [item for item in selected_entity_items if item.get("evidence_id")]
    supportable_count = len(selected_entity_items)
    evidence_ratio = len(supported_entities) / supportable_count if supportable_count else 1.0
    if supportable_count and evidence_ratio < 1.0:
        source_warnings.append("Some harness entities do not have an evidence id in the selected map.")
    if evolution_index and evolution_index.get("warnings"):
        source_warnings.extend(str(warning) for warning in evolution_index.get("warnings", []))

    return {
        "schema_version": 1,
        "policy_version": policy_version(),
        "repo_id": repo_id,
        "run_id": run_id,
        "summary_cards": _summary_cards(entities, evolution_index, evidence_ratio),
        "lanes": _lanes(all_items, lane_totals),
        "flows": flows,
        "evidence_coverage": {
            "supportable_items": supportable_count,
            "supported_items": len(supported_entities),
            "ratio": evidence_ratio,
            "policy_version": policy_version(),
        },
        "warnings": sorted(set(source_warnings)),
    }


def _entity_records(entity_index: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not entity_index:
        return []
    entities = entity_index.get("entities", [])
    return [entity for entity in entities if isinstance(entity, dict)]


def _include_entity(entity: dict[str, Any]) -> bool:
    entity_type = str(entity.get("entity_type") or "")
    if entity_type not in ENTITY_TYPE_TO_LANE:
        return False
    if entity_type != "concept":
        return True
    metadata = _dict_value(entity.get("metadata"))
    text = " ".join(
        [
            str(entity.get("name") or ""),
            str(entity.get("path") or ""),
            str(entity.get("category") or ""),
            " ".join(str(item) for item in metadata.get("heading_path", []) if item),
        ]
    ).lower()
    return any(term in text for term in HARNESS_SIGNAL_TERMS)


def _entity_item(entity: dict[str, Any], repo_path: Path | None) -> dict[str, Any]:
    entity_type = str(entity.get("entity_type") or "concept")
    metadata = _dict_value(entity.get("metadata"))
    evidence = _dict_value(entity.get("evidence"))
    path = str(entity.get("path") or "")
    line_start = _int_value(entity.get("line_start") or entity.get("start_line"))
    line_end = _int_value(entity.get("line_end") or entity.get("end_line"))
    return {
        "id": str(entity.get("entity_id") or f"{entity_type}:{path}:{line_start or 0}"),
        "lane_id": ENTITY_TYPE_TO_LANE[entity_type],
        "type": entity_type,
        "label": _clean_label(str(entity.get("name") or path or entity_type)),
        "description": _entity_description(entity, metadata),
        "path": path,
        "line_start": line_start,
        "line_end": line_end,
        "evidence_id": str(entity.get("evidence_ref") or evidence.get("evidence_id") or "") or None,
        "commit_sha": _string_or_none(entity.get("commit_sha") or evidence.get("commit_sha")),
        "snippet": _source_snippet(repo_path, path, line_start, line_end),
        "metadata": {
            "category": entity.get("category"),
            "heading_path": metadata.get("heading_path", []),
            "parent_entity_id": entity.get("parent_entity_id"),
            "workflow_entity_id": entity.get("workflow_entity_id"),
            "surface": metadata.get("surface"),
            "detector_id": metadata.get("detector_id"),
            "detector_reason": metadata.get("detector_reason"),
            "detector_confidence": metadata.get("detector_confidence"),
            "policy_version": metadata.get("policy_version"),
        },
        "rank": _entity_rank(entity, metadata),
    }


def _entity_description(entity: dict[str, Any], metadata: dict[str, Any]) -> str:
    heading_path = metadata.get("heading_path")
    if isinstance(heading_path, list) and heading_path:
        return " / ".join(str(item) for item in heading_path if item)
    category = str(entity.get("category") or "")
    path = str(entity.get("path") or "")
    return f"{category} · {path}" if category else path


def _entity_rank(entity: dict[str, Any], metadata: dict[str, Any]) -> tuple[int, int, str, int]:
    entity_type = str(entity.get("entity_type") or "concept")
    category = str(entity.get("category") or "")
    path = str(entity.get("path") or "")
    line_start = _int_value(entity.get("line_start") or entity.get("start_line")) or 0
    category_bonus = _category_rank_bonus(entity_type, category, path)
    heading_bonus = -4 if metadata.get("heading_path") else 0
    if entity_type in {"skill", "agent_role", "plugin_surface"} and line_start == 1:
        heading_bonus -= 8
    if str(entity.get("name") or "").strip().lower() in {"workflow", "workflow position", "format", "rules", "setup"}:
        heading_bonus += 18
    path_depth = path.count("/")
    priority = ENTITY_PRIORITY.get(entity_type, 99)
    priority_value = int(priority) if isinstance(priority, int | float) and not isinstance(priority, bool) else 99
    return (priority_value + category_bonus + heading_bonus, path_depth, path, line_start)


def _category_rank_bonus(entity_type: str, category: str, path: str) -> int:
    if entity_type == "workflow":
        if category == "skills" or "/skills/" in path:
            return 0
        if category in {"agents", "readme"}:
            return 6
        if category == "docs":
            return 10
        if category == "commands" or path.startswith("prompts/"):
            return 24
        return 16
    if entity_type == "skill":
        return 0 if category == "skills" or "/skills/" in path else 18
    if entity_type == "agent_role":
        return 0 if category == "agents" or path.lower().endswith(("agents.md", "claude.md", "gemini.md")) else 10
    if entity_type in {"plugin_surface", "hook", "command"}:
        return 0 if category in {"plugin_metadata", "hooks", "commands", "agents"} else 12
    return 8 if category in {"skills", "agents", "commands", "hooks", "plugin_metadata"} else 18


def _dedupe_items_for_map(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in sorted(items, key=lambda candidate: candidate["rank"]):
        key = _dedupe_key(item)
        deduped.setdefault(key, item)
    return list(deduped.values())


def _dedupe_key(item: dict[str, Any]) -> tuple[str, str, str]:
    item_type = str(item.get("type") or "")
    path = str(item.get("path") or "")
    label = str(item.get("label") or "").strip().lower()
    if item_type in {"skill", "agent_role", "plugin_surface", "hook"}:
        return (str(item.get("lane_id")), item_type, path)
    if item_type == "workflow":
        return (str(item.get("lane_id")), item_type, label)
    return (str(item.get("lane_id")), item_type, f"{path}:{label}:{item.get('line_start')}")


def _top_lane_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda item: item["rank"])[:MAX_ITEMS_PER_LANE]


def _evolution_items(repo_id: str, evolution_index: dict[str, Any] | None, repo_path: Path | None) -> list[dict[str, Any]]:
    if not evolution_index:
        return []
    items: list[dict[str, Any]] = []
    for event in evolution_index.get("events", []):
        if not isinstance(event, dict):
            continue
        commit_sha = _string_or_none(event.get("commit"))
        subject = str(event.get("subject") or "")
        date = _string_or_none(event.get("date"))
        for index, change in enumerate(event.get("changes", [])):
            if not isinstance(change, dict):
                continue
            path = str(change.get("path") or "")
            event_type = str(change.get("event_type") or "change")
            item_id = f"evolution:{repo_id}:{commit_sha or 'unknown'}:{index}:{path}"
            items.append(
                {
                    "id": item_id,
                    "lane_id": "evolution_signals",
                    "type": event_type,
                    "label": _humanize_event(event_type),
                    "description": subject,
                    "path": path,
                    "line_start": None,
                    "line_end": None,
                    "evidence_id": None,
                    "commit_sha": commit_sha,
                    "snippet": _source_snippet(repo_path, path, 1, 4),
                    "metadata": {
                        "date": date,
                        "status": change.get("status"),
                        "category": change.get("category"),
                    },
                    "rank": (0, 0, path, index),
                }
            )
    return items


def _entity_flows(items: list[dict[str, Any]], item_ids: set[str]) -> list[dict[str, Any]]:
    flows: list[dict[str, Any]] = []
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        by_path[str(item.get("path") or "")].append(item)
        parent_id = _metadata_str(item, "parent_entity_id") or _metadata_str(item, "workflow_entity_id")
        if parent_id and parent_id in item_ids:
            policy = _direct_relation_policy("HAS_STEP")
            flows.append(_flow(parent_id, item["id"], "HAS_STEP", "contains", item.get("evidence_id"), **policy))

    for path_items in by_path.values():
        surfaces = [item for item in path_items if item["type"] == "plugin_surface"]
        roles = [item for item in path_items if item["type"] == "agent_role"]
        workflows = [item for item in path_items if item["type"] == "workflow"]
        steps = [item for item in path_items if item["type"] == "workflow_step"]
        skills = [item for item in path_items if item["type"] == "skill"]
        commands = [item for item in path_items if item["type"] == "command"]
        hooks = [item for item in path_items if item["type"] == "hook"]
        concepts = [item for item in path_items if item["type"] == "concept"]

        implements_policy = _direct_relation_policy("IMPLEMENTS")
        for skill in skills[:6]:
            if _is_skill_file(str(skill.get("path") or "")):
                flows.extend(_pairwise([skill], workflows[:8], "IMPLEMENTS", "implements", implements_policy))
        exposes_policy = _direct_relation_policy("EXPOSES")
        for surface in surfaces[:4]:
            flows.extend(_pairwise([surface], [role for role in roles[:4] if _same_file_surface(surface, role)], "EXPOSES", "exposes", exposes_policy))

        weak_policy = _weak_relation_policy()
        flows.extend(_pairwise(surfaces, roles + workflows + skills + hooks, "EXPOSES", "co-mentioned", weak_policy))
        flows.extend(_pairwise(roles, workflows + skills + commands, "ENFORCES", "co-mentioned", weak_policy))
        flows.extend(_pairwise(skills, commands, "DEFINES_COMMAND", "co-mentioned", weak_policy))
        flows.extend(_pairwise(workflows, commands, "MENTIONS", "co-mentioned", weak_policy))
        flows.extend(_pairwise(workflows, steps, "HAS_STEP", "co-mentioned", weak_policy))
        flows.extend(_pairwise(hooks, workflows + skills, "IMPLEMENTS", "co-mentioned", weak_policy))
        flows.extend(_pairwise(concepts[:8], workflows + skills + commands, "MENTIONS", "co-mentioned", weak_policy))
    return _dedupe_flows(flows)


def _evolution_flows(evolution_items: list[dict[str, Any]], entity_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    flows: list[dict[str, Any]] = []
    path_to_entity: dict[str, str] = {}
    for item in entity_items:
        path = str(item.get("path") or "")
        if path:
            path_to_entity.setdefault(path, str(item["id"]))
    for item in evolution_items:
        target = path_to_entity.get(str(item.get("path") or ""))
        if target:
            flows.append(_flow(item["id"], target, "AFFECTED", "affected", None, **_direct_relation_policy("AFFECTED")))
    return flows


def _pairwise(
    left_items: list[dict[str, Any]],
    right_items: list[dict[str, Any]],
    flow_type: str,
    label: str,
    relation_policy: dict[str, Any],
) -> list[dict[str, Any]]:
    flows: list[dict[str, Any]] = []
    for left in left_items[:12]:
        for right in right_items[:18]:
            if left["id"] == right["id"]:
                continue
            flows.append(_flow(left["id"], right["id"], flow_type, label, right.get("evidence_id"), **relation_policy))
    return flows


def _flow(
    source: str,
    target: str,
    flow_type: str,
    label: str,
    evidence_id: object,
    *,
    confidence: float,
    relation_source: str,
    evidence_kind: str,
    display_default: bool,
) -> dict[str, Any]:
    return {
        "id": f"{flow_type}:{source}:{target}",
        "source": source,
        "target": target,
        "type": flow_type,
        "label": label,
        "evidence_id": str(evidence_id) if isinstance(evidence_id, str) and evidence_id else None,
        "confidence": confidence,
        "relation_source": relation_source,
        "evidence_kind": evidence_kind,
        "display_default": display_default,
    }


def _dedupe_flows(flows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for flow in flows:
        existing = deduped.get(str(flow["id"]))
        if existing is None or (not bool(existing.get("display_default", True)) and bool(flow.get("display_default", True))):
            deduped[str(flow["id"])] = flow
    return list(deduped.values())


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


def _is_skill_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return PurePosixPath(path).name.lower() == "skill.md" and "skills" in {part.lower() for part in parts}


def _same_file_surface(surface: dict[str, Any], target: dict[str, Any]) -> bool:
    return str(surface.get("path") or "") == str(target.get("path") or "") and (_int_value(surface.get("line_start")) or 0) == 1


def _summary_cards(entities: list[dict[str, Any]], evolution_index: dict[str, Any] | None, evidence_ratio: float) -> list[dict[str, Any]]:
    counts = Counter(str(entity.get("entity_type") or "concept") for entity in entities)
    changes = sum(len(event.get("changes", [])) for event in evolution_index.get("events", [])) if evolution_index else 0
    return [
        {"id": "surfaces", "label": "Surfaces", "value": counts["plugin_surface"], "detail": "agent entry points"},
        {"id": "workflows", "label": "Workflows", "value": counts["workflow"], "detail": f"{counts['workflow_step']} steps"},
        {"id": "capabilities", "label": "Capabilities", "value": counts["skill"] + counts["command"] + counts["hook"], "detail": "skills, commands, hooks"},
        {"id": "evidence", "label": "Evidence", "value": f"{round(evidence_ratio * 100)}%", "detail": "selected entity coverage"},
        {"id": "evolution", "label": "Evolution", "value": changes, "detail": "git change signals"},
    ]


def _lanes(items: list[dict[str, Any]], lane_totals: Counter[str]) -> list[dict[str, Any]]:
    by_lane: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        item.pop("rank", None)
        by_lane[str(item["lane_id"])].append(item)
    return [
        {
            **lane,
            "item_count": lane_totals.get(str(lane["id"]), 0),
            "items": by_lane.get(str(lane["id"]), []),
        }
        for lane in LANE_DEFINITIONS
    ]


def _source_snippet(repo_path: Path | None, relative_path: str, line_start: int | None, line_end: int | None) -> str | None:
    if repo_path is None or not relative_path or line_start is None:
        return None
    root = repo_path.expanduser().resolve()
    candidate = (root / relative_path).resolve()
    try:
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return None
        lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    bounded_start = max(1, min(line_start, len(lines)))
    bounded_end = max(bounded_start, min(line_end or bounded_start, len(lines)))
    bounded_end = min(bounded_end, bounded_start + SNIPPET_LINE_LIMIT - 1)
    return "\n".join(f"{index}: {lines[index - 1]}" for index in range(bounded_start, bounded_end + 1))


def _metadata_str(item: dict[str, Any], key: str) -> str | None:
    metadata = _dict_value(item.get("metadata"))
    value = metadata.get(key)
    return str(value) if isinstance(value, str) and value else None


def _dict_value(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clean_label(value: str) -> str:
    cleaned = " ".join(value.split())
    return cleaned[:120] if len(cleaned) > 120 else cleaned


def _humanize_event(value: str) -> str:
    return value.replace("_", " ").title()


def _int_value(value: object) -> int | None:
    return value if isinstance(value, int) else None


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
