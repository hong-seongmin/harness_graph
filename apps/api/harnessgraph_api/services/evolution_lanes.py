from __future__ import annotations

import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.derived_artifacts import resolve_json_artifact
from apps.api.harnessgraph_api.services.operation_projection import repo_operation_projection
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisRun, Repo
from harnessgraph.evolution import mine_git_history

TRACKS: tuple[dict[str, str], ...] = (
    {"id": "skills", "label": "Skills", "description": "SKILL.md and skills directory changes."},
    {"id": "commands", "label": "Commands", "description": "Slash, dollar, and command surface changes."},
    {"id": "workflows", "label": "Workflows", "description": "Workflow, phase, and process changes."},
    {"id": "hooks", "label": "Hooks", "description": "Hook scripts and runtime hook changes."},
    {"id": "plugin_surfaces", "label": "Plugin Surfaces", "description": "Plugin metadata and agent instruction surfaces."},
    {"id": "docs_policy", "label": "Docs / Policy", "description": "Documentation, policy, and repository guidance changes."},
)

TRACK_LABELS = {track["id"]: track["label"] for track in TRACKS}
TRACK_DESCRIPTIONS = {track["id"]: track["description"] for track in TRACKS}


@dataclass(frozen=True)
class EvolutionEvent:
    id: str
    track_id: str
    stage_id: str
    event_type: str
    label: str
    summary: str
    path: str
    commit_sha: str | None
    date: str | None
    status: str | None
    category: str | None
    snippet: str | None
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class EvolutionStageDefinition:
    id: str
    label: str
    summary: str
    dominant_track_id: str


async def repo_evolution_lanes(session: AsyncSession, store: ArtifactStore, repo: Repo) -> dict[str, Any]:
    repo_path = Path(repo.local_path)
    resolved = await _resolve_evolution_index(session, store, repo, repo_path)
    run = resolved.run
    evolution_index = resolved.payload
    coverage_source = "artifact" if resolved.source == "analysis-artifact" else "live_git"
    artifact_reason = resolved.invalid_reason

    operation_projection = await repo_operation_projection(session, store, repo)
    operation_lookup = _operation_lookup_by_path(operation_projection)
    warnings: list[str] = []
    raw_events = _flatten_events(repo.repo_id, repo_path, evolution_index, operation_lookup, warnings, include_snippets=False)
    granularity = _granularity(raw_events)
    events, stage_definitions = _assign_temporal_stages(raw_events, granularity)
    coverage = _coverage_response(repo_path, evolution_index, coverage_source, artifact_reason)

    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": run.run_id if run is not None else operation_projection.get("run_id"),
        "granularity": granularity,
        "time_range": _time_range(events),
        "coverage": coverage,
        "tracks": _tracks(events, granularity, include_event_ids=False),
        "stages": _stages(events, stage_definitions),
        "events": [],
        "commits": [],
        "warnings": [*resolved.warnings, *warnings, *[str(item) for item in evolution_index.get("warnings", [])]],
    }


async def repo_evolution_events(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    stage_id: str | None = None,
    track_id: str | None = None,
    bucket_id: str | None = None,
    page: int = 1,
    limit: int = 50,
) -> dict[str, Any]:
    repo_path = Path(repo.local_path)
    resolved = await _resolve_evolution_index(session, store, repo, repo_path)
    operation_projection = await repo_operation_projection(session, store, repo)
    operation_lookup = _operation_lookup_by_path(operation_projection)
    raw_events = _flatten_events(repo.repo_id, repo_path, resolved.payload, operation_lookup, [], include_snippets=False)
    granularity = _granularity(raw_events)
    events, _stage_definitions = _assign_temporal_stages(raw_events, granularity)
    filtered = [
        event
        for event in events
        if (stage_id is None or event.stage_id == stage_id)
        and (track_id is None or event.track_id == track_id)
        and (bucket_id is None or _event_bucket_id(event, granularity) == bucket_id)
    ]
    paged = _page(filtered, page=page, limit=limit)
    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": resolved.run.run_id if resolved.run is not None else None,
        "page": paged["page"],
        "limit": paged["limit"],
        "total": paged["total"],
        "events": [_event_response(event, operation_lookup.get(event.path, {})) for event in paged["items"]],
        "warnings": resolved.warnings,
    }


async def repo_evolution_commits(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    *,
    stage_id: str | None = None,
    page: int = 1,
    limit: int = 50,
) -> dict[str, Any]:
    repo_path = Path(repo.local_path)
    resolved = await _resolve_evolution_index(session, store, repo, repo_path)
    operation_projection = await repo_operation_projection(session, store, repo)
    operation_lookup = _operation_lookup_by_path(operation_projection)
    raw_events = _flatten_events(repo.repo_id, repo_path, resolved.payload, operation_lookup, [], include_snippets=False)
    granularity = _granularity(raw_events)
    events, _stage_definitions = _assign_temporal_stages(raw_events, granularity)
    if stage_id is not None:
        stage_commit_shas = {event.commit_sha for event in events if event.stage_id == stage_id and event.commit_sha}
        filtered_index = {
            **resolved.payload,
            "events": [
                item
                for item in resolved.payload.get("events", [])
                if isinstance(item, dict) and item.get("commit") in stage_commit_shas
            ],
        }
    else:
        filtered_index = resolved.payload
    commits = _commits(filtered_index, events)
    paged = _page(commits, page=page, limit=limit)
    return {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": resolved.run.run_id if resolved.run is not None else None,
        "page": paged["page"],
        "limit": paged["limit"],
        "total": paged["total"],
        "commits": paged["items"],
        "warnings": resolved.warnings,
    }


def repo_evolution_snippet(repo: Repo, *, commit_sha: str, path: str, status: str | None = None) -> dict[str, Any]:
    warnings: list[str] = []
    snippet = _commit_snippet(Path(repo.local_path), commit_sha, path, status, {}, warnings)
    return {
        "repo_id": repo.repo_id,
        "commit_sha": commit_sha,
        "path": path,
        "status": status,
        "snippet": snippet,
        "warnings": warnings,
    }


async def _resolve_evolution_index(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    repo_path: Path,
):
    async def builder(_run: AnalysisRun | None) -> dict[str, Any]:
        return mine_git_history(repo_path)

    return await resolve_json_artifact(
        session,
        store,
        repo,
        artifact_key="evolution_index",
        artifact_kind="evolution-index",
        snapshot_column="evolution_artifact_id",
        expected_schema_version=1,
        builder=builder,
        validator=lambda payload: _artifact_reuse_blocker(repo_path, payload),
    )


def _flatten_events(
    repo_id: str,
    repo_path: Path,
    evolution_index: dict[str, Any],
    operation_lookup: dict[str, dict[str, Any]],
    warnings: list[str],
    *,
    include_snippets: bool,
) -> list[EvolutionEvent]:
    events: list[EvolutionEvent] = []
    snippet_cache: dict[tuple[str, str, str], str | None] = {}
    for commit in evolution_index.get("events", []):
        if not isinstance(commit, dict):
            continue
        commit_sha = _string_or_none(commit.get("commit"))
        date = _string_or_none(commit.get("date"))
        summary = str(commit.get("subject") or "")
        changes = commit.get("changes")
        if not isinstance(changes, list):
            continue
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                continue
            path = str(change.get("path") or "")
            if not path:
                continue
            event_type = str(change.get("event_type") or "git_change")
            status = _string_or_none(change.get("status"))
            category = _string_or_none(change.get("category"))
            track_id = _track_for_event(event_type, category, path, summary)
            event_id = f"evolution:{repo_id}:{commit_sha or 'unknown'}:{index}:{path}"
            snippet = _commit_snippet(repo_path, commit_sha, path, status, snippet_cache, warnings) if include_snippets else None
            evidence_refs = [f"commit:{commit_sha}:{path}"] if commit_sha else [f"path:{path}"]
            evidence_refs.extend(_path_evidence_ids(operation_lookup.get(path, {})))
            events.append(
                EvolutionEvent(
                    id=event_id,
                    track_id=track_id,
                    stage_id=_stage_for_event(track_id, event_type, path, summary),
                    event_type=event_type,
                    label=_humanize_event(event_type),
                    summary=summary,
                    path=path,
                    commit_sha=commit_sha,
                    date=date,
                    status=status,
                    category=category,
                    snippet=snippet,
                    evidence_refs=tuple(_unique(evidence_refs)),
                )
            )
    return sorted(events, key=_event_sort_key)


def _operation_lookup_by_path(operation_projection: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = defaultdict(lambda: {"operations": {}, "entities": {}, "relations": {}})
    operations = operation_projection.get("operations")
    if not isinstance(operations, list):
        return {}
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        operation_ref = {
            "id": str(operation.get("id") or ""),
            "label": str(operation.get("label") or ""),
            "summary": str(operation.get("summary") or ""),
            "completeness": str(operation.get("completeness") or "unknown"),
            "confidence": _float(operation.get("confidence")),
        }
        for node in _operation_nodes(operation):
            path = _string_or_none(node.get("path"))
            if not path:
                continue
            lookup[path]["operations"][operation_ref["id"]] = operation_ref
            lookup[path]["entities"][str(node.get("id") or "")] = {
                "id": str(node.get("id") or ""),
                "type": str(node.get("type") or ""),
                "label": str(node.get("label") or ""),
                "path": path,
                "line_start": _int_or_none(node.get("line_start")),
                "line_end": _int_or_none(node.get("line_end")),
                "evidence_ids": _strings(node.get("evidence_ids")),
                "operation_id": operation_ref["id"],
                "operation_label": operation_ref["label"],
            }
        for relation in _operation_relations(operation):
            path = _string_or_none(relation.get("path"))
            if not path:
                continue
            lookup[path]["operations"][operation_ref["id"]] = operation_ref
            relation_id = str(relation.get("id") or f"{operation_ref['id']}:{relation.get('source')}:{relation.get('target')}:{relation.get('type')}")
            lookup[path]["relations"][relation_id] = {
                "id": relation_id,
                "operation_id": operation_ref["id"],
                "operation_label": operation_ref["label"],
                "source": str(relation.get("source") or ""),
                "target": str(relation.get("target") or ""),
                "source_label": str(relation.get("source_label") or relation.get("source") or ""),
                "target_label": str(relation.get("target_label") or relation.get("target") or ""),
                "type": str(relation.get("type") or ""),
                "verb": str(relation.get("label") or relation.get("type") or ""),
                "path": path,
                "line_start": _int_or_none(relation.get("line_start")),
                "line_end": _int_or_none(relation.get("line_end")),
                "evidence_ids": _strings(relation.get("evidence_ids")),
                "confidence": _float(relation.get("confidence")),
            }
    return {path: dict(value) for path, value in lookup.items()}


def _operation_nodes(operation: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = operation.get("nodes")
    return [node for node in nodes if isinstance(node, dict)] if isinstance(nodes, list) else []


def _operation_relations(operation: dict[str, Any]) -> list[dict[str, Any]]:
    relations: list[dict[str, Any]] = []
    for collection_name in ("edges", "supporting_relations"):
        collection = operation.get(collection_name)
        if isinstance(collection, list):
            relations.extend(item for item in collection if isinstance(item, dict))
    groups = operation.get("groups")
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            group_relations = group.get("relations")
            if isinstance(group_relations, list):
                relations.extend(item for item in group_relations if isinstance(item, dict))
    return relations


def _tracks(events: list[EvolutionEvent], granularity: str, *, include_event_ids: bool = True) -> list[dict[str, Any]]:
    events_by_track: dict[str, list[EvolutionEvent]] = defaultdict(list)
    for event in events:
        events_by_track[event.track_id].append(event)
    tracks: list[dict[str, Any]] = []
    for track in TRACKS:
        track_events = events_by_track.get(track["id"], [])
        payload = {
            "id": track["id"],
            "label": track["label"],
            "description": track["description"],
            "count": len(track_events),
            "buckets": _buckets(track_events, granularity, include_event_ids=include_event_ids),
            "event_ids": [event.id for event in track_events] if include_event_ids else [],
        }
        tracks.append(payload)
    return tracks


def _buckets(events: list[EvolutionEvent], granularity: str, *, include_event_ids: bool = True) -> list[dict[str, Any]]:
    grouped: dict[str, list[EvolutionEvent]] = defaultdict(list)
    for event in events:
        parsed = _parse_date(event.date)
        if parsed is None:
            continue
        grouped[_bucket_key(parsed, granularity)].append(event)
    buckets = []
    for key, bucket_events in sorted(grouped.items()):
        commit_shas = {event.commit_sha for event in bucket_events if event.commit_sha}
        buckets.append(
            {
                "id": key,
                "label": _bucket_label(key, granularity),
                "start_date": _bucket_start(key, granularity),
                "end_date": _bucket_end(key, granularity),
                "count": len(bucket_events),
                "magnitude": len(bucket_events),
                "commit_count": len(commit_shas),
                "event_ids": [event.id for event in bucket_events] if include_event_ids else [],
                "sample_event_ids": [event.id for event in bucket_events[:5]],
                "sample_subjects": _top_values(event.summary for event in bucket_events)[:3],
                "dominant_event_type": Counter(event.event_type for event in bucket_events).most_common(1)[0][0],
            }
        )
    return buckets


def _assign_temporal_stages(
    events: list[EvolutionEvent], granularity: str
) -> tuple[list[EvolutionEvent], dict[str, EvolutionStageDefinition]]:
    buckets: list[tuple[str, str, list[EvolutionEvent]]] = []
    grouped: dict[str, list[EvolutionEvent]] = defaultdict(list)
    for event in events:
        parsed = _parse_date(event.date)
        if parsed is None:
            continue
        grouped[_bucket_key(parsed, granularity)].append(event)
    for key, bucket_events in sorted(grouped.items()):
        dominant_track = _dominant_stage_track(bucket_events)
        buckets.append((key, dominant_track, bucket_events))

    stage_by_bucket: dict[str, str] = {}
    definitions: dict[str, EvolutionStageDefinition] = {}
    current_track: str | None = None
    current_stage_id: str | None = None
    stage_index = 0

    for key, dominant_track, _bucket_events in buckets:
        if dominant_track != current_track:
            stage_index += 1
            current_track = dominant_track
            current_stage_id = f"phase_{stage_index:02d}_{dominant_track}_{key.lower().replace('-', '_')}"
            label, summary = _temporal_stage_copy(stage_index, dominant_track)
            definitions[current_stage_id] = EvolutionStageDefinition(
                id=current_stage_id,
                label=label,
                summary=summary,
                dominant_track_id=dominant_track,
            )
        if current_stage_id is not None:
            stage_by_bucket[key] = current_stage_id

    assigned_events: list[EvolutionEvent] = []
    for event in events:
        parsed = _parse_date(event.date)
        bucket_key = _bucket_key(parsed, granularity) if parsed is not None else None
        stage_id = stage_by_bucket.get(bucket_key or "", event.stage_id)
        assigned_events.append(replace(event, stage_id=stage_id))
    return assigned_events, definitions


def _dominant_stage_track(events: list[EvolutionEvent]) -> str:
    counts = Counter(event.track_id for event in events)
    if not counts:
        return "docs_policy"
    weighted = {
        "skills": 1.45,
        "commands": 1.35,
        "workflows": 1.45,
        "hooks": 1.3,
        "plugin_surfaces": 1.2,
        "docs_policy": 0.35,
    }
    return max(counts, key=lambda track: (counts[track] * weighted.get(track, 1.0), counts[track], track))


def _temporal_stage_copy(index: int, track_id: str) -> tuple[str, str]:
    label_by_track = {
        "skills": "Skill Expansion",
        "commands": "Command Surface Expansion",
        "workflows": "Workflow / Delegation Expansion",
        "hooks": "Runtime / Hook Expansion",
        "plugin_surfaces": "Harness Surface Setup",
        "docs_policy": "Repository Policy Movement",
    }
    summary_by_track = {
        "skills": "Skill-related changes are the dominant harness signal in this time window.",
        "commands": "Command surfaces are the dominant harness signal in this time window.",
        "workflows": "Workflow and delegation changes dominate this time window.",
        "hooks": "Runtime and hook changes dominate this time window.",
        "plugin_surfaces": "Plugin and agent instruction surfaces dominate this time window.",
        "docs_policy": "Documentation, source, and policy movement dominate this time window.",
    }
    label = label_by_track.get(track_id, "Harness Change Phase")
    summary = summary_by_track.get(track_id, "Harness changes cluster in this time window.")
    return f"Phase {index} · {label}", summary


def _stages(
    events: list[EvolutionEvent], stage_definitions: dict[str, EvolutionStageDefinition]
) -> list[dict[str, Any]]:
    grouped: dict[str, list[EvolutionEvent]] = defaultdict(list)
    for event in events:
        grouped[event.stage_id].append(event)
    stages = []
    for stage_id, definition in stage_definitions.items():
        stage_events = grouped.get(stage_id, [])
        if not stage_events:
            continue
        track_counts = Counter(event.track_id for event in stage_events)
        dates = [_parse_date(event.date) for event in stage_events]
        parsed_dates = [date for date in dates if date is not None]
        stages.append(
            {
                "id": stage_id,
                "label": definition.label,
                "summary": definition.summary,
                "event_count": len(stage_events),
                "theme_count": len({event.track_id for event in stage_events}),
                "track_counts": dict(track_counts),
                "start_date": min(parsed_dates).isoformat() if parsed_dates else None,
                "end_date": max(parsed_dates).isoformat() if parsed_dates else None,
                "affected_paths": _top_values(event.path for event in stage_events),
                "representative_event_ids": [event.id for event in stage_events[:8]],
                "evidence_refs": _unique(ref for event in stage_events[:8] for ref in event.evidence_refs),
            }
        )
    return stages


def _commits(evolution_index: dict[str, Any], events: list[EvolutionEvent]) -> list[dict[str, Any]]:
    events_by_commit: dict[str, list[EvolutionEvent]] = defaultdict(list)
    for event in events:
        if event.commit_sha:
            events_by_commit[event.commit_sha].append(event)
    commits = []
    for raw_event in evolution_index.get("events", []):
        if not isinstance(raw_event, dict):
            continue
        commit = _string_or_none(raw_event.get("commit"))
        if not commit:
            continue
        commit_events = events_by_commit.get(commit, [])
        commits.append(
            {
                "commit_sha": commit,
                "date": _string_or_none(raw_event.get("date")),
                "subject": str(raw_event.get("subject") or ""),
                "event_count": len(commit_events),
                "track_counts": dict(Counter(event.track_id for event in commit_events)),
                "event_ids": [event.id for event in commit_events],
            }
        )
    return commits


def _event_response(event: EvolutionEvent, path_lookup: dict[str, Any]) -> dict[str, Any]:
    status = (event.status or "").upper()
    relations = list(path_lookup.get("relations", {}).values()) if isinstance(path_lookup.get("relations"), dict) else []
    introduced_relations = relations if status.startswith("A") else []
    affected_relations = relations if status.startswith(("M", "R", "C")) else []
    return {
        "id": event.id,
        "track_id": event.track_id,
        "track_label": TRACK_LABELS.get(event.track_id, event.track_id),
        "stage_id": event.stage_id,
        "event_type": event.event_type,
        "label": event.label,
        "summary": event.summary,
        "path": event.path,
        "commit_sha": event.commit_sha,
        "date": event.date,
        "status": event.status,
        "category": event.category,
        "snippet": event.snippet,
        "evidence_refs": list(event.evidence_refs),
        "impact": {
            "affected_operations": list(path_lookup.get("operations", {}).values()) if isinstance(path_lookup.get("operations"), dict) else [],
            "changed_entities": list(path_lookup.get("entities", {}).values()) if isinstance(path_lookup.get("entities"), dict) else [],
            "introduced_relations": introduced_relations,
            "affected_relations": affected_relations,
            "removed_relations": [],
        },
    }


def _event_bucket_id(event: EvolutionEvent, granularity: str) -> str | None:
    parsed = _parse_date(event.date)
    if parsed is None:
        return None
    return _bucket_key(parsed, granularity)


def _page(items: list[Any], *, page: int, limit: int) -> dict[str, Any]:
    normalized_limit = max(1, min(int(limit or 50), 200))
    normalized_page = max(1, int(page or 1))
    start = (normalized_page - 1) * normalized_limit
    end = start + normalized_limit
    return {
        "page": normalized_page,
        "limit": normalized_limit,
        "total": len(items),
        "items": items[start:end],
    }


def _commit_snippet(
    repo_path: Path,
    commit_sha: str | None,
    path: str,
    status: str | None,
    cache: dict[tuple[str, str, str], str | None],
    warnings: list[str],
) -> str | None:
    if not commit_sha:
        return None
    revision = f"{commit_sha}^" if (status or "").upper().startswith("D") else commit_sha
    key = (revision, path, status or "")
    if key in cache:
        return cache[key]
    command = ["git", "-C", str(repo_path), "show", f"{revision}:{path}"]
    try:
        result = subprocess.run(command, check=True, text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        if len(warnings) < 25:
            warnings.append(f"git show snippet unavailable for {commit_sha}:{path}: {exc}")
        cache[key] = None
        return None
    lines = result.stdout.splitlines()[:8]
    cache[key] = "\n".join(f"{index}: {line}" for index, line in enumerate(lines, start=1))
    return cache[key]


def _artifact_reuse_blocker(repo_path: Path, evolution_index: dict[str, Any]) -> str | None:
    coverage = evolution_index.get("coverage")
    if not isinstance(coverage, dict):
        return "missing coverage metadata"
    if coverage.get("history_truncated") is True:
        return "marked as truncated"
    analyzed_count = _int_or_none(coverage.get("analyzed_commit_count"))
    total_count = _git_commit_count(repo_path)
    if analyzed_count is not None and total_count is not None and analyzed_count < total_count:
        return f"incomplete ({analyzed_count} of {total_count} commits)"
    return None


def _coverage_response(
    repo_path: Path,
    evolution_index: dict[str, Any],
    source: str,
    artifact_reason: str | None,
) -> dict[str, Any]:
    raw_coverage = evolution_index.get("coverage")
    coverage: dict[str, Any] = raw_coverage if isinstance(raw_coverage, dict) else {}
    total_count = _git_commit_count(repo_path)
    analyzed_count = _int_or_none(coverage.get("analyzed_commit_count"))
    if analyzed_count is None:
        analyzed_count = len([event for event in evolution_index.get("events", []) if isinstance(event, dict)])
    return {
        "source": source,
        "artifact_used": source == "artifact",
        "artifact_reason": artifact_reason,
        "analyzed_commit_count": analyzed_count,
        "total_commit_count": total_count,
        "history_truncated": bool(coverage.get("history_truncated", False)),
        "history_limit": _int_or_none(coverage.get("history_limit")),
        "oldest_commit": _string_or_none(coverage.get("oldest_commit")),
        "newest_commit": _string_or_none(coverage.get("newest_commit")),
    }


def _git_commit_count(repo_path: Path) -> int | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-list", "--count", "HEAD"],
            check=True,
            text=True,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    text = result.stdout.strip()
    return int(text) if text.isdecimal() else None


def _path_evidence_ids(path_lookup: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for collection_name in ("entities", "relations"):
        collection = path_lookup.get(collection_name)
        if isinstance(collection, dict):
            for item in collection.values():
                if isinstance(item, dict):
                    values.extend(_strings(item.get("evidence_ids")))
    return _unique(values)


def _track_for_event(event_type: str, category: str | None, path: str, summary: str) -> str:
    text = " ".join([event_type, category or "", path, summary]).lower()
    if "skill" in text:
        return "skills"
    if "command" in text:
        return "commands"
    if "workflow" in text or "phase" in text:
        return "workflows"
    if "hook" in text:
        return "hooks"
    if "plugin" in text or "agent" in text or "claude.md" in text or "agents.md" in text or "gemini.md" in text:
        return "plugin_surfaces"
    return "docs_policy"


def _stage_for_event(track_id: str, event_type: str, path: str, summary: str) -> str:
    text = " ".join([track_id, event_type, path, summary]).lower()
    if "state" in text or "persist" in text or "config" in text:
        return "state_persistence"
    if track_id == "plugin_surfaces":
        return "initial_surfaces"
    if track_id in {"skills", "commands"}:
        return "skill_expansion"
    if track_id == "hooks":
        return "runtime_hooks"
    if track_id == "workflows" or "delegate" in text or "subagent" in text or "worker" in text:
        return "delegation"
    return "repository"


def _granularity(events: list[EvolutionEvent]) -> str:
    dates = [_parse_date(event.date) for event in events]
    parsed_dates = [date for date in dates if date is not None]
    if len(parsed_dates) < 2:
        return "day"
    span_days = (max(parsed_dates) - min(parsed_dates)).days
    if span_days <= 60:
        return "day"
    if span_days <= 365:
        return "week"
    return "month"


def _time_range(events: list[EvolutionEvent]) -> dict[str, str | None]:
    dates = [_parse_date(event.date) for event in events]
    parsed_dates = [date for date in dates if date is not None]
    if not parsed_dates:
        return {"start": None, "end": None}
    return {"start": min(parsed_dates).isoformat(), "end": max(parsed_dates).isoformat()}


def _bucket_key(date: datetime, granularity: str) -> str:
    if granularity == "month":
        return date.strftime("%Y-%m")
    if granularity == "week":
        year, week, _day = date.isocalendar()
        return f"{year}-W{week:02d}"
    return date.strftime("%Y-%m-%d")


def _bucket_label(key: str, granularity: str) -> str:
    if granularity == "week":
        return key.replace("-W", " week ")
    return key


def _bucket_start(key: str, granularity: str) -> str:
    if granularity == "month":
        return f"{key}-01"
    if granularity == "week":
        year_text, week_text = key.split("-W", 1)
        return datetime.fromisocalendar(int(year_text), int(week_text), 1).date().isoformat()
    return key


def _bucket_end(key: str, granularity: str) -> str:
    start = datetime.fromisoformat(_bucket_start(key, granularity))
    if granularity == "month":
        next_month = datetime(start.year + int(start.month == 12), 1 if start.month == 12 else start.month + 1, 1)
        return (next_month - timedelta(days=1)).date().isoformat()
    if granularity == "week":
        return (start + timedelta(days=6)).date().isoformat()
    return key


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _event_sort_key(event: EvolutionEvent) -> tuple[str, str, str]:
    return (event.date or "", event.commit_sha or "", event.path)


def _humanize_event(event_type: str) -> str:
    return event_type.replace("_", " ").title()


def _top_values(values: Any) -> list[str]:
    return [value for value, _count in Counter(str(value) for value in values if value).most_common(10)]


def _unique(values: Any) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        text = str(value)
        if not text or text in seen:
            continue
        seen.add(text)
        output.append(text)
    return output


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str) and item]


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _float(value: object) -> float:
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return float(value)
    return 0.0
