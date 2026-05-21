#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PRESET_API_BASE_URL="${HARNESSGRAPH_API_BASE_URL:-}"
PRESET_DATABASE_URL="${HARNESSGRAPH_DATABASE_URL:-}"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/dev_ports.sh"
hg_load_dev_env

API_PORT="${HARNESSGRAPH_API_PORT:-${API_PORT:-8010}}"
POSTGRES_PORT="${HARNESSGRAPH_POSTGRES_PORT:-55432}"

export HARNESSGRAPH_API_BASE_URL="${PRESET_API_BASE_URL:-${HARNESSGRAPH_API_BASE_URL:-http://127.0.0.1:${API_PORT}}}"
export HARNESSGRAPH_DATABASE_URL="${PRESET_DATABASE_URL:-${DATABASE_URL:-postgresql+asyncpg://harnessgraph:harnessgraph@localhost:${POSTGRES_PORT}/harnessgraph}}"

if ! curl -fsS "${HARNESSGRAPH_API_BASE_URL%/}/health" >/dev/null 2>&1; then
  if curl -fsS "http://127.0.0.1:8010/health" >/dev/null 2>&1; then
    export HARNESSGRAPH_API_BASE_URL="http://127.0.0.1:8010"
  fi
fi

uv run --extra api python - <<'PY'
from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from harnessgraph.db import AnalysisRun, Artifact, Report, Repo, create_engine, create_sessionmaker

API_BASE_URL = os.environ["HARNESSGRAPH_API_BASE_URL"].rstrip("/")
DATABASE_URL = os.environ["HARNESSGRAPH_DATABASE_URL"]


def get_json(path: str) -> dict[str, Any]:
    url = f"{API_BASE_URL}{path}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"cannot reach {url}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{url} did not return JSON: {exc}") from exc


def fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "unknown time"
    return value.isoformat()


def readiness_next_action(readiness: dict[str, Any]) -> str:
    analysis = readiness.get("analysis", {})
    search_modes = readiness.get("search_modes", {})
    qdrant = readiness.get("qdrant", {})
    neo4j = readiness.get("neo4j", {})
    analysis_status = analysis.get("status")
    if analysis_status in {"queued", "running"}:
        return f"wait for analysis run {analysis.get('run_id') or '(unknown run)'}"
    if analysis_status != "succeeded":
        return "run make demo-analyze or start analysis from the web UI"
    if not search_modes.get("semantic", {}).get("enabled"):
        if qdrant.get("status") == "unavailable":
            return f"fix Qdrant: {qdrant.get('detail') or 'unavailable'}"
        return "build the Qdrant semantic index"
    if not search_modes.get("graph", {}).get("enabled"):
        if neo4j.get("status") == "unavailable":
            return f"fix Neo4j: {neo4j.get('detail') or 'unavailable'}"
        return "import the Neo4j graph"
    return "ready for semantic, graph, and GraphRAG search"


def readiness_line(readiness: dict[str, Any]) -> str:
    modes = readiness.get("search_modes", {})
    available_modes = sorted(
        mode for mode, state in modes.items() if isinstance(state, dict) and state.get("enabled")
    )
    return ", ".join(available_modes) if available_modes else "none"


async def read_metadata() -> None:
    health = get_json("/health")
    dependencies = get_json("/api/health/dependencies")

    engine = create_engine(DATABASE_URL)
    try:
        sessionmaker = create_sessionmaker(engine)
        async with sessionmaker() as session:
            repos = list((await session.scalars(select(Repo).order_by(Repo.repo_id))).all())
            runs = list((await session.scalars(select(AnalysisRun).order_by(AnalysisRun.updated_at.desc()))).all())
            latest_by_repo: dict[str, AnalysisRun] = {}
            for run in runs:
                if run.repo_id and run.repo_id not in latest_by_repo:
                    latest_by_repo[run.repo_id] = run

            artifact_rows = await session.execute(select(Artifact.repo_id, func.count()).group_by(Artifact.repo_id))
            artifacts_by_repo = {repo_id or "(global)": int(count) for repo_id, count in artifact_rows}
            artifact_total = int(await session.scalar(select(func.count()).select_from(Artifact)) or 0)
            report_total = int(await session.scalar(select(func.count()).select_from(Report)) or 0)
    except Exception as exc:
        raise RuntimeError(f"database metadata query failed for {DATABASE_URL}: {exc}") from exc
    finally:
        await engine.dispose()

    print("harnessGraph demo status")
    print(f"api: {health.get('status', 'unknown')} ({API_BASE_URL})")
    print("dependencies:")
    for name in ("postgres", "qdrant", "neo4j", "embedding_provider", "llm_provider", "report_agent", "worker"):
        dependency = dependencies.get("dependencies", {}).get(name, {})
        status = dependency.get("status", "unknown")
        detail = dependency.get("detail")
        suffix = f" - {detail}" if detail else ""
        print(f"  {name}: {status}{suffix}")

    print("registered repos:")
    if not repos:
        print("  none")
    for repo in repos:
        latest = latest_by_repo.get(repo.repo_id)
        if latest is None:
            latest_text = "none"
        else:
            latest_text = f"{latest.status} ({latest.run_id}, {fmt_dt(latest.updated_at)})"
        print(f"  - {repo.repo_id}")
        print(f"      path: {repo.local_path}")
        print(f"      read_only: {repo.read_only}")
        print(f"      latest run: {latest_text}")
        print(f"      artifacts: {artifacts_by_repo.get(repo.repo_id, 0)}")
        try:
            readiness = get_json(f"/api/repos/{repo.repo_id}/readiness")
        except RuntimeError as exc:
            print(f"      readiness: unavailable ({exc})")
        else:
            print(
                "      readiness: "
                f"analysis={readiness.get('analysis', {}).get('status', 'unknown')}, "
                f"qdrant={readiness.get('qdrant', {}).get('status', 'unknown')}, "
                f"neo4j={readiness.get('neo4j', {}).get('status', 'unknown')}"
            )
            print(f"      search modes: {readiness_line(readiness)}")
            print(f"      next action: {readiness_next_action(readiness)}")

    print("totals:")
    print(f"  artifacts: {artifact_total}")
    print(f"  reports: {report_total}")


try:
    asyncio.run(read_metadata())
except RuntimeError as exc:
    print(f"demo-status error: {exc}", file=sys.stderr)
    raise SystemExit(1)
PY
