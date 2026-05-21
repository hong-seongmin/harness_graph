from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.harnessgraph_api.dependencies import get_artifact_store, get_session
from apps.api.harnessgraph_api.schemas.evidence import EvidenceResponse
from apps.api.harnessgraph_api.services.evidence import EvidenceLookup, read_evidence_snippet, resolve_operation_evidence
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Evidence, Repo

router = APIRouter(prefix="/api/evidence", tags=["evidence"])


@router.get("/{evidence_id}", response_model=EvidenceResponse)
async def read_evidence(
    evidence_id: str,
    session: AsyncSession = Depends(get_session),
    store: ArtifactStore = Depends(get_artifact_store),
) -> EvidenceResponse:
    evidence = await session.get(Evidence, evidence_id)
    if evidence is None:
        lookup = await resolve_operation_evidence(session, store, evidence_id)
        if lookup is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found.")
    else:
        repo = await session.get(Repo, evidence.repo_id)
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
        lookup = EvidenceLookup(repo=repo, evidence=evidence, source="database")
    evidence = lookup.evidence
    repo = lookup.repo
    metadata = evidence.metadata_json or {}
    return EvidenceResponse(
        evidence_id=evidence.evidence_id,
        repo_id=evidence.repo_id,
        artifact_id=evidence.artifact_id,
        source_path=evidence.source_path,
        path=evidence.source_path,
        start_line=evidence.start_line,
        end_line=evidence.end_line,
        line_start=evidence.start_line,
        line_end=evidence.end_line,
        commit_hash=evidence.commit_hash,
        evidence_kind=evidence.evidence_kind,
        metadata_json={**metadata, "resolution_source": lookup.source},
        created_at=evidence.created_at,
        snippet=read_evidence_snippet(repo, evidence),
    )
