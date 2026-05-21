from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

from harnessgraph.analysis_policy import policy_dict, policy_int, policy_str_set, policy_version

MAX_CONTROL_SURFACES = policy_int("display_limits.analyst_control_surfaces", 8)
MAX_CAPABILITY_CLUSTERS = policy_int("display_limits.analyst_capability_clusters", 12)
MAX_WORKFLOW_SEQUENCES = policy_int("display_limits.analyst_workflow_sequences", 8)
MAX_STEPS_PER_SEQUENCE = policy_int("display_limits.analyst_steps_per_sequence", 10)
MAX_EVENTS_PER_THEME = policy_int("display_limits.analyst_events_per_theme", 8)
WORKFLOW_SOURCE_AUTHORITY = policy_dict("workflow_source_authority")
WORKFLOW_RANK_POLICY = policy_dict("workflow_rank")
WORKFLOW_OPERATIONAL_TERMS = policy_str_set("terms.operational")
WORKFLOW_STEP_KIND_TERMS = {
    str(kind): {str(term).lower() for term in terms if isinstance(term, str)}
    for kind, terms in policy_dict("workflow_step_kind_terms").items()
    if isinstance(terms, list)
}
EVOLUTION_THEME_TERMS = {
    str(theme_id): {str(term).lower() for term in terms if isinstance(term, str)}
    for theme_id, terms in policy_dict("evolution_theme_terms").items()
    if isinstance(terms, list)
}
EVOLUTION_THEME_LABELS = {
    str(theme_id): str(label) for theme_id, label in policy_dict("evolution_theme_labels").items() if isinstance(label, str)
}


def build_analyst_brief(harness_map: dict[str, Any]) -> dict[str, Any]:
    """Fold the harness map into an analyst-readable repo brief.

    The harness map intentionally keeps many source-backed signals. This projection
    answers the first analyst question: "what should I inspect first, and why?"
    """

    items = _items_by_id(harness_map)
    lane_items = _items_by_lane(harness_map)
    workflows = _workflow_sequences(harness_map, items, lane_items)
    themes = _evolution_themes(harness_map, lane_items)
    capabilities = _capability_clusters(harness_map, items, lane_items, workflows)
    control_surfaces = _control_surfaces(lane_items)
    summary_cards = _brief_summary_cards(harness_map, control_surfaces, capabilities, workflows, themes)
    repo_id = str(harness_map.get("repo_id") or "")
    return {
        "schema_version": 1,
        "policy_version": policy_version(),
        "repo_id": repo_id,
        "run_id": _string_or_none(harness_map.get("run_id")),
        "title": f"{repo_id} analyst brief" if repo_id else "Analyst brief",
        "overview": _overview_text(repo_id, control_surfaces, capabilities, workflows, themes),
        "summary_cards": summary_cards,
        "control_surfaces": control_surfaces,
        "primary_capabilities": capabilities,
        "workflow_sequences": workflows,
        "evolution_themes": themes,
        "evidence_coverage": _dict_value(harness_map.get("evidence_coverage")),
        "warnings": [str(item) for item in harness_map.get("warnings", []) if item],
    }


def build_workflow_sequences(harness_map: dict[str, Any]) -> dict[str, Any]:
    items = _items_by_id(harness_map)
    lane_items = _items_by_lane(harness_map)
    return {
        "schema_version": 1,
        "policy_version": policy_version(),
        "repo_id": str(harness_map.get("repo_id") or ""),
        "run_id": _string_or_none(harness_map.get("run_id")),
        "sequences": _workflow_sequences(harness_map, items, lane_items),
        "warnings": [str(item) for item in harness_map.get("warnings", []) if item],
    }


def build_evolution_themes(harness_map: dict[str, Any]) -> dict[str, Any]:
    lane_items = _items_by_lane(harness_map)
    return {
        "schema_version": 1,
        "policy_version": policy_version(),
        "repo_id": str(harness_map.get("repo_id") or ""),
        "run_id": _string_or_none(harness_map.get("run_id")),
        "themes": _evolution_themes(harness_map, lane_items),
        "warnings": [str(item) for item in harness_map.get("warnings", []) if item],
    }


def _control_surfaces(lane_items: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    candidates = lane_items.get("entry_surfaces", []) + lane_items.get("agent_roles", [])
    return [
        {
            **_signal(item),
            "reason": _control_reason(item),
            "related_item_ids": [],
        }
        for item in sorted(candidates, key=_item_sort_key)[:MAX_CONTROL_SURFACES]
    ]


def _capability_clusters(
    harness_map: dict[str, Any],
    items: dict[str, dict[str, Any]],
    lane_items: dict[str, list[dict[str, Any]]],
    workflows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    workflow_ids = {sequence["id"] for sequence in workflows}
    flow_lookup = _connected_ids_by_item(harness_map)
    clusters: list[dict[str, Any]] = []
    candidates = [
        item
        for item in lane_items.get("capabilities", [])
        if str(item.get("type") or "") in {"skill", "command", "hook", "concept"}
    ]
    for item in sorted(candidates, key=_capability_sort_key)[:MAX_CAPABILITY_CLUSTERS]:
        related_ids = [item_id for item_id in flow_lookup.get(str(item.get("id") or ""), []) if item_id in items]
        related_workflows = [
            _brief_related_item(items[item_id])
            for item_id in related_ids
            if item_id in workflow_ids or str(items[item_id].get("type") or "") in {"workflow", "workflow_step"}
        ][:6]
        related_commands = [
            _brief_related_item(items[item_id])
            for item_id in related_ids
            if str(items[item_id].get("type") or "") == "command"
        ][:5]
        related_hooks = [
            _brief_related_item(items[item_id])
            for item_id in related_ids
            if str(items[item_id].get("type") or "") == "hook"
        ][:5]
        evidence_ids = _unique_strings(
            [item.get("evidence_id")]
            + [items[item_id].get("evidence_id") for item_id in related_ids if item_id in items]
        )
        clusters.append(
            {
                **_signal(item),
                "capability_type": str(item.get("type") or "capability"),
                "reason": _capability_reason(item),
                "related_item_ids": related_ids[:12],
                "related_workflows": related_workflows,
                "related_commands": related_commands,
                "related_hooks": related_hooks,
                "evidence_ids": evidence_ids,
            }
        )
    return clusters


def _workflow_sequences(
    harness_map: dict[str, Any],
    items: dict[str, dict[str, Any]],
    lane_items: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    workflows = [item for item in lane_items.get("workflows", []) if str(item.get("type") or "") == "workflow"]
    workflow_steps = [
        item for item in lane_items.get("workflows", []) if str(item.get("type") or "") == "workflow_step"
    ]
    flow_children = _flow_children(harness_map, {"HAS_STEP"})
    connected = _connected_ids_by_item(harness_map)
    sequences: list[dict[str, Any]] = []

    workflow_candidates: list[tuple[dict[str, Any], list[dict[str, Any]], float, list[str]]] = []
    for workflow in workflows:
        workflow_id = str(workflow.get("id") or "")
        steps = _steps_for_workflow(workflow, workflow_steps, flow_children.get(workflow_id, []))
        rank_score, rank_reasons = _workflow_rank(workflow, steps)
        workflow_candidates.append((workflow, steps, rank_score, rank_reasons))

    for workflow, steps, rank_score, rank_reasons in sorted(
        workflow_candidates, key=lambda candidate: _workflow_sort_key(candidate[0], candidate[2])
    )[
        :MAX_WORKFLOW_SEQUENCES
    ]:
        workflow_id = str(workflow.get("id") or "")
        related_capabilities = [
            _brief_related_item(items[item_id])
            for item_id in connected.get(workflow_id, [])
            if item_id in items and str(items[item_id].get("lane_id") or "") == "capabilities"
        ][:8]
        evidence_ids = _unique_strings([workflow.get("evidence_id")] + [step.get("evidence_id") for step in steps])
        phase_labels = _unique_strings([_step_kind(step) for step in steps])
        signal = _signal(workflow)
        signal["metadata"] = {
            **_dict_value(signal.get("metadata")),
            "analysis_rank_score": round(rank_score, 2),
            "analysis_rank_reasons": rank_reasons,
        }
        sequences.append(
            {
                **signal,
                "summary": _workflow_summary(workflow, steps, related_capabilities),
                "trigger": _trigger_text(workflow, steps),
                "phases": phase_labels,
                "steps": [_workflow_step(step, index + 1) for index, step in enumerate(steps[:MAX_STEPS_PER_SEQUENCE])],
                "related_capabilities": related_capabilities,
                "evidence_ids": evidence_ids,
            }
        )

    if not sequences and workflow_steps:
        for path, grouped_steps in _steps_by_path(workflow_steps).items():
            steps = sorted(grouped_steps, key=_item_sort_key)[:MAX_STEPS_PER_SEQUENCE]
            representative = steps[0]
            sequences.append(
                {
                    **_signal(representative),
                    "id": f"workflow-sequence:{path}",
                    "type": "workflow",
                    "label": path or "Workflow steps",
                    "summary": f"{len(grouped_steps)} ordered workflow step(s) were detected in `{path}`.",
                    "trigger": _trigger_text(representative, steps),
                    "phases": _unique_strings([_step_kind(step) for step in steps]),
                    "steps": [_workflow_step(step, index + 1) for index, step in enumerate(steps)],
                    "related_capabilities": [],
                    "evidence_ids": _unique_strings([step.get("evidence_id") for step in steps]),
                }
            )
            if len(sequences) >= MAX_WORKFLOW_SEQUENCES:
                break
    return sequences


def _evolution_themes(
    harness_map: dict[str, Any],
    lane_items: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    del harness_map
    events = lane_items.get("evolution_signals", [])
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in events:
        grouped[_theme_key(item)].append(item)

    themes: list[dict[str, Any]] = []
    for theme_id, theme_events in sorted(grouped.items(), key=lambda entry: (-len(entry[1]), entry[0])):
        sorted_events = sorted(theme_events, key=_event_sort_key)
        affected_paths = _top_values(str(event.get("path") or "") for event in sorted_events if event.get("path"))
        representative_events = [_evolution_event(event) for event in sorted_events[:MAX_EVENTS_PER_THEME]]
        first_commit = _first_commit(sorted_events)
        latest_commit = _latest_commit(sorted_events)
        themes.append(
            {
                "id": theme_id,
                "label": _theme_label(theme_id),
                "summary": _theme_summary(theme_id, sorted_events, affected_paths),
                "event_count": len(theme_events),
                "first_seen_commit": first_commit,
                "latest_commit": latest_commit,
                "affected_paths": affected_paths,
                "representative_events": representative_events,
                "evidence_refs": _evolution_evidence_refs(sorted_events[:MAX_EVENTS_PER_THEME]),
            }
        )
    return themes


def _items_by_id(harness_map: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("id")): item
        for lane in harness_map.get("lanes", [])
        if isinstance(lane, dict)
        for item in lane.get("items", [])
        if isinstance(item, dict) and item.get("id")
    }


def _items_by_lane(harness_map: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    lanes: dict[str, list[dict[str, Any]]] = {}
    for lane in harness_map.get("lanes", []):
        if not isinstance(lane, dict):
            continue
        lane_id = str(lane.get("id") or "")
        lanes[lane_id] = [item for item in lane.get("items", []) if isinstance(item, dict)]
    return lanes


def _signal(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "type": str(item.get("type") or ""),
        "label": str(item.get("label") or ""),
        "description": str(item.get("description") or ""),
        "path": str(item.get("path") or ""),
        "line_start": _int_or_none(item.get("line_start")),
        "line_end": _int_or_none(item.get("line_end")),
        "evidence_id": _string_or_none(item.get("evidence_id")),
        "commit_sha": _string_or_none(item.get("commit_sha")),
        "snippet": _string_or_none(item.get("snippet")),
        "metadata": _dict_value(item.get("metadata")),
    }


def _brief_related_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "type": str(item.get("type") or ""),
        "label": str(item.get("label") or ""),
        "path": str(item.get("path") or ""),
        "line_start": _int_or_none(item.get("line_start")),
        "line_end": _int_or_none(item.get("line_end")),
        "evidence_id": _string_or_none(item.get("evidence_id")),
    }


def _workflow_step(item: dict[str, Any], order: int) -> dict[str, Any]:
    return {
        **_signal(item),
        "order": order,
        "step_kind": _step_kind(item),
        "instruction": _step_instruction(item),
    }


def _evolution_event(item: dict[str, Any]) -> dict[str, Any]:
    metadata = _dict_value(item.get("metadata"))
    return {
        "id": str(item.get("id") or ""),
        "event_type": str(item.get("type") or "change"),
        "label": str(item.get("label") or "Change"),
        "summary": str(item.get("description") or ""),
        "path": str(item.get("path") or ""),
        "commit_sha": _string_or_none(item.get("commit_sha")),
        "date": _string_or_none(metadata.get("date")),
        "status": _string_or_none(metadata.get("status")),
        "category": _string_or_none(metadata.get("category")),
        "snippet": _string_or_none(item.get("snippet")),
    }


def _brief_summary_cards(
    harness_map: dict[str, Any],
    control_surfaces: list[dict[str, Any]],
    capabilities: list[dict[str, Any]],
    workflows: list[dict[str, Any]],
    themes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_cards = harness_map.get("summary_cards", [])
    source_by_id = {
        str(card.get("id")): card
        for card in source_cards
        if isinstance(card, dict) and isinstance(card.get("id"), str)
    }
    evidence_ratio = _dict_value(harness_map.get("evidence_coverage")).get("ratio")
    evidence_value = f"{round(float(evidence_ratio) * 100)}%" if isinstance(evidence_ratio, int | float) else "n/a"
    return [
        {
            "id": "control_surfaces",
            "label": "Control Surfaces",
            "value": len(control_surfaces),
            "detail": "entry and policy surfaces to inspect first",
        },
        {
            "id": "workflow_paths",
            "label": "Workflow Paths",
            "value": len(workflows),
            "detail": "ordered harness behaviors",
        },
        {
            "id": "capability_clusters",
            "label": "Capability Clusters",
            "value": len(capabilities),
            "detail": "skills, commands, hooks, concepts",
        },
        {
            "id": "evolution_themes",
            "label": "Evolution Themes",
            "value": len(themes),
            "detail": "git-backed change groupings",
        },
        {
            "id": "evidence",
            "label": "Evidence Coverage",
            "value": evidence_value,
            "detail": str(source_by_id.get("evidence", {}).get("detail") or "selected entity coverage"),
        },
    ]


def _overview_text(
    repo_id: str,
    control_surfaces: list[dict[str, Any]],
    capabilities: list[dict[str, Any]],
    workflows: list[dict[str, Any]],
    themes: list[dict[str, Any]],
) -> str:
    name = f"`{repo_id}`" if repo_id else "This repository"
    return (
        f"{name} should be read from control surfaces into workflow paths, then into capability clusters and "
        f"evolution themes. This projection highlights {len(control_surfaces)} control surface(s), "
        f"{len(workflows)} workflow path(s), {len(capabilities)} capability cluster(s), and {len(themes)} "
        "git-backed evolution theme(s), with source locations retained for verification."
    )


def _connected_ids_by_item(harness_map: dict[str, Any]) -> dict[str, list[str]]:
    connected: dict[str, list[str]] = defaultdict(list)
    for flow in harness_map.get("flows", []):
        if not isinstance(flow, dict):
            continue
        if not bool(flow.get("display_default", True)):
            continue
        source = str(flow.get("source") or "")
        target = str(flow.get("target") or "")
        if source and target:
            connected[source].append(target)
            connected[target].append(source)
    return {key: _unique_strings(values) for key, values in connected.items()}


def _flow_children(harness_map: dict[str, Any], flow_types: set[str]) -> dict[str, list[str]]:
    children: dict[str, list[str]] = defaultdict(list)
    for flow in harness_map.get("flows", []):
        if not isinstance(flow, dict) or str(flow.get("type") or "") not in flow_types:
            continue
        if not bool(flow.get("display_default", True)):
            continue
        source = str(flow.get("source") or "")
        target = str(flow.get("target") or "")
        if source and target:
            children[source].append(target)
    return children


def _steps_for_workflow(
    workflow: dict[str, Any],
    workflow_steps: list[dict[str, Any]],
    flow_step_ids: list[str],
) -> list[dict[str, Any]]:
    workflow_id = str(workflow.get("id") or "")
    path = str(workflow.get("path") or "")
    start = _int_or_none(workflow.get("line_start"))
    end = _int_or_none(workflow.get("line_end"))
    flow_step_set = set(flow_step_ids)
    matched: list[dict[str, Any]] = []
    for step in workflow_steps:
        metadata = _dict_value(step.get("metadata"))
        step_id = str(step.get("id") or "")
        step_path = str(step.get("path") or "")
        step_line = _int_or_none(step.get("line_start"))
        explicit_parent = workflow_id in {
            str(metadata.get("workflow_entity_id") or ""),
            str(metadata.get("parent_entity_id") or ""),
        }
        same_range = path and step_path == path and step_line is not None and (start is None or step_line >= start) and (
            end is None or step_line <= max(end, start or end)
        )
        if step_id in flow_step_set or explicit_parent or same_range:
            matched.append(step)
    return sorted(_dedupe_items(matched), key=_item_sort_key)


def _steps_by_path(workflow_steps: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for step in workflow_steps:
        grouped[str(step.get("path") or "")].append(step)
    return grouped


def _step_kind(item: dict[str, Any]) -> str:
    text = _item_text(item)
    for kind, terms in WORKFLOW_STEP_KIND_TERMS.items():
        if any(term in text for term in terms):
            return kind
    return "step"


def _step_instruction(item: dict[str, Any]) -> str:
    snippet = _string_or_none(item.get("snippet"))
    if snippet:
        first = snippet.splitlines()[0]
        if ": " in first:
            return first.split(": ", 1)[1][:180]
        return first[:180]
    return str(item.get("description") or item.get("label") or "")


def _workflow_summary(
    workflow: dict[str, Any],
    steps: list[dict[str, Any]],
    related_capabilities: list[dict[str, Any]],
) -> str:
    path = str(workflow.get("path") or "unknown source")
    if steps:
        phases = ", ".join(_unique_strings([_step_kind(step) for step in steps])[:4])
        return f"{len(steps)} ordered step(s) extracted from `{path}`; dominant phase(s): {phases}."
    if related_capabilities:
        return f"No ordered steps were selected, but {len(related_capabilities)} related capability signal(s) connect to this workflow."
    return f"Workflow signal extracted from `{path}`; ordered steps were not detected in the current projection."


def _trigger_text(workflow: dict[str, Any], steps: list[dict[str, Any]]) -> str:
    trigger_steps = [step for step in steps if _step_kind(step) == "trigger"]
    source = trigger_steps[0] if trigger_steps else steps[0] if steps else workflow
    return _step_instruction(source) or str(source.get("label") or "Start from the workflow source location.")


def _theme_key(item: dict[str, Any]) -> str:
    text = _item_text(item)
    for theme_id, terms in EVOLUTION_THEME_TERMS.items():
        if any(term in text for term in terms):
            return theme_id
    return "repository_evolution"


def _theme_label(theme_id: str) -> str:
    return EVOLUTION_THEME_LABELS.get(theme_id, theme_id.replace("_", " ").title())


def _theme_summary(theme_id: str, events: list[dict[str, Any]], affected_paths: list[str]) -> str:
    label = _theme_label(theme_id).lower()
    path_text = ", ".join(f"`{path}`" for path in affected_paths[:3]) if affected_paths else "no path metadata"
    return f"{len(events)} git-backed signal(s) indicate {label}; inspect {path_text} first."


def _evolution_evidence_refs(events: list[dict[str, Any]]) -> list[str]:
    refs: list[str] = []
    for event in events:
        commit = _string_or_none(event.get("commit_sha"))
        path = str(event.get("path") or "")
        if commit and path:
            refs.append(f"commit:{commit}:{path}")
        elif commit:
            refs.append(f"commit:{commit}")
        elif path:
            refs.append(f"path:{path}")
    return _unique_strings(refs)


def _control_reason(item: dict[str, Any]) -> str:
    item_type = str(item.get("type") or "")
    if item_type == "plugin_surface":
        return "Runtime or tool-specific entry point that exposes the harness."
    if item_type == "agent_role":
        return "Instruction surface that constrains agent behavior and authority."
    return "High-level surface an analyst should verify before reading lower-level behavior."


def _capability_reason(item: dict[str, Any]) -> str:
    item_type = str(item.get("type") or "")
    if item_type == "skill":
        return "Reusable capability likely invoked by users or other harness workflows."
    if item_type == "command":
        return "Command surface that can trigger a harness behavior."
    if item_type == "hook":
        return "Runtime automation or guard point that changes execution behavior."
    return "Recurring harness concept connected to workflow or capability evidence."


def _capability_sort_key(item: dict[str, Any]) -> tuple[int, str, int]:
    type_weight = {"skill": 0, "command": 1, "hook": 2, "concept": 3}
    return (
        type_weight.get(str(item.get("type") or ""), 9),
        str(item.get("path") or ""),
        _int_or_none(item.get("line_start")) or 0,
    )


def _workflow_rank(item: dict[str, Any], steps: list[dict[str, Any]]) -> tuple[float, list[str]]:
    category = _source_category(item)
    default_score = WORKFLOW_SOURCE_AUTHORITY.get("other", 30)
    raw_score = WORKFLOW_SOURCE_AUTHORITY.get(category, default_score)
    score = float(raw_score) if isinstance(raw_score, int | float) else 30.0
    reasons = [f"source_category:{category}={int(score)}"]

    if steps:
        step_score = min(_policy_int(WORKFLOW_RANK_POLICY, "max_step_bonus", 40), len(steps) * _policy_int(WORKFLOW_RANK_POLICY, "step_weight", 8))
        score += step_score
        reasons.append(f"ordered_steps:{len(steps)}=+{step_score}")

    phase_count = len(_unique_strings(_step_kind(step) for step in steps))
    if phase_count:
        phase_score = min(_policy_int(WORKFLOW_RANK_POLICY, "max_phase_bonus", 20), phase_count * _policy_int(WORKFLOW_RANK_POLICY, "phase_weight", 4))
        score += phase_score
        reasons.append(f"phase_variety:{phase_count}=+{phase_score}")

    if item.get("evidence_id"):
        evidence_bonus = _policy_int(WORKFLOW_RANK_POLICY, "evidence_bonus", 10)
        score += evidence_bonus
        reasons.append(f"evidence_ref=+{evidence_bonus}")

    operational_score = _operational_specificity_score(item, steps)
    if operational_score:
        score += operational_score
        reasons.append(f"operational_terms=+{operational_score}")

    return score, reasons


def _workflow_sort_key(item: dict[str, Any], rank_score: float) -> tuple[float, str, int]:
    return (-rank_score, str(item.get("path") or ""), _int_or_none(item.get("line_start")) or 0)


def _source_category(item: dict[str, Any]) -> str:
    metadata = _dict_value(item.get("metadata"))
    category = str(metadata.get("category") or "").lower()
    if category:
        return category
    path = str(item.get("path") or "").lower()
    if "/skills/" in path or path.endswith("skill.md"):
        return "skills"
    if path.endswith(("agents.md", "claude.md", "gemini.md")):
        return "agents"
    if path.endswith("readme.md"):
        return "readme"
    if path.startswith("docs/"):
        return "docs"
    if "/commands/" in path or path.startswith("prompts/"):
        return "commands"
    if "/hooks/" in path:
        return "hooks"
    if "changelog" in path or "release" in path:
        return "changelog_or_release_notes"
    return "other"


def _operational_specificity_score(item: dict[str, Any], steps: list[dict[str, Any]]) -> int:
    haystack = " ".join([_item_text(item)] + [_item_text(step) for step in steps])
    matches = {term for term in WORKFLOW_OPERATIONAL_TERMS if term in haystack}
    return min(
        _policy_int(WORKFLOW_RANK_POLICY, "max_operational_bonus", 18),
        len(matches) * _policy_int(WORKFLOW_RANK_POLICY, "operational_term_weight", 3),
    )


def _item_sort_key(item: dict[str, Any]) -> tuple[str, int, str]:
    return (str(item.get("path") or ""), _int_or_none(item.get("line_start")) or 0, str(item.get("label") or ""))


def _event_sort_key(item: dict[str, Any]) -> tuple[str, str, str]:
    metadata = _dict_value(item.get("metadata"))
    return (
        str(metadata.get("date") or ""),
        str(item.get("commit_sha") or ""),
        str(item.get("path") or ""),
    )


def _item_text(item: dict[str, Any]) -> str:
    metadata = _dict_value(item.get("metadata"))
    heading_path = metadata.get("heading_path")
    heading_text = " ".join(str(value) for value in heading_path) if isinstance(heading_path, list) else ""
    return " ".join(
        [
            str(item.get("type") or ""),
            str(item.get("label") or ""),
            str(item.get("description") or ""),
            str(item.get("path") or ""),
            str(metadata.get("category") or ""),
            heading_text,
        ]
    ).lower()


def _first_commit(events: list[dict[str, Any]]) -> str | None:
    for event in events:
        commit = _string_or_none(event.get("commit_sha"))
        if commit:
            return commit
    return None


def _latest_commit(events: list[dict[str, Any]]) -> str | None:
    for event in reversed(events):
        commit = _string_or_none(event.get("commit_sha"))
        if commit:
            return commit
    return None


def _top_values(values: Any) -> list[str]:
    counts = Counter(str(value) for value in values if value)
    return [value for value, _count in counts.most_common(8)]


def _dedupe_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for item in items:
        deduped.setdefault(str(item.get("id") or ""), item)
    return [item for key, item in deduped.items() if key]


def _unique_strings(values: Iterable[object]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _dict_value(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _policy_int(policy: dict[str, Any], key: str, default: int) -> int:
    value = policy.get(key)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else default


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
