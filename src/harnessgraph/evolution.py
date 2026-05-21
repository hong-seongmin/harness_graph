from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from harnessgraph.analysis_policy import policy_value
from harnessgraph.file_index import classify_path


def mine_git_history(repo_path: Path, *, max_count: int | None = None) -> dict[str, Any]:
    root = repo_path.expanduser().resolve()
    if max_count is None:
        configured_limit = policy_value("evolution.default_max_commits")
        max_count = int(configured_limit) if isinstance(configured_limit, int) and configured_limit > 0 else None
    command = [
        "git",
        "-C",
        str(root),
        "log",
        "--date=iso-strict",
        "--pretty=format:commit%x1f%H%x1f%ad%x1f%s",
        "--name-status",
    ]
    if max_count is not None:
        command.insert(4, f"--max-count={max_count}")
    try:
        result = subprocess.run(command, check=True, text=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        return {
            "schema_version": 1,
            "events": [],
            "warnings": [f"git history unavailable: {exc}"],
            "coverage": _coverage([], max_count),
        }
    events = _parse_git_log(result.stdout)

    return {
        "schema_version": 1,
        "events": events,
        "warnings": [],
        "coverage": _coverage(events, max_count),
    }


def render_evolution_timeline(evolution_index: dict[str, Any], repo_id: str) -> str:
    lines = [
        f"# Evolution Timeline: {repo_id}",
        "",
        "Generated from local git history. No LLMs were used.",
        "",
    ]

    warnings = evolution_index.get("warnings", [])
    if warnings:
        lines.extend(["## Warnings", ""])
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")
    coverage = evolution_index.get("coverage")
    if isinstance(coverage, dict):
        lines.extend(
            [
                "## Coverage",
                "",
                f"- analyzed commits: {coverage.get('analyzed_commit_count', 0)}",
                f"- history truncated: {coverage.get('history_truncated', False)}",
                f"- history limit: {coverage.get('history_limit')}",
                "",
            ]
        )

    events = evolution_index.get("events", [])
    lines.extend(["## Commits", ""])
    if not events:
        lines.append("_No git history events were available._")
        return "\n".join(lines).rstrip() + "\n"

    for event in events:
        lines.extend(
            [
                f"### {event.get('commit', '')[:12]}",
                "",
                f"- date: {event.get('date', '')}",
                f"- subject: {event.get('subject', '')}",
                f"- changed files: {len(event.get('changes', []))}",
                "",
            ]
        )
        for change in event.get("changes", []):
            lines.append(
                f"  - `{change.get('event_type', 'change')}` `{change.get('status', '')}` `{change.get('path', '')}`"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _parse_git_log(output: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in output.splitlines():
        line = raw_line.rstrip("\n")
        if not line:
            continue
        if line.startswith("commit\x1f"):
            parts = line.split("\x1f", 3)
            if len(parts) != 4:
                continue
            current = {
                "commit": parts[1],
                "date": parts[2],
                "subject": parts[3],
                "changes": [],
            }
            events.append(current)
            continue
        if current is None:
            continue
        status_parts = line.split("\t")
        if len(status_parts) >= 2:
            path = status_parts[-1]
            category = classify_path(path)
            current["changes"].append(
                {
                    "status": status_parts[0],
                    "path": path,
                    "category": category,
                    "event_type": _change_event_type(status_parts[0], path, category, str(current.get("subject", ""))),
                }
            )

    return events


def _coverage(events: list[dict[str, Any]], max_count: int | None) -> dict[str, Any]:
    return {
        "analyzed_commit_count": len(events),
        "oldest_commit": events[-1].get("commit") if events else None,
        "newest_commit": events[0].get("commit") if events else None,
        "history_truncated": max_count is not None and len(events) >= max_count,
        "history_limit": max_count,
    }


def _change_event_type(status: str, path: str, category: str, subject: str) -> str:
    normalized_status = status.upper()
    action = "added" if normalized_status.startswith("A") else "modified" if normalized_status.startswith(("M", "R", "C")) else "changed"
    path_text = path.lower()
    subject_text = subject.lower()
    if category == "skills":
        return f"skill_{action}"
    if category == "commands":
        return f"command_{action}"
    if category == "hooks":
        return f"hook_{action}"
    if category in {"plugin_metadata", "agents"}:
        return f"plugin_surface_{action}"
    if "workflow" in path_text or "workflow" in subject_text or "phase" in subject_text:
        return f"workflow_{action}"
    if category in {"readme", "docs", "changelog_or_release_notes"}:
        return "docs_changed"
    return f"{category}_{action}" if category else f"file_{action}"
