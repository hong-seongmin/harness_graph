from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.services.artifacts import read_artifact_content
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Artifact, Evidence, Repo, utc_now
from harnessgraph.operation_index import build_operation_index

MAX_EVIDENCE_SNIPPET_LINES = 80


@dataclass(frozen=True)
class EvidenceLookup:
    repo: Repo
    evidence: Evidence
    source: str


def read_evidence_snippet(repo: Repo, evidence: Evidence) -> str | None:
    root = Path(repo.local_path).expanduser().resolve()
    candidate = (root / evidence.source_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    try:
        lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if not lines:
        return ""
    start = max(1, evidence.start_line or 1)
    end = min(len(lines), evidence.end_line or start, start + MAX_EVIDENCE_SNIPPET_LINES - 1)
    if start > len(lines):
        return ""
    return "\n".join(f"{line_number}: {lines[line_number - 1]}" for line_number in range(start, end + 1))


async def resolve_operation_evidence(
    session: AsyncSession,
    store: ArtifactStore,
    evidence_id: str,
) -> EvidenceLookup | None:
    """Resolve operation-map evidence generated before DB evidence rows existed.

    Analysis runs now persist operation evidence, but older artifacts and live fallback
    operation maps may expose deterministic evidence ids that are not present in the
    relational evidence table. This resolver keeps displayed evidence links useful
    without writing to target repositories.
    """

    from_artifact = await _resolve_operation_evidence_from_artifacts(session, store, evidence_id)
    if from_artifact is not None:
        return from_artifact
    return await _resolve_operation_evidence_from_repos(session, evidence_id)


async def _resolve_operation_evidence_from_artifacts(
    session: AsyncSession,
    store: ArtifactStore,
    evidence_id: str,
) -> EvidenceLookup | None:
    result = await session.execute(
        select(Artifact)
        .where(Artifact.kind == "operation-index")
        .order_by(desc(Artifact.created_at))
        .limit(50)
    )
    for artifact in result.scalars():
        content = read_artifact_content(store, artifact)
        if not isinstance(content, dict):
            continue
        subject = _find_operation_evidence_subject(content, evidence_id)
        if subject is None or artifact.repo_id is None:
            continue
        repo = await session.get(Repo, artifact.repo_id)
        if repo is None:
            continue
        return EvidenceLookup(
            repo=repo,
            evidence=_subject_to_evidence(repo.repo_id, evidence_id, subject, artifact.artifact_id),
            source="operation-artifact",
        )
    return None


async def _resolve_operation_evidence_from_repos(session: AsyncSession, evidence_id: str) -> EvidenceLookup | None:
    result = await session.execute(select(Repo).order_by(Repo.repo_id))
    for repo in result.scalars():
        repo_path = Path(repo.local_path).expanduser()
        if not repo_path.exists():
            continue
        operation_index = build_operation_index(repo.repo_id, repo_path)
        subject = _find_operation_evidence_subject(operation_index, evidence_id)
        if subject is None:
            continue
        return EvidenceLookup(
            repo=repo,
            evidence=_subject_to_evidence(repo.repo_id, evidence_id, subject, None),
            source="operation-live-fallback",
        )
    return None


def _find_operation_evidence_subject(operation_index: dict[str, Any], evidence_id: str) -> dict[str, Any] | None:
    for collection_name in ("nodes", "edges"):
        collection = operation_index.get(collection_name)
        if not isinstance(collection, list):
            continue
        for subject in collection:
            if isinstance(subject, dict) and subject.get("evidence_id") == evidence_id:
                return subject
    for operation in operation_index.get("operations", []):
        if not isinstance(operation, dict):
            continue
        for nested_name in (
            "entry_surfaces",
            "capabilities",
            "runtime_handlers",
            "delegated_agents",
            "prompt_templates",
            "state_stores",
            "evidence_nodes",
            "trace_edges",
        ):
            nested_collection = operation.get(nested_name)
            if not isinstance(nested_collection, list):
                continue
            for subject in nested_collection:
                if isinstance(subject, dict) and subject.get("evidence_id") == evidence_id:
                    return subject
    return None


def _subject_to_evidence(repo_id: str, evidence_id: str, subject: dict[str, Any], artifact_id: str | None) -> Evidence:
    raw_metadata = subject.get("metadata")
    metadata: dict[str, Any] = raw_metadata if isinstance(raw_metadata, dict) else {}
    return Evidence(
        evidence_id=evidence_id,
        repo_id=repo_id,
        artifact_id=artifact_id,
        source_path=str(subject.get("path") or ""),
        start_line=_int_or_none(subject.get("line_start")),
        end_line=_int_or_none(subject.get("line_end")),
        commit_hash=subject.get("commit_sha") if isinstance(subject.get("commit_sha"), str) else None,
        evidence_kind=str(subject.get("type") or "operation"),
        metadata_json={
            "operation_subject_id": subject.get("id"),
            "operation_label": subject.get("label") or subject.get("target_label"),
            "detector_id": subject.get("detector_id") or metadata.get("detector_id"),
            "resolved_from": "operation_map",
        },
        created_at=utc_now(),
    )


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None
