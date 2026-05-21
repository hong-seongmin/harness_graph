from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.schemas.system import DependencyHealthResponse
from apps.api.harnessgraph_api.services.derived_artifacts import artifact_ids, load_json_artifact
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import AnalysisEvent, AnalysisRun, Evidence, Repo, utc_now

READINESS_ITEMS: tuple[tuple[str, str], ...] = (
    ("file_index", "Files"),
    ("entity_index", "Entities"),
    ("operation_projection", "Operations"),
    ("graph_projection_index", "Graph"),
    ("document_chunks", "Search chunks"),
    ("report_index", "Reports"),
)

TRACK_LABELS = {
    "skills": "skills",
    "commands": "commands",
    "workflows": "workflows",
    "hooks": "hooks",
    "plugin_surfaces": "plugin surfaces",
    "docs_policy": "docs/policy",
    "source": "source",
    "tests": "tests",
}


async def build_dashboard_summary(
    session: AsyncSession,
    store: ArtifactStore,
    dependency_health: DependencyHealthResponse,
) -> dict[str, Any]:
    repos = await _list_repos(session)
    runs = await _list_recent_runs(session)
    evidence_counts = await _evidence_counts(session)
    repo_by_id = {repo.repo_id: repo for repo in repos}
    latest_analysis_by_repo = _latest_runs_by_repo(runs, kind="analysis")
    latest_report_by_repo = _latest_runs_by_repo(runs, kind="report")

    repo_insights = [
        await _repo_insight(
            session,
            store,
            repo,
            latest_analysis_by_repo.get(repo.repo_id),
            latest_report_by_repo.get(repo.repo_id),
            evidence_counts.get(repo.repo_id, 0),
        )
        for repo in repos
    ]
    dependency_issues = _dependency_issues(dependency_health)
    attention_items = _attention_items(repo_insights, runs, dependency_issues)
    recent_activity = await _recent_activity_items(session, runs, repo_by_id, limit=8)
    latest_activity_at = max((run.updated_at for run in runs), default=None)

    return {
        "schema_version": 1,
        "generated_at": utc_now(),
        "summary": {
            "repo_count": len(repos),
            "active_run_count": len([run for run in runs if run.status in {"queued", "running"}]),
            "failed_run_count": len([run for run in runs if run.status == "failed"]),
            "ready_repo_count": len(
                [repo for repo in repo_insights if repo["latest_analysis_status"] == "succeeded" and repo["operation_count"] > 0]
            ),
            "attention_count": len(attention_items),
            "latest_activity_at": latest_activity_at,
        },
        "dependency_issues": dependency_issues,
        "attention_items": attention_items[:6],
        "repos": repo_insights,
        "recent_activity": recent_activity,
        "diagnostics": {
            "recent_run_count": len(runs),
            "dependency_status": dependency_health.status,
        },
    }


async def _list_repos(session: AsyncSession) -> list[Repo]:
    result = await session.scalars(select(Repo).order_by(Repo.display_name, Repo.repo_id))
    return list(result)


async def _list_recent_runs(session: AsyncSession) -> list[AnalysisRun]:
    result = await session.scalars(select(AnalysisRun).order_by(desc(AnalysisRun.updated_at)).limit(100))
    return list(result)


async def _evidence_counts(session: AsyncSession) -> dict[str, int]:
    result = await session.execute(select(Evidence.repo_id, func.count(Evidence.evidence_id)).group_by(Evidence.repo_id))
    return {str(repo_id): int(count) for repo_id, count in result.all()}


def _latest_runs_by_repo(runs: list[AnalysisRun], *, kind: str) -> dict[str, AnalysisRun]:
    latest: dict[str, AnalysisRun] = {}
    for run in runs:
        if run.kind != kind or not run.repo_id:
            continue
        current = latest.get(run.repo_id)
        if current is None or run.updated_at > current.updated_at:
            latest[run.repo_id] = run
    return latest


async def _repo_insight(
    session: AsyncSession,
    store: ArtifactStore,
    repo: Repo,
    analysis_run: AnalysisRun | None,
    report_run: AnalysisRun | None,
    evidence_count: int,
) -> dict[str, Any]:
    ids = artifact_ids(analysis_run)
    warnings: list[str] = []
    operation_projection = await load_json_artifact(
        session,
        store,
        ids.get("operation_projection"),
        warnings,
        "operation_projection",
    )
    evolution_index = await load_json_artifact(
        session,
        store,
        ids.get("evolution_index"),
        warnings,
        "evolution_index",
    )
    operations = operation_projection.get("operations", []) if isinstance(operation_projection, dict) else []
    operation_count = len([item for item in operations if isinstance(item, dict)])
    completeness = Counter(str(item.get("completeness") or "incomplete") for item in operations if isinstance(item, dict))
    artifact_keys = set(ids)
    readiness = [{"key": key, "label": label, "ready": key in artifact_keys} for key, label in READINESS_ITEMS]
    return {
        "repo_id": repo.repo_id,
        "display_name": repo.display_name,
        "local_path": repo.local_path,
        "read_only": repo.read_only,
        "latest_analysis_run_id": analysis_run.run_id if analysis_run is not None else None,
        "latest_analysis_status": analysis_run.status if analysis_run is not None else None,
        "latest_analysis_at": analysis_run.updated_at if analysis_run is not None else None,
        "freshness_label": _freshness_label(analysis_run.updated_at if analysis_run is not None else None),
        "operation_count": operation_count,
        "complete_operation_count": completeness.get("complete", 0),
        "partial_operation_count": completeness.get("partial", 0),
        "incomplete_operation_count": sum(count for key, count in completeness.items() if key not in {"complete", "partial"}),
        "evidence_count": evidence_count,
        "artifact_count": len(artifact_keys),
        "readiness": readiness,
        "latest_change": _latest_change(evolution_index),
        "primary_href": f"/repos/{repo.repo_id}",
        "_has_report": report_run is not None,
    }


def _dependency_issues(dependency_health: DependencyHealthResponse) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for name, dependency in dependency_health.dependencies.items():
        if dependency.status == "ok":
            continue
        issues.append(
            {
                "id": f"dependency:{name}",
                "name": name,
                "status": dependency.status,
                "severity": "critical" if dependency.status == "unavailable" else "warning",
                "detail": dependency.detail,
            }
        )
    return issues


def _attention_items(
    repo_insights: list[dict[str, Any]],
    runs: list[AnalysisRun],
    dependency_issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for run in runs:
        if run.status not in {"failed", "queued", "running"}:
            continue
        label = _run_target_label(run, {})
        severity = "critical" if run.status == "failed" else "info"
        items.append(
            {
                "id": f"run:{run.run_id}",
                "severity": severity,
                "title": f"{label} {run.status}",
                "detail": _run_detail(run, None),
                "cta_label": "Open run target",
                "href": _run_href(run),
                "repo_id": run.repo_id,
                "run_id": run.run_id,
            }
        )
    for issue in dependency_issues:
        items.append(
            {
                "id": issue["id"],
                "severity": issue["severity"],
                "title": f"{issue['name']} is {issue['status']}",
                "detail": issue.get("detail") or "Dependency needs attention.",
                "cta_label": "Open diagnostics",
                "href": "/dashboard#diagnostics",
                "repo_id": None,
                "run_id": None,
            }
        )
    for repo in repo_insights:
        repo_id = str(repo["repo_id"])
        if repo["latest_analysis_status"] is None:
            items.append(_repo_attention(repo, "critical", "No analysis run", "Run analysis before using this repo.", "Analyze repo"))
            continue
        if repo["operation_count"] == 0:
            items.append(
                _repo_attention(
                    repo,
                    "warning",
                    "Operation map missing",
                    "No operation projection artifact is available for this repo.",
                    "Open repo",
                )
            )
        elif repo["incomplete_operation_count"]:
            items.append(
                _repo_attention(
                    repo,
                    "warning",
                    f"{repo['incomplete_operation_count']} incomplete operation flows",
                    "Some operation paths do not yet show entry, capability, runtime, and state/agent context.",
                    "Review operation map",
                )
            )
        if not repo.get("_has_report"):
            items.append(
                _repo_attention(
                    repo,
                    "info",
                    "No teardown report",
                    "Generate a repo teardown after analysis to capture evidence-backed architecture notes.",
                    "Generate report",
                )
            )
        if _is_stale(repo.get("latest_analysis_at")):
            items.append(
                _repo_attention(
                    repo,
                    "info",
                    "Analysis is stale",
                    f"Latest analysis for {repo_id} is {repo['freshness_label']}.",
                    "Refresh analysis",
                )
            )
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(items, key=lambda item: (severity_order.get(str(item["severity"]), 9), str(item["id"])))


def _repo_attention(
    repo: dict[str, Any],
    severity: str,
    title: str,
    detail: str,
    cta_label: str,
) -> dict[str, Any]:
    repo_id = str(repo["repo_id"])
    return {
        "id": f"repo:{repo_id}:{title.lower().replace(' ', '-')}",
        "severity": severity,
        "title": f"{repo['display_name']}: {title}",
        "detail": detail,
        "cta_label": cta_label,
        "href": f"/repos/{repo_id}",
        "repo_id": repo_id,
        "run_id": repo.get("latest_analysis_run_id"),
    }


async def _activity_item(session: AsyncSession, run: AnalysisRun, repo_by_id: dict[str, Repo]) -> dict[str, Any]:
    repo_ids = _run_repo_ids(run)
    target_label = _run_target_label(run, repo_by_id)
    label = _run_label(run, target_label)
    duration_seconds = await _run_duration_seconds(session, run)
    return {
        "id": f"run:{run.run_id}",
        "kind": run.kind,
        "status": run.status,
        "label": label,
        "detail": _run_detail(run, duration_seconds),
        "target_label": target_label,
        "href": _run_href(run),
        "repo_ids": repo_ids,
        "run_id": run.run_id,
        "artifact_count": len(artifact_ids(run)),
        "duration_seconds": duration_seconds,
        "updated_at": run.updated_at,
    }


async def _recent_activity_items(
    session: AsyncSession,
    runs: list[AnalysisRun],
    repo_by_id: dict[str, Repo],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for run in runs:
        signature = _activity_signature(run)
        if signature in seen:
            continue
        seen.add(signature)
        items.append(await _activity_item(session, run, repo_by_id))
        if len(items) >= limit:
            break
    return items


def _activity_signature(run: AnalysisRun) -> tuple[str, ...]:
    repo_ids = tuple(_run_repo_ids(run))
    if run.kind == "ask":
        return (run.kind, *repo_ids, _metadata_string(run, "question") or run.run_id)
    if run.kind in {"report", "comparison_report"}:
        return (run.kind, *repo_ids, _metadata_string(run, "report_type") or "report")
    return (run.kind, *repo_ids)


def _run_label(run: AnalysisRun, target_label: str) -> str:
    if run.kind == "analysis":
        return f"Analyzed {target_label}"
    if run.kind == "report":
        report_type = _metadata_string(run, "report_type") or "report"
        return f"Generated {report_type.replace('_', ' ')} for {target_label}"
    if run.kind == "comparison_report":
        return f"Compared {target_label}"
    if run.kind == "ask":
        question = _metadata_string(run, "question")
        return f"Asked: {question}" if question else f"Asked about {target_label}"
    return f"{run.kind.replace('_', ' ').title()} for {target_label}"


def _run_detail(run: AnalysisRun, duration_seconds: int | None) -> str:
    artifacts = len(artifact_ids(run))
    detail_parts = [f"{artifacts} artifact{'s' if artifacts != 1 else ''}"]
    if duration_seconds is not None:
        detail_parts.append(_humanize_duration(duration_seconds))
    else:
        detail_parts.append("duration unavailable")
    latest_error = _metadata_string(run, "error")
    if latest_error:
        detail_parts.append(_safe_error_summary(latest_error))
    return " · ".join(detail_parts)


def _safe_error_summary(error: str) -> str:
    normalized = " ".join(error.split())
    if not normalized:
        return "Run failed; inspect run events for details."
    lowered = normalized.lower()
    if "structuredharnessreport" in lowered or "failed to parse structured output" in lowered:
        return "Report generation returned unsupported structured sections; retry with the current quality gate."
    if "openai_api_key" in normalized or "openai api key" in lowered:
        return "OpenAI API key is missing or unavailable."
    if "connection refused" in lowered or "connect call failed" in lowered:
        return "A required local dependency was unavailable during this run."
    if "timeout" in lowered:
        return "The run timed out while waiting for a dependency."
    max_length = 180
    return normalized if len(normalized) <= max_length else normalized[: max_length - 1].rstrip() + "..."


async def _run_duration_seconds(session: AsyncSession, run: AnalysisRun) -> int | None:
    result = await session.execute(
        select(func.min(AnalysisEvent.created_at), func.max(AnalysisEvent.created_at)).where(AnalysisEvent.run_id == run.run_id)
    )
    started, finished = result.one()
    if started is not None and finished is not None:
        return max(0, int((finished - started).total_seconds()))
    if run.status in {"queued", "running"}:
        return None
    fallback = max(0, int((run.updated_at - run.created_at).total_seconds()))
    return fallback if fallback <= 30 * 60 else None


def _humanize_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{round(seconds / 60)}m"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h"
    return f"{round(seconds / 86400)}d"


def _run_href(run: AnalysisRun) -> str:
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    report_id = metadata.get("report_id")
    if isinstance(report_id, str) and report_id:
        return f"/reports/{report_id}"
    if run.repo_id:
        return f"/repos/{run.repo_id}"
    repo_ids = _run_repo_ids(run)
    if repo_ids:
        return f"/compare?repos={','.join(repo_ids)}"
    return "/dashboard"


def _run_target_label(run: AnalysisRun, repo_by_id: dict[str, Repo]) -> str:
    repo_ids = _run_repo_ids(run)
    if not repo_ids:
        return "workspace"
    labels = [repo_by_id[repo_id].display_name if repo_id in repo_by_id else repo_id for repo_id in repo_ids]
    return " vs ".join(labels) if len(labels) > 1 else labels[0]


def _run_repo_ids(run: AnalysisRun) -> list[str]:
    if run.repo_id:
        return [run.repo_id]
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    repo_ids = metadata.get("repo_ids")
    if isinstance(repo_ids, list):
        return [str(value) for value in repo_ids if isinstance(value, str)]
    return []


def _metadata_string(run: AnalysisRun, key: str) -> str | None:
    metadata = run.metadata_json if isinstance(run.metadata_json, dict) else {}
    value = metadata.get(key)
    return str(value) if isinstance(value, str) and value else None


def _latest_change(evolution_index: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(evolution_index, dict):
        return None
    events = [event for event in evolution_index.get("events", []) if isinstance(event, dict)]
    if not events:
        return None
    newest = max(events, key=lambda event: _parse_datetime(event.get("date")) or datetime.min.replace(tzinfo=UTC))
    changes = [change for change in newest.get("changes", []) if isinstance(change, dict)]
    categories = Counter(str(change.get("category") or "source") for change in changes)
    dominant = categories.most_common(1)[0][0] if categories else None
    changed_at = _parse_datetime(newest.get("date"))
    subject = str(newest.get("subject") or "Repository changed")
    detail = f"{len(changes)} changed file{'s' if len(changes) != 1 else ''}"
    if dominant:
        detail = f"{detail} · mostly {TRACK_LABELS.get(dominant, dominant.replace('_', ' '))}"
    return {
        "label": subject,
        "detail": detail,
        "track_id": dominant,
        "changed_at": changed_at,
    }


def _freshness_label(updated_at: datetime | None) -> str:
    if updated_at is None:
        return "Not analyzed"
    now = utc_now()
    updated_at = _ensure_aware(updated_at)
    delta = now - updated_at
    days = delta.days
    if days >= 1:
        return f"{days}d ago"
    hours = int(delta.total_seconds() // 3600)
    if hours >= 1:
        return f"{hours}h ago"
    minutes = max(0, int(delta.total_seconds() // 60))
    return f"{minutes}m ago"


def _is_stale(updated_at: Any) -> bool:
    if not isinstance(updated_at, datetime):
        return False
    return (utc_now() - _ensure_aware(updated_at)).days >= 7


def _ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
