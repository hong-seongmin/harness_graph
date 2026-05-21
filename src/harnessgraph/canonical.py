from __future__ import annotations

import hashlib
import itertools
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from typing import Any, Literal

from harnessgraph.analysis_policy import noisy_command_pattern, policy_dict, policy_int, policy_str_set, policy_version

ProjectionView = Literal["overview", "skill_command", "workflow", "evolution"]

NOISY_COMMAND_NAMES = policy_str_set("command_noise.names")
NOISY_COMMAND_PATTERN = noisy_command_pattern()
GENERIC_SECTION_TITLES = policy_str_set("generic_section_titles")
PRIMARY_ENTITY_TYPES = {
    "agent_role",
    "command",
    "hook",
    "plugin_surface",
    "skill",
    "workflow",
    "workflow_step",
}
PROJECTION_TOP_LIMIT = policy_int("display_limits.projection_top", 28)
CANONICAL_SCORE = policy_dict("canonical_score")
WEAK_RELATION_POLICY = policy_dict("relations.weak")
DIRECT_RELATION_POLICY = policy_dict("relations.direct")
AGENT_FILENAMES = policy_str_set("file_surfaces.agent_filenames")


def build_canonical_indexes(
    *,
    repo_id: str,
    entity_index: dict[str, Any],
    evolution_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return canonical entity, relation, and projection indexes for analysis UI/storage."""

    raw_entities = [entity for entity in entity_index.get("entities", []) if isinstance(entity, dict)]
    canonical_entities, raw_to_canonical = _canonical_entities(repo_id, raw_entities)
    canonical_relations = _canonical_relations(repo_id, raw_entities, canonical_entities, raw_to_canonical)
    projection_views: tuple[ProjectionView, ...] = ("overview", "skill_command", "workflow", "evolution")
    projections = {
        view: build_projection(
            repo_id=repo_id,
            canonical_index={
                "schema_version": 1,
                "repo_id": repo_id,
                "entities": canonical_entities,
                "relations": canonical_relations,
            },
            evolution_index=evolution_index,
            view=view,
        )
        for view in projection_views
    }
    return {
        "canonical_entity_index": {
            "schema_version": 1,
            "policy_version": policy_version(),
            "repo_id": repo_id,
            "source_schema_version": entity_index.get("schema_version"),
            "entity_count": len(canonical_entities),
            "entities": canonical_entities,
            "quality": _canonical_quality(raw_entities, canonical_entities),
        },
        "canonical_relation_index": {
            "schema_version": 1,
            "policy_version": policy_version(),
            "repo_id": repo_id,
            "relation_count": len(canonical_relations),
            "relations": canonical_relations,
        },
        "graph_projection_index": {
            "schema_version": 1,
            "policy_version": policy_version(),
            "repo_id": repo_id,
            "views": projections,
        },
    }


def build_projection(
    *,
    repo_id: str,
    canonical_index: dict[str, Any],
    evolution_index: dict[str, Any] | None,
    view: ProjectionView,
) -> dict[str, Any]:
    entities = [entity for entity in canonical_index.get("entities", []) if isinstance(entity, dict)]
    relations = [relation for relation in canonical_index.get("relations", []) if isinstance(relation, dict)]
    if view == "skill_command":
        return _skill_command_projection(repo_id, entities, relations)
    if view == "workflow":
        return _workflow_projection(repo_id, entities, relations)
    if view == "evolution":
        return _evolution_projection(repo_id, entities, relations, evolution_index)
    return _overview_projection(repo_id, entities, relations, evolution_index)


def is_noisy_command_name(name: str) -> bool:
    normalized = name.strip().lower()
    if normalized in NOISY_COMMAND_NAMES:
        return True
    if NOISY_COMMAND_PATTERN.match(name.strip()):
        return True
    if normalized.startswith("/") and "." in normalized and not normalized.endswith(".md"):
        return True
    return False


def _canonical_entities(repo_id: str, raw_entities: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    raw_to_key: dict[str, str] = {}
    for entity in raw_entities:
        source_role = _source_role(entity)
        if source_role == "excluded":
            continue
        canonical_type = _canonical_type(entity, source_role)
        if canonical_type is None:
            continue
        key = _canonical_key(entity, canonical_type, source_role)
        grouped[key].append(entity)
        raw_id = str(entity.get("entity_id") or "")
        if raw_id:
            raw_to_key[raw_id] = key

    canonical_entities: list[dict[str, Any]] = []
    raw_to_canonical: dict[str, str] = {}
    for key, candidates in grouped.items():
        candidates = sorted(candidates, key=_candidate_rank)
        primary = candidates[0]
        source_roles = sorted({_source_role(candidate) for candidate in candidates})
        canonical_type = _canonical_type(primary, _source_role(primary)) or str(primary.get("entity_type") or "concept")
        aliases = [_alias(candidate) for candidate in candidates[1:8]]
        entity_uid = _stable_id("canonical", repo_id, key)
        evidence_id = _evidence_id(primary)
        display_name = _display_name(primary, key)
        canonical = {
            "entity_uid": entity_uid,
            "repo_id": repo_id,
            "entity_type": canonical_type,
            "canonical_key": key,
            "display_name": display_name,
            "primary_path": str(primary.get("path") or ""),
            "line_start": _int_or_none(primary.get("line_start") or primary.get("start_line")),
            "line_end": _int_or_none(primary.get("line_end") or primary.get("end_line")),
            "primary_evidence_id": evidence_id,
            "commit_sha": _commit_sha(primary),
            "source_role": _source_role(primary),
            "source_roles": source_roles,
            "quality_flags": _quality_flags(primary, candidates),
            "aliases": aliases,
            "raw_entity_ids": [str(candidate.get("entity_id")) for candidate in candidates if candidate.get("entity_id")],
            "metrics": {
                "candidate_count": len(candidates),
                "alias_count": len(aliases),
                "score": _analysis_score(primary, candidates),
            },
            "metadata": _metadata(primary),
        }
        canonical_entities.append(canonical)
        for candidate in candidates:
            raw_id = str(candidate.get("entity_id") or "")
            if raw_id:
                raw_to_canonical[raw_id] = entity_uid
    canonical_entities.sort(key=lambda item: (-float(item["metrics"]["score"]), str(item["entity_type"]), str(item["display_name"]).lower()))
    return canonical_entities, raw_to_canonical


def _canonical_relations(
    repo_id: str,
    raw_entities: list[dict[str, Any]],
    canonical_entities: list[dict[str, Any]],
    raw_to_canonical: dict[str, str],
) -> list[dict[str, Any]]:
    by_uid = {str(entity["entity_uid"]): entity for entity in canonical_entities}
    raw_by_uid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entity in raw_entities:
        uid = raw_to_canonical.get(str(entity.get("entity_id") or ""))
        if uid:
            raw_by_uid[uid].append(entity)

    relations: dict[tuple[str, str, str], dict[str, Any]] = {}
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entity in canonical_entities:
        path = str(entity.get("primary_path") or "")
        if path:
            by_path[_canonical_path(path)].append(entity)

    def add(
        source: str,
        relation_type: str,
        target: str,
        evidence_id: str | None,
        confidence: float,
        *,
        relation_source: str,
        evidence_kind: str,
        detector_id: str,
        display_default: bool,
    ) -> None:
        if source == target:
            return
        key = (source, relation_type, target)
        existing = relations.get(key)
        if existing:
            if evidence_id and evidence_id not in existing["evidence_ids"]:
                existing["evidence_ids"].append(evidence_id)
            existing["count"] += 1
            existing["confidence"] = max(float(existing["confidence"]), confidence)
            existing["display_default"] = bool(existing.get("display_default")) or display_default
            return
        relations[key] = {
            "relation_id": _stable_id("relation", repo_id, source, relation_type, target),
            "repo_id": repo_id,
            "source_entity_uid": source,
            "target_entity_uid": target,
            "relation_type": relation_type,
            "evidence_ids": [evidence_id] if evidence_id else [],
            "confidence": confidence,
            "relation_source": relation_source,
            "evidence_kind": evidence_kind,
            "detector_id": detector_id,
            "display_default": display_default,
            "policy_version": policy_version(),
            "count": 1,
        }

    for entity in raw_entities:
        uid = raw_to_canonical.get(str(entity.get("entity_id") or ""))
        if not uid:
            continue
        parent_id = str(entity.get("parent_entity_id") or entity.get("workflow_entity_id") or "")
        parent_uid = raw_to_canonical.get(parent_id)
        if parent_uid and by_uid.get(parent_uid, {}).get("entity_type") == "workflow":
            policy = _direct_relation_policy("HAS_STEP")
            add(
                parent_uid,
                "HAS_STEP",
                uid,
                _evidence_id(entity),
                float(policy["confidence"]),
                relation_source=str(policy["relation_source"]),
                evidence_kind=str(policy["evidence_kind"]),
                detector_id="markdown.workflow_parent",
                display_default=bool(policy["display_default"]),
            )

    for path_entities in by_path.values():
        skills = _entities_of(path_entities, "skill")
        commands = _entities_of(path_entities, "command") + _entities_of(path_entities, "command_mention")
        workflows = _entities_of(path_entities, "workflow")
        steps = _entities_of(path_entities, "workflow_step")
        hooks = _entities_of(path_entities, "hook")
        surfaces = _entities_of(path_entities, "plugin_surface")
        roles = _entities_of(path_entities, "agent_role")

        implements_policy = _direct_relation_policy("IMPLEMENTS")
        for skill, workflow in itertools.product(skills[:6], workflows[:8]):
            if _is_skill_file(str(skill.get("primary_path") or "")):
                add(
                    str(skill["entity_uid"]),
                    "IMPLEMENTS",
                    str(workflow["entity_uid"]),
                    workflow.get("primary_evidence_id"),
                    float(implements_policy["confidence"]),
                    relation_source=str(implements_policy["relation_source"]),
                    evidence_kind=str(implements_policy["evidence_kind"]),
                    detector_id="skill_document.workflow_scope",
                    display_default=bool(implements_policy["display_default"]),
                )

        exposes_policy = _direct_relation_policy("EXPOSES")
        for surface, role in itertools.product(surfaces[:4], roles[:4]):
            if _same_file_surface(surface, role):
                add(
                    str(surface["entity_uid"]),
                    "EXPOSES",
                    str(role["entity_uid"]),
                    role.get("primary_evidence_id"),
                    float(exposes_policy["confidence"]),
                    relation_source=str(exposes_policy["relation_source"]),
                    evidence_kind=str(exposes_policy["evidence_kind"]),
                    detector_id="surface_file.agent_role",
                    display_default=bool(exposes_policy["display_default"]),
                )

        weak = _weak_relation_policy()
        for skill, command in itertools.product(skills[:6], commands[:12]):
            add(
                str(skill["entity_uid"]),
                "DEFINES_COMMAND",
                str(command["entity_uid"]),
                command.get("primary_evidence_id"),
                float(weak["confidence"]),
                relation_source=str(weak["relation_source"]),
                evidence_kind=str(weak["evidence_kind"]),
                detector_id="co_location.skill_command",
                display_default=bool(weak["display_default"]),
            )
        for workflow, step in itertools.product(workflows[:6], steps[:40]):
            add(
                str(workflow["entity_uid"]),
                "HAS_STEP",
                str(step["entity_uid"]),
                step.get("primary_evidence_id"),
                float(weak["confidence"]),
                relation_source=str(weak["relation_source"]),
                evidence_kind=str(weak["evidence_kind"]),
                detector_id="co_location.workflow_step",
                display_default=bool(weak["display_default"]),
            )
        for workflow, target in itertools.product(workflows[:6], [*skills[:6], *commands[:12]]):
            add(
                str(workflow["entity_uid"]),
                "USES",
                str(target["entity_uid"]),
                target.get("primary_evidence_id"),
                float(weak["confidence"]),
                relation_source=str(weak["relation_source"]),
                evidence_kind=str(weak["evidence_kind"]),
                detector_id="co_location.workflow_target",
                display_default=bool(weak["display_default"]),
            )
        for hook, workflow in itertools.product(hooks[:6], workflows[:8]):
            add(
                str(hook["entity_uid"]),
                "TRIGGERS",
                str(workflow["entity_uid"]),
                workflow.get("primary_evidence_id"),
                float(weak["confidence"]),
                relation_source=str(weak["relation_source"]),
                evidence_kind=str(weak["evidence_kind"]),
                detector_id="co_location.hook_workflow",
                display_default=bool(weak["display_default"]),
            )
        for surface, target in itertools.product(surfaces[:4], [*skills[:8], *commands[:8], *roles[:4], *hooks[:4]]):
            add(
                str(surface["entity_uid"]),
                "EXPOSES",
                str(target["entity_uid"]),
                target.get("primary_evidence_id"),
                float(weak["confidence"]),
                relation_source=str(weak["relation_source"]),
                evidence_kind=str(weak["evidence_kind"]),
                detector_id="co_location.surface_target",
                display_default=bool(weak["display_default"]),
            )

    return sorted(relations.values(), key=lambda relation: (relation["relation_type"], relation["source_entity_uid"], relation["target_entity_uid"]))


def _overview_projection(
    repo_id: str,
    entities: list[dict[str, Any]],
    relations: list[dict[str, Any]],
    evolution_index: dict[str, Any] | None,
) -> dict[str, Any]:
    groups = [
        _group("entry_surfaces", "surface", "Entry surfaces", "Files and plugin surfaces that expose the harness to agents.", _top(_of_types(entities, {"plugin_surface"}), 10)),
        _group("agent_authority", "surface", "Agent authority", "Agent instruction and role surfaces that govern behavior.", _top(_of_types(entities, {"agent_role"}), 10)),
        _group("workflows", "workflow", "Workflows", "Ordered processes, phases, and workflow documents.", _top(_of_types(entities, {"workflow"}), 12)),
        _group("capabilities", "skill_cluster", "Capabilities", "Primary skills, commands, and hooks.", _top(_of_types(entities, {"skill", "command", "hook"}), 18)),
        _group("evolution", "hotspot", "Evolution signals", "Recently or repeatedly changed harness surfaces.", _evolution_items(repo_id, entities, evolution_index)[:12]),
    ]
    return _projection(repo_id, "overview", "Harness overview", "Where does the harness start, what governs it, and which capabilities matter?", groups, _links_for_groups(groups, relations), entities)


def _skill_command_projection(repo_id: str, entities: list[dict[str, Any]], relations: list[dict[str, Any]]) -> dict[str, Any]:
    by_uid = {str(entity["entity_uid"]): entity for entity in entities}
    outgoing = _outgoing(relations)
    skills = _top(_of_types(entities, {"skill"}), PROJECTION_TOP_LIMIT * 6)
    groups = []
    for skill in skills:
        related = [
            by_uid[relation["target_entity_uid"]]
            for relation in outgoing.get(str(skill["entity_uid"]), [])
            if relation["target_entity_uid"] in by_uid
            and by_uid[relation["target_entity_uid"]]["entity_type"] in {"command", "command_mention", "workflow", "hook", "plugin_surface"}
        ]
        items = [skill, *_top(related, 12)]
        groups.append(
            _group(
                str(skill["entity_uid"]),
                "skill_cluster",
                str(skill["display_name"]),
                _location(skill),
                items,
                metrics={
                    "commands": sum(1 for item in related if item["entity_type"] in {"command", "command_mention"}),
                    "workflows": sum(1 for item in related if item["entity_type"] == "workflow"),
                    "evidence": 1 if skill.get("primary_evidence_id") else 0,
                },
            )
        )
    groups.sort(
        key=lambda group: (
            -int(group["metrics"].get("commands") or 0),
            -int(group["metrics"].get("workflows") or 0),
            float(group["rank"]),
            str(group["label"]).lower(),
        )
    )
    groups = groups[:PROJECTION_TOP_LIMIT]
    return _projection(repo_id, "skill_command", "Skill-command map", "Which capabilities are primary, and which commands/workflows expose them?", groups, _links_for_groups(groups, relations), entities)


def _workflow_projection(repo_id: str, entities: list[dict[str, Any]], relations: list[dict[str, Any]]) -> dict[str, Any]:
    by_uid = {str(entity["entity_uid"]): entity for entity in entities}
    outgoing = _outgoing(relations)
    workflows = _top(_of_types(entities, {"workflow"}), PROJECTION_TOP_LIMIT)
    groups = []
    for workflow in workflows:
        children = [
            by_uid[relation["target_entity_uid"]]
            for relation in outgoing.get(str(workflow["entity_uid"]), [])
            if relation["target_entity_uid"] in by_uid
            and by_uid[relation["target_entity_uid"]]["entity_type"] in {"workflow_step", "skill", "command", "command_mention", "hook"}
        ]
        children.sort(key=lambda item: (_int_or_none(item.get("line_start")) or 0, str(item.get("display_name", "")).lower()))
        groups.append(
            _group(
                str(workflow["entity_uid"]),
                "workflow",
                str(workflow["display_name"]),
                _location(workflow),
                [workflow, *children[:30]],
                metrics={
                    "steps": sum(1 for item in children if item["entity_type"] == "workflow_step"),
                    "commands": sum(1 for item in children if item["entity_type"] in {"command", "command_mention"}),
                },
            )
        )
    return _projection(repo_id, "workflow", "Workflow sequence map", "What sequence does a human or agent follow, and what skills or commands participate?", groups, _links_for_groups(groups, relations), entities)


def _evolution_projection(
    repo_id: str,
    entities: list[dict[str, Any]],
    relations: list[dict[str, Any]],
    evolution_index: dict[str, Any] | None,
) -> dict[str, Any]:
    hotspot_items = _evolution_items(repo_id, entities, evolution_index)
    groups = [_group("hotspots", "hotspot", "Change hotspots", "Harness files with repeated or recent changes.", hotspot_items[:30])]
    cochange_items = _cochange_items(repo_id, evolution_index)
    if cochange_items:
        groups.append(_group("cochange", "change_coupling", "Change coupling", "Files that repeatedly changed in the same commits.", cochange_items[:30]))
    return _projection(repo_id, "evolution", "Evolution impact map", "Which harness surfaces changed often, and what changed together?", groups, _links_for_groups(groups, relations), entities)


def _projection(
    repo_id: str,
    view: ProjectionView,
    title: str,
    question: str,
    groups: list[dict[str, Any]],
    links: list[dict[str, Any]],
    entities: list[dict[str, Any]],
) -> dict[str, Any]:
    focus_items = _top([item for group in groups for item in group["items"]], 12)
    visible_ids = {item["id"] for group in groups for item in group["items"]}
    hidden_weak_links = [
        relation
        for relation in links
        if relation.get("source") in visible_ids
        and relation.get("target") in visible_ids
        and not bool(relation.get("display_default", True))
    ]
    unsupported = [item for item in entities if item.get("entity_type") in PRIMARY_ENTITY_TYPES and not item.get("primary_evidence_id")]
    duplicates = [item for item in entities if "duplicate" in item.get("quality_flags", []) or "alias" in item.get("quality_flags", [])]
    noisy = [item for item in entities if "noise" in item.get("quality_flags", [])]
    supportable = [item for item in entities if item.get("entity_type") in PRIMARY_ENTITY_TYPES]
    supported = [item for item in supportable if item.get("primary_evidence_id")]
    warnings = []
    if supportable and len(supported) / len(supportable) < 0.95:
        warnings.append("Some primary canonical entities lack evidence ids.")
    if noisy:
        warnings.append(f"{len(noisy)} noisy candidates were excluded or downgraded from primary graph views.")
    return {
        "schema_version": 1,
        "policy_version": policy_version(),
        "repo_id": repo_id,
        "view": view,
        "title": title,
        "analyst_question": question,
        "health": {
            "policy_version": policy_version(),
            "evidence_coverage": len(supported) / len(supportable) if supportable else 1.0,
            "unsupported_count": len(unsupported),
            "duplicate_count": len(duplicates),
            "noise_count": len(noisy),
            "hidden_weak_link_count": len(hidden_weak_links),
        },
        "groups": groups,
        "links": links,
        "focus_items": [_projection_item(item) for item in focus_items],
        "warnings": warnings,
    }


def _group(
    group_id: str,
    group_type: str,
    label: str,
    description: str,
    entities: list[dict[str, Any]],
    metrics: dict[str, int | float | str] | None = None,
) -> dict[str, Any]:
    return {
        "id": group_id,
        "type": group_type,
        "label": label,
        "description": description,
        "rank": min((_score(entity) for entity in entities), default=0),
        "metrics": metrics or {"items": len(entities), "evidence": sum(1 for entity in entities if entity.get("primary_evidence_id"))},
        "items": [_projection_item(entity) for entity in entities],
    }


def _projection_item(entity: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(entity.get("entity_uid")),
        "type": str(entity.get("entity_type")),
        "label": str(entity.get("display_name")),
        "path": entity.get("primary_path") or None,
        "line_start": _int_or_none(entity.get("line_start")),
        "line_end": _int_or_none(entity.get("line_end")),
        "evidence_id": entity.get("primary_evidence_id"),
        "score": _score(entity),
        "signals": [str(flag) for flag in entity.get("quality_flags", [])],
        "metadata": {
            "source_role": entity.get("source_role"),
            "aliases": entity.get("aliases", []),
            "metrics": entity.get("metrics", {}),
            "commit_sha": entity.get("commit_sha"),
        },
    }


def _links_for_groups(groups: list[dict[str, Any]], relations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    visible_ids = {item["id"] for group in groups for item in group["items"]}
    links = []
    for relation in relations:
        if relation["source_entity_uid"] not in visible_ids or relation["target_entity_uid"] not in visible_ids:
            continue
        evidence_ids = [str(item) for item in relation.get("evidence_ids", []) if item]
        links.append(
            {
                "source": relation["source_entity_uid"],
                "target": relation["target_entity_uid"],
                "type": relation["relation_type"],
                "label": relation["relation_type"].lower().replace("_", " "),
                "count": int(relation.get("count") or 1),
                "strength": float(relation.get("confidence") or 1.0),
                "confidence": float(relation.get("confidence") or 1.0),
                "relation_source": str(relation.get("relation_source") or "unknown"),
                "evidence_kind": str(relation.get("evidence_kind") or "unknown"),
                "display_default": bool(relation.get("display_default", True)),
                "evidence_ids": evidence_ids[:8],
            }
        )
    return links[:500]


def _evolution_items(repo_id: str, entities: list[dict[str, Any]], evolution_index: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not evolution_index:
        return []
    path_counts: Counter[str] = Counter()
    latest: dict[str, dict[str, Any]] = {}
    for event in evolution_index.get("events", []):
        if not isinstance(event, dict):
            continue
        for change in event.get("changes", []):
            if not isinstance(change, dict):
                continue
            path = str(change.get("path") or "")
            if not path:
                continue
            path_counts[path] += 1
            latest[path] = {"commit": event.get("commit"), "date": event.get("date"), "subject": event.get("subject"), **change}
    path_to_entity = {str(entity.get("primary_path")): entity for entity in entities if entity.get("primary_path")}
    items = []
    for path, count in path_counts.most_common(60):
        entity = path_to_entity.get(path)
        if entity:
            item = dict(entity)
            item["metrics"] = {**dict(item.get("metrics") or {}), "change_count": count}
            item["quality_flags"] = [*item.get("quality_flags", []), "changed"]
            items.append(item)
        else:
            change = latest[path]
            items.append(
                {
                    "entity_uid": _stable_id("hotspot", repo_id, path),
                    "repo_id": repo_id,
                    "entity_type": str(change.get("event_type") or "change_event"),
                    "display_name": _humanize_event_type(str(change.get("event_type") or "changed")),
                    "primary_path": path,
                    "line_start": None,
                    "line_end": None,
                    "primary_evidence_id": None,
                    "commit_sha": change.get("commit"),
                    "source_role": "evolution",
                    "quality_flags": ["git_history"],
                    "metrics": {"score": 30 + count, "change_count": count},
                    "metadata": {"subject": change.get("subject"), "date": change.get("date")},
                }
            )
    return _top(items, 60)


def _cochange_items(repo_id: str, evolution_index: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not evolution_index:
        return []
    pairs: Counter[tuple[str, str]] = Counter()
    for event in evolution_index.get("events", []):
        paths = sorted({str(change.get("path")) for change in event.get("changes", []) if isinstance(change, dict) and change.get("path")})
        for left, right in itertools.combinations(paths[:12], 2):
            pairs[(left, right)] += 1
    items = []
    for (left, right), count in pairs.most_common(40):
        items.append(
            {
                "entity_uid": _stable_id("cochange", repo_id, left, right),
                "repo_id": repo_id,
                "entity_type": "change_coupling",
                "display_name": f"{left} <-> {right}",
                "primary_path": left,
                "line_start": None,
                "line_end": None,
                "primary_evidence_id": None,
                "commit_sha": None,
                "source_role": "evolution",
                "quality_flags": ["cochange"],
                "metrics": {"score": 20 + count, "cochange_count": count},
                "metadata": {"left_path": left, "right_path": right},
            }
        )
    return items


def _source_role(entity: dict[str, Any]) -> str:
    entity_type = str(entity.get("entity_type") or "")
    name = str(entity.get("name") or "").strip()
    path = str(entity.get("path") or "")
    category = str(entity.get("category") or "")
    metadata = _metadata(entity)

    if entity_type == "command" and is_noisy_command_name(name):
        return "excluded"
    if entity_type == "command" and category == "changelog_or_release_notes":
        return "mention"
    if entity_type == "command" and metadata.get("source") != "config" and category not in {"commands", "plugin_metadata"}:
        return "mention"
    if entity_type == "concept" and (PurePosixPath(path).name.lower() in {".gitignore", "license", "code_of_conduct.md"}):
        return "excluded"
    if entity_type == "concept" and name.strip().lower() in GENERIC_SECTION_TITLES:
        return "excluded"
    if entity_type == "skill" and not _is_skill_file(path):
        return "mention"
    return "primary"


def _canonical_type(entity: dict[str, Any], source_role: str) -> str | None:
    entity_type = str(entity.get("entity_type") or "")
    if entity_type == "command" and source_role == "mention":
        return "command_mention"
    if entity_type == "concept" and source_role != "primary":
        return None
    return entity_type or None


def _canonical_key(entity: dict[str, Any], canonical_type: str, source_role: str) -> str:
    path = str(entity.get("path") or "")
    name = _normalize_label(str(entity.get("name") or path))
    if canonical_type == "skill" and _skill_slug(path):
        return f"skill:{_skill_slug(path)}"
    if canonical_type in {"command", "command_mention"}:
        return f"{canonical_type}:{name}"
    if canonical_type in {"plugin_surface", "hook", "agent_role"}:
        return f"{canonical_type}:{_canonical_path(path) or name}"
    if canonical_type == "workflow":
        return f"workflow:{_canonical_path(path)}:{name}"
    if canonical_type == "workflow_step":
        return f"workflow_step:{_canonical_path(path)}:{entity.get('line_start') or entity.get('start_line')}:{name}"
    return f"{canonical_type}:{_canonical_path(path)}:{name}:{source_role}"


def _candidate_rank(entity: dict[str, Any]) -> tuple[int, int, int, str]:
    path = str(entity.get("path") or "")
    line_start = _int_or_none(entity.get("line_start") or entity.get("start_line")) or 999_999
    evidence = 0 if _evidence_id(entity) else 8
    plugin_preference = -5 if path.startswith("plugins/") else 0
    skill_file_preference = -20 if str(entity.get("entity_type") or "") == "skill" and _metadata(entity).get("surface") == "skill_file" else 0
    short_range = (_int_or_none(entity.get("line_end") or entity.get("end_line")) or line_start) - line_start
    return (evidence + plugin_preference + skill_file_preference, short_range, line_start, path)


def _analysis_score(primary: dict[str, Any], candidates: list[dict[str, Any]]) -> float:
    entity_type = str(primary.get("entity_type") or "")
    base_value = CANONICAL_SCORE.get(entity_type, CANONICAL_SCORE.get("default", 20))
    base = float(base_value) if isinstance(base_value, int | float) else 20.0
    if _evidence_id(primary):
        base += 8
    if str(primary.get("category") or "") in {"skills", "agents", "commands", "hooks", "plugin_metadata"}:
        base += 6
    path = str(primary.get("path") or "")
    if path.startswith(("plugins/", "skills/")):
        base += 8
    if path.startswith("prompts/") and entity_type == "workflow":
        base -= 8
    if _is_deprecated(primary):
        base -= 45
    base -= min(len(candidates) - 1, 8) * 0.5
    return float(base)


def _quality_flags(primary: dict[str, Any], candidates: list[dict[str, Any]]) -> list[str]:
    flags = []
    if len(candidates) > 1:
        flags.append("duplicate")
    if any(_canonical_path(str(candidate.get("path") or "")) != str(candidate.get("path") or "") for candidate in candidates):
        flags.append("alias")
    if _source_role(primary) != "primary":
        flags.append(_source_role(primary))
    if _is_deprecated(primary):
        flags.append("deprecated")
    if not _evidence_id(primary):
        flags.append("missing_evidence")
    return flags


def _canonical_quality(raw_entities: list[dict[str, Any]], canonical_entities: list[dict[str, Any]]) -> dict[str, Any]:
    raw_counts = Counter(str(entity.get("entity_type") or "unknown") for entity in raw_entities)
    canonical_counts = Counter(str(entity.get("entity_type") or "unknown") for entity in canonical_entities)
    noisy_commands = sum(1 for entity in raw_entities if str(entity.get("entity_type")) == "command" and is_noisy_command_name(str(entity.get("name") or "")))
    supportable = [entity for entity in canonical_entities if entity.get("entity_type") in PRIMARY_ENTITY_TYPES]
    supported = [entity for entity in supportable if entity.get("primary_evidence_id")]
    return {
        "raw_entity_count": len(raw_entities),
        "canonical_entity_count": len(canonical_entities),
        "raw_counts": dict(raw_counts),
        "canonical_counts": dict(canonical_counts),
        "excluded_noisy_command_count": noisy_commands,
        "evidence_coverage": len(supported) / len(supportable) if supportable else 1.0,
        "policy_version": policy_version(),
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


def _same_file_surface(surface: dict[str, Any], target: dict[str, Any]) -> bool:
    if str(surface.get("primary_path") or "") != str(target.get("primary_path") or ""):
        return False
    return (_int_or_none(surface.get("line_start")) or 0) == 1 and (_int_or_none(target.get("line_start")) or 0) == 1


def _entities_of(items: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [item for item in items if item.get("entity_type") == entity_type]


def _of_types(items: list[dict[str, Any]], entity_types: set[str]) -> list[dict[str, Any]]:
    return [item for item in items if item.get("entity_type") in entity_types and item.get("source_role") == "primary"]


def _top(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    return sorted(items, key=lambda item: (-_score(item), str(item.get("display_name", "")).lower(), str(item.get("primary_path", ""))))[:limit]


def _score(entity: dict[str, Any]) -> float:
    raw_metrics = entity.get("metrics")
    metrics = raw_metrics if isinstance(raw_metrics, dict) else {}
    value = metrics.get("score", 0)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _outgoing(relations: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for relation in relations:
        grouped[str(relation["source_entity_uid"])].append(relation)
    return grouped


def _alias(entity: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity_id": entity.get("entity_id"),
        "path": entity.get("path"),
        "line_start": entity.get("line_start") or entity.get("start_line"),
        "line_end": entity.get("line_end") or entity.get("end_line"),
        "evidence_id": _evidence_id(entity),
    }


def _display_name(entity: dict[str, Any], key: str) -> str:
    name = str(entity.get("name") or "").strip()
    path = str(entity.get("path") or "")
    entity_type = str(entity.get("entity_type") or "")
    normalized = _normalize_label(name)
    if entity_type == "agent_role" and _is_agent_instruction_path(path) and (normalized in GENERIC_SECTION_TITLES or _looks_like_prose_label(name)):
        return PurePosixPath(path).name
    if entity_type == "skill" and _skill_slug(path) and (name.lower() in {"skill.md", "readme.md", ""} or _looks_like_step_label(name)):
        slug = _skill_slug(path)
        if slug:
            return slug.replace("-", " ").replace("_", " ").title()
    return name or path or key


def _metadata(entity: dict[str, Any]) -> dict[str, Any]:
    metadata = entity.get("metadata")
    return dict(metadata) if isinstance(metadata, dict) else {}


def _evidence_id(entity: dict[str, Any]) -> str | None:
    value = entity.get("evidence_ref")
    if isinstance(value, str) and value:
        return value
    evidence = entity.get("evidence")
    if isinstance(evidence, dict) and isinstance(evidence.get("evidence_id"), str):
        return str(evidence["evidence_id"])
    return None


def _commit_sha(entity: dict[str, Any]) -> str | None:
    value = entity.get("commit_sha")
    if isinstance(value, str) and value:
        return value
    evidence = entity.get("evidence")
    if isinstance(evidence, dict) and isinstance(evidence.get("commit_sha"), str):
        return str(evidence["commit_sha"])
    return None


def _canonical_path(path: str) -> str:
    parts = PurePosixPath(path).parts
    if len(parts) >= 5 and parts[0] == "plugins" and parts[2] == "skills":
        return str(PurePosixPath(*parts[2:]))
    return path


def _skill_slug(path: str) -> str | None:
    parts = PurePosixPath(_canonical_path(path)).parts
    if len(parts) >= 3 and parts[0] == "skills" and parts[-1].lower() == "skill.md":
        return parts[1].lower()
    return None


def _is_skill_file(path: str) -> bool:
    return PurePosixPath(path).name.lower() == "skill.md" and "skills" in {part.lower() for part in PurePosixPath(path).parts}


def _is_agent_instruction_path(path: str) -> bool:
    return PurePosixPath(path).name.lower() in AGENT_FILENAMES


def _is_deprecated(entity: dict[str, Any]) -> bool:
    material = f"{entity.get('name', '')} {entity.get('path', '')} {_metadata(entity).get('description', '')}".lower()
    return "deprecated" in material or "deprecation" in material


def _looks_like_step_label(value: str) -> bool:
    stripped = value.strip()
    return bool(re.match(r"^(\d+[.)]\s+|[-*]\s+)", stripped)) or len(stripped) > 90


def _looks_like_prose_label(value: str) -> bool:
    stripped = value.strip()
    return len(stripped) > 90 or bool(re.search(r"[{};=]", stripped))


def _normalize_label(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _location(entity: dict[str, Any]) -> str:
    path = str(entity.get("primary_path") or "")
    start = _int_or_none(entity.get("line_start"))
    end = _int_or_none(entity.get("line_end"))
    if not path:
        return ""
    if start:
        return f"{path}:{start}-{end or start}"
    return path


def _humanize_event_type(value: str) -> str:
    return value.replace("_", " ").title()


def _stable_id(*parts: str) -> str:
    material = "\0".join(parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) else None
