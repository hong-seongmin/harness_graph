from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Artifact, CanonicalEntity, Evidence, Repo
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.file_index import build_file_index
from harnessgraph.neo4j_graph import GraphClient, get_repo_graph, get_repo_timeline
from harnessgraph.qdrant_index import QdrantUnavailableError, collection_name_for_repo, search_semantic

MAX_TOOL_TEXT_CHARS = 12_000
MAX_SNIPPET_LINES = 80
FORBIDDEN_CYPHER = re.compile(r"\b(CREATE|MERGE|SET|DELETE|DETACH|DROP|REMOVE|LOAD|CALL\s+dbms)\b", re.IGNORECASE)
SECRET_VALUE_PATTERN = re.compile(r"(?i)(api[_-]?key|token|secret|password)(\s*[:=]\s*)(['\"]?)[^'\"\s,}]+")


@dataclass(frozen=True)
class ReportToolContext:
    sessionmaker: async_sessionmaker
    artifact_store: ArtifactStore
    qdrant_client: QdrantClient | None = None
    embedding_provider: EmbeddingProvider | None = None
    qdrant_collection_prefix: str = "harnessgraph"
    neo4j_client: GraphClient | None = None


class ReportToolbox:
    def __init__(self, context: ReportToolContext) -> None:
        self.context = context

    async def list_repo_files(self, repo_id: str, limit: int = 200) -> dict[str, Any]:
        repo = await self._repo(repo_id)
        file_index = build_file_index(repo.repo_id, Path(repo.local_path))
        files = file_index.get("files", [])[: max(1, min(limit, 500))]
        return {
            "repo_id": repo_id,
            "file_count": file_index.get("file_count", 0),
            "category_counts": file_index.get("category_counts", {}),
            "files": [
                {
                    "path": file.get("path"),
                    "category": file.get("category"),
                    "extension": file.get("extension"),
                    "is_markdown": file.get("is_markdown"),
                    "is_source": file.get("is_source"),
                    "is_config": file.get("is_config"),
                }
                for file in files
            ],
        }

    async def read_artifact(self, artifact_id: str) -> dict[str, Any]:
        artifact = await self._artifact(artifact_id)
        if artifact.media_type == "application/json":
            content = self.context.artifact_store.read_json(artifact.relative_path)
            text = json.dumps(content, indent=2, sort_keys=True)
        else:
            text = self.context.artifact_store.read_text(artifact.relative_path)
        return {
            "artifact_id": artifact.artifact_id,
            "kind": artifact.kind,
            "media_type": artifact.media_type,
            "repo_id": artifact.repo_id,
            "run_id": artifact.run_id,
            "content": _bounded_text(redact_secrets(text)),
            "truncated": len(text) > MAX_TOOL_TEXT_CHARS,
        }

    async def search_qdrant(self, repo_id: str, query: str, limit: int = 5, mode: str = "hybrid") -> dict[str, Any]:
        if self.context.qdrant_client is None or self.context.embedding_provider is None:
            return {"repo_id": repo_id, "query": query, "hits": [], "error": "Qdrant service is not configured."}
        try:
            hits = search_semantic(
                client=self.context.qdrant_client,
                embedding_provider=self.context.embedding_provider,
                repo_id=repo_id,
                query=query,
                mode="hybrid" if mode == "hybrid" else "dense",
                limit=max(1, min(limit, 20)),
                collection_prefix=self.context.qdrant_collection_prefix,
            )
        except QdrantUnavailableError as exc:
            return {"repo_id": repo_id, "query": query, "hits": [], "error": str(exc)}
        return {
            "repo_id": repo_id,
            "query": query,
            "collection_name": collection_name_for_repo(repo_id, prefix=self.context.qdrant_collection_prefix),
            "hits": [{"score": hit.score, "payload": _redact_payload(hit.payload)} for hit in hits],
        }

    async def run_cypher(self, cypher: str, parameters: dict[str, Any] | None = None, limit: int = 50) -> dict[str, Any]:
        if self.context.neo4j_client is None:
            return {"rows": [], "error": "Neo4j service is not configured."}
        stripped = cypher.strip()
        if not stripped.lower().startswith(("match", "with", "return")) or FORBIDDEN_CYPHER.search(stripped):
            return {"rows": [], "error": "Only bounded read-only Cypher is allowed."}
        stripped = stripped.rstrip(";")
        bounded = f"{stripped}\nLIMIT {max(1, min(limit, 100))}" if " limit " not in stripped.lower() else stripped
        rows = self.context.neo4j_client.run(bounded, **(parameters or {}))
        return {"rows": rows[: max(1, min(limit, 100))]}

    async def get_entity_neighbors(self, repo_id: str) -> dict[str, Any]:
        if self.context.neo4j_client is None:
            return {"nodes": [], "edges": [], "error": "Neo4j service is not configured."}
        graph = get_repo_graph(self.context.neo4j_client, repo_id)
        return graph.to_dict()

    async def get_change_events(self, repo_id: str) -> dict[str, Any]:
        if self.context.neo4j_client is not None:
            return get_repo_timeline(self.context.neo4j_client, repo_id).to_dict()
        latest = await self._latest_artifact(repo_id, "evolution-index")
        if latest is None:
            return {"nodes": [], "edges": [], "events": []}
        content = self.context.artifact_store.read_json(latest.relative_path)
        return {"events": content.get("events", [])[:50], "warnings": content.get("warnings", [])}

    async def get_evidence_snippet(self, evidence_id: str) -> dict[str, Any]:
        async with self.context.sessionmaker() as session:
            evidence = await session.get(Evidence, evidence_id)
            if evidence is None:
                return {"evidence_id": evidence_id, "error": "Evidence not found."}
            repo = await session.get(Repo, evidence.repo_id)
            if repo is None:
                return {"evidence_id": evidence_id, "error": "Repository not found."}
        snippet = _read_repo_snippet(Path(repo.local_path), evidence.source_path, evidence.start_line, evidence.end_line)
        return {
            "evidence_id": evidence.evidence_id,
            "repo_id": evidence.repo_id,
            "path": evidence.source_path,
            "line_start": evidence.start_line,
            "line_end": evidence.end_line,
            "commit_hash": evidence.commit_hash,
            "evidence_kind": evidence.evidence_kind,
            "snippet": redact_secrets(snippet),
        }

    async def find_unique_entities(self, repo_a: str, repo_b: str, entity_type: str, limit: int = 20) -> dict[str, Any]:
        """Return canonical entities that appear in repo_a but not repo_b by normalized display name."""
        a_entities = await self._canonical_entities(repo_a, entity_type)
        b_entities = await self._canonical_entities(repo_b, entity_type)
        b_names = {_entity_match_key(entity) for entity in b_entities}
        unique = [entity for entity in a_entities if _entity_match_key(entity) not in b_names]
        return {
            "repo_a": repo_a,
            "repo_b": repo_b,
            "entity_type": entity_type,
            "match_basis": "normalized display_name",
            "total_unique": len(unique),
            "entities": [_entity_payload(entity) for entity in unique[: max(1, min(limit, 50))]],
        }

    async def find_similar_entity_pairs(self, repo_a: str, repo_b: str, entity_type: str, limit: int = 20) -> dict[str, Any]:
        """Return likely corresponding canonical entity pairs across two repos."""
        a_entities = await self._canonical_entities(repo_a, entity_type)
        b_entities = await self._canonical_entities(repo_b, entity_type)
        pairs: list[dict[str, Any]] = []
        used_b: set[str] = set()
        for a_entity in a_entities:
            ranked = sorted(
                (
                    (_entity_similarity(a_entity, b_entity), b_entity)
                    for b_entity in b_entities
                    if b_entity.entity_uid not in used_b
                ),
                key=lambda item: item[0],
                reverse=True,
            )
            if not ranked or ranked[0][0] <= 0:
                continue
            score, b_entity = ranked[0]
            used_b.add(b_entity.entity_uid)
            pairs.append(
                {
                    "score": round(score, 3),
                    "repo_a_entity": _entity_payload(a_entity),
                    "repo_b_entity": _entity_payload(b_entity),
                    "surface_changed": _surface_dir(a_entity.primary_path) != _surface_dir(b_entity.primary_path),
                }
            )
            if len(pairs) >= max(1, min(limit, 50)):
                break
        return {"repo_a": repo_a, "repo_b": repo_b, "entity_type": entity_type, "pairs": pairs}

    async def compare_entity_pair(self, entity_a_uid: str, entity_b_uid: str) -> dict[str, Any]:
        """Compare two canonical entities and return bounded source/evidence differences."""
        async with self.context.sessionmaker() as session:
            entity_a = await session.get(CanonicalEntity, entity_a_uid)
            entity_b = await session.get(CanonicalEntity, entity_b_uid)
        if entity_a is None or entity_b is None:
            return {"error": "One or both canonical entities were not found.", "entity_a_uid": entity_a_uid, "entity_b_uid": entity_b_uid}
        return {
            "entity_a": _entity_payload(entity_a),
            "entity_b": _entity_payload(entity_b),
            "same_entity_type": entity_a.entity_type == entity_b.entity_type,
            "same_surface_dir": _surface_dir(entity_a.primary_path) == _surface_dir(entity_b.primary_path),
            "surface_a": _surface_dir(entity_a.primary_path),
            "surface_b": _surface_dir(entity_b.primary_path),
            "evidence_ids": [value for value in (entity_a.evidence_id, entity_b.evidence_id) if value],
        }

    async def count_distribution(self, repo_id: str, entity_type: str, group_by: str = "surface_dir") -> dict[str, Any]:
        """Count canonical entities by a comparison-relevant property."""
        entities = await self._canonical_entities(repo_id, entity_type)
        counts: dict[str, int] = {}
        for entity in entities:
            key = _distribution_key(entity, group_by)
            counts[key] = counts.get(key, 0) + 1
        return {
            "repo_id": repo_id,
            "entity_type": entity_type,
            "group_by": group_by,
            "total": len(entities),
            "distribution": [
                {"key": key, "count": count}
                for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:50]
            ],
        }

    async def write_report_artifact(self, report_type: str, markdown: str, repo_id: str | None = None, run_id: str | None = None) -> dict[str, Any]:
        stored = self.context.artifact_store.write_markdown(f"deepagents-{report_type}", markdown, repo_id=repo_id, run_id=run_id)
        async with self.context.sessionmaker() as session:
            artifact = Artifact(
                artifact_id=stored.artifact_id,
                kind=stored.kind,
                media_type=stored.media_type,
                relative_path=stored.relative_path,
                sha256=stored.sha256,
                size_bytes=stored.size_bytes,
                repo_id=repo_id,
                run_id=run_id,
            )
            session.add(artifact)
            await session.commit()
        return {"artifact_id": stored.artifact_id, "kind": stored.kind, "sha256": stored.sha256}

    async def _repo(self, repo_id: str) -> Repo:
        async with self.context.sessionmaker() as session:
            repo = await session.get(Repo, repo_id)
            if repo is None:
                raise ValueError(f"Repository not found: {repo_id}")
            return repo

    async def _artifact(self, artifact_id: str) -> Artifact:
        async with self.context.sessionmaker() as session:
            artifact = await session.get(Artifact, artifact_id)
            if artifact is None:
                raise ValueError(f"Artifact not found: {artifact_id}")
            return artifact

    async def _latest_artifact(self, repo_id: str, kind: str) -> Artifact | None:
        async with self.context.sessionmaker() as session:
            result = await session.scalars(
                select(Artifact).where(Artifact.repo_id == repo_id, Artifact.kind == kind).order_by(Artifact.created_at.desc()).limit(1)
            )
            return result.first()

    async def _canonical_entities(self, repo_id: str, entity_type: str) -> list[CanonicalEntity]:
        async with self.context.sessionmaker() as session:
            result = await session.scalars(
                select(CanonicalEntity)
                .where(CanonicalEntity.repo_id == repo_id, CanonicalEntity.entity_type == entity_type)
                .order_by(CanonicalEntity.display_name, CanonicalEntity.primary_path)
            )
            return list(result)


def make_deepagents_tools(toolbox: ReportToolbox) -> list[Any]:
    async def list_repo_files(repo_id: str, limit: int = 200) -> dict[str, Any]:
        """List classified repository files with bounded metadata only."""
        return await toolbox.list_repo_files(repo_id, limit)

    async def read_artifact(artifact_id: str) -> dict[str, Any]:
        """Read a bounded artifact preview by artifact id."""
        return await toolbox.read_artifact(artifact_id)

    async def search_qdrant(repo_id: str, query: str, limit: int = 5, mode: str = "hybrid") -> dict[str, Any]:
        """Search Qdrant and return evidence-oriented chunk payloads."""
        return await toolbox.search_qdrant(repo_id, query, limit, mode)

    async def run_cypher(cypher: str, parameters: dict[str, Any] | None = None, limit: int = 50) -> dict[str, Any]:
        """Run bounded read-only Cypher against the harness graph."""
        return await toolbox.run_cypher(cypher, parameters, limit)

    async def get_entity_neighbors(repo_id: str) -> dict[str, Any]:
        """Return frontend-friendly graph neighbors for a repository."""
        return await toolbox.get_entity_neighbors(repo_id)

    async def get_change_events(repo_id: str) -> dict[str, Any]:
        """Return evidence-backed git change events for a repository."""
        return await toolbox.get_change_events(repo_id)

    async def get_evidence_snippet(evidence_id: str) -> dict[str, Any]:
        """Return a bounded source snippet for an evidence record."""
        return await toolbox.get_evidence_snippet(evidence_id)

    async def find_unique_entities(repo_a: str, repo_b: str, entity_type: str, limit: int = 20) -> dict[str, Any]:
        """Find canonical entities present in repo_a but not repo_b by normalized name."""
        return await toolbox.find_unique_entities(repo_a, repo_b, entity_type, limit)

    async def find_similar_entity_pairs(repo_a: str, repo_b: str, entity_type: str, limit: int = 20) -> dict[str, Any]:
        """Find likely corresponding entity pairs across two repos for comparison claims."""
        return await toolbox.find_similar_entity_pairs(repo_a, repo_b, entity_type, limit)

    async def compare_entity_pair(entity_a_uid: str, entity_b_uid: str) -> dict[str, Any]:
        """Compare two canonical entities by source surface, evidence, and entity metadata."""
        return await toolbox.compare_entity_pair(entity_a_uid, entity_b_uid)

    async def count_distribution(repo_id: str, entity_type: str, group_by: str = "surface_dir") -> dict[str, Any]:
        """Count canonical entities by surface_dir, evidence_kind, or entity_type."""
        return await toolbox.count_distribution(repo_id, entity_type, group_by)

    async def write_report_artifact(report_type: str, markdown: str, repo_id: str | None = None, run_id: str | None = None) -> dict[str, Any]:
        """Write a report artifact outside target repositories."""
        return await toolbox.write_report_artifact(report_type, markdown, repo_id, run_id)

    return [
        list_repo_files,
        read_artifact,
        search_qdrant,
        run_cypher,
        get_entity_neighbors,
        get_change_events,
        get_evidence_snippet,
        find_unique_entities,
        find_similar_entity_pairs,
        compare_entity_pair,
        count_distribution,
        write_report_artifact,
    ]


def _read_repo_snippet(repo_path: Path, relative_path: str, start_line: int | None, end_line: int | None) -> str:
    root = repo_path.expanduser().resolve()
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return ""
    lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, start_line or 1)
    end = min(len(lines), end_line or start, start + MAX_SNIPPET_LINES - 1)
    snippet = "\n".join(f"{line_number}: {lines[line_number - 1]}" for line_number in range(start, end + 1))
    return _bounded_text(snippet)


def _bounded_text(value: str) -> str:
    if len(value) <= MAX_TOOL_TEXT_CHARS:
        return value
    return value[:MAX_TOOL_TEXT_CHARS] + "\n...[truncated]"


def redact_secrets(value: str) -> str:
    return SECRET_VALUE_PATTERN.sub(r"\1\2\3[REDACTED]", value)


def _redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    redacted = dict(payload)
    for key in ("text_preview", "snippet", "content"):
        if isinstance(redacted.get(key), str):
            redacted[key] = redact_secrets(str(redacted[key]))
    return redacted


def _entity_payload(entity: CanonicalEntity) -> dict[str, Any]:
    return {
        "entity_uid": entity.entity_uid,
        "repo_id": entity.repo_id,
        "entity_type": entity.entity_type,
        "display_name": entity.display_name,
        "primary_path": entity.primary_path,
        "line_start": entity.line_start,
        "line_end": entity.line_end,
        "evidence_id": entity.evidence_id,
        "commit_hash": entity.commit_hash,
        "surface_dir": _surface_dir(entity.primary_path),
    }


def _entity_match_key(entity: CanonicalEntity) -> str:
    return _normalize_entity_name(entity.display_name)


def _normalize_entity_name(value: str | None) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()
    return " ".join(normalized.split())


def _entity_similarity(entity_a: CanonicalEntity, entity_b: CanonicalEntity) -> float:
    a_key = _entity_match_key(entity_a)
    b_key = _entity_match_key(entity_b)
    if not a_key or not b_key:
        return 0.0
    if a_key == b_key:
        return 1.0
    a_tokens = set(a_key.split())
    b_tokens = set(b_key.split())
    overlap = len(a_tokens & b_tokens)
    union = len(a_tokens | b_tokens)
    token_score = overlap / union if union else 0.0
    surface_bonus = 0.15 if _surface_dir(entity_a.primary_path) == _surface_dir(entity_b.primary_path) else 0.0
    return min(0.95, token_score + surface_bonus)


def _surface_dir(path: str | None) -> str:
    if not path:
        return "unknown"
    parts = [part for part in path.split("/") if part]
    if not parts:
        return "root"
    if parts[0].startswith(".") and len(parts) > 1:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _distribution_key(entity: CanonicalEntity, group_by: str) -> str:
    if group_by == "entity_type":
        return entity.entity_type
    if group_by == "evidence_kind":
        value = entity.data_json.get("evidence_kind") if isinstance(entity.data_json, dict) else None
        return str(value or "unknown")
    return _surface_dir(entity.primary_path)
