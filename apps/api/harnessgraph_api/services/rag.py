from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from qdrant_client import QdrantClient

from apps.api.harnessgraph_api.schemas.qdrant import SemanticSearchHit
from apps.api.harnessgraph_api.schemas.rag import (
    GraphRagPath,
    GraphRagPathEdge,
    GraphRagPathNode,
    SemanticMapFacet,
    SemanticMapPath,
    SemanticMapResponse,
    SemanticMapSample,
)
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError
from harnessgraph.qdrant_index import (
    QdrantCollectionMissingError,
    QdrantUnavailableError,
    collection_name_for_repo,
    search_semantic,
)

GRAPH_RAG_RELATIONSHIPS = (
    "SUPPORTED_BY",
    "EXTRACTED_FROM",
    "REGISTERS",
    "ACTIVATES",
    "INJECTS_CONTEXT",
    "IMPLEMENTS",
    "LAUNCHES",
    "SPAWNS",
    "USES_PROMPT_TEMPLATE",
    "READS_STATE",
    "WRITES_STATE",
)


def semantic_map(
    *,
    client: QdrantClient,
    repo_id: str,
    collection_prefix: str,
    limit: int = 5000,
) -> SemanticMapResponse:
    collection_name = collection_name_for_repo(repo_id, prefix=collection_prefix)
    warnings: list[str] = []
    try:
        collection = client.get_collection(collection_name)
        points = _scroll_payloads(client, collection_name, limit=limit)
    except Exception as exc:
        raise QdrantUnavailableError(f"Qdrant semantic map failed: {exc}") from exc

    point_count = _int_value(getattr(collection, "points_count", None)) or len(points)
    embedding_dimension = _embedding_dimension(collection)
    if len(points) >= limit and point_count > limit:
        warnings.append(f"Semantic map sampled {limit} of {point_count} indexed chunks.")

    entity_counts: Counter[str] = Counter()
    chunk_counts: Counter[str] = Counter()
    path_counts: Counter[str] = Counter()
    signal_counts: Counter[str] = Counter()
    path_entity_counts: dict[str, Counter[str]] = defaultdict(Counter)
    path_chunk_counts: dict[str, Counter[str]] = defaultdict(Counter)
    path_headings: dict[str, Counter[str]] = defaultdict(Counter)
    samples: list[SemanticMapSample] = []

    for payload in points:
        path = _string_value(payload.get("path")) or "unknown"
        entity_type = _string_value(payload.get("entity_type")) or "unknown"
        chunk_type = _string_value(payload.get("chunk_type")) or "unknown"
        heading_path = _heading_path(payload.get("heading_path"))
        score = _int_value(payload.get("harness_signal_score")) or 0
        bucket = _signal_bucket(score)

        entity_counts[entity_type] += 1
        chunk_counts[chunk_type] += 1
        path_counts[path] += 1
        signal_counts[bucket] += 1
        path_entity_counts[path][entity_type] += 1
        path_chunk_counts[path][chunk_type] += 1
        if heading_path:
            path_headings[path][" / ".join(heading_path)] += 1
        if len(samples) < 12 and score >= 60:
            samples.append(
                SemanticMapSample(
                    path=path,
                    line_start=_int_value(payload.get("line_start")) or 0,
                    line_end=_int_value(payload.get("line_end")) or 0,
                    entity_type=entity_type,
                    chunk_type=chunk_type,
                    heading_path=heading_path,
                    evidence_id=_string_value(payload.get("evidence_id")),
                    harness_signal_score=score,
                    text_preview=_string_value(payload.get("text_preview")),
                )
            )

    paths = [
        SemanticMapPath(
            path=path,
            count=count,
            entity_types=dict(path_entity_counts[path].most_common(6)),
            chunk_types=dict(path_chunk_counts[path].most_common(6)),
            top_heading_paths=[heading for heading, _ in path_headings[path].most_common(4)],
        )
        for path, count in path_counts.most_common(30)
    ]
    return SemanticMapResponse(
        repo_id=repo_id,
        collection_name=collection_name,
        point_count=point_count,
        embedding_dimension=embedding_dimension,
        facets={
            "entity_type": _facets(entity_counts),
            "chunk_type": _facets(chunk_counts),
            "harness_signal": _facets(signal_counts),
        },
        paths=paths,
        samples=samples,
        warnings=warnings,
    )


def retrieve_graph_rag(
    *,
    qdrant_client: QdrantClient,
    embedding_provider: EmbeddingProvider,
    neo4j_client: GraphClient,
    repo_id: str,
    query: str,
    collection_prefix: str,
    semantic_mode: str,
    limit: int,
    entity_type: str | None,
    chunk_type: str | None,
    path_limit: int,
) -> tuple[list[SemanticSearchHit], list[GraphRagPath], list[str]]:
    errors: list[str] = []
    semantic_hits: list[SemanticSearchHit] = []
    try:
        semantic_results = search_semantic(
            client=qdrant_client,
            embedding_provider=embedding_provider,
            repo_id=repo_id,
            query=query,
            mode="hybrid" if semantic_mode == "hybrid" else "dense",
            limit=limit,
            entity_type=entity_type,
            chunk_type=chunk_type,
            collection_prefix=collection_prefix,
        )
        semantic_hits = [_semantic_hit_from_payload(result.score, result.payload) for result in semantic_results]
    except QdrantCollectionMissingError as exc:
        errors.append(f"semantic_index_missing:{exc.collection_name}")
    except QdrantUnavailableError as exc:
        errors.append(str(exc))

    graph_paths: list[GraphRagPath] = []
    if semantic_hits:
        try:
            graph_paths = _graph_paths_for_semantic_hits(
                client=neo4j_client,
                repo_id=repo_id,
                semantic_hits=semantic_hits,
                limit=path_limit,
            )
        except Neo4jUnavailableError as exc:
            errors.append(str(exc))
    return semantic_hits, graph_paths, errors


def _graph_paths_for_semantic_hits(
    *,
    client: GraphClient,
    repo_id: str,
    semantic_hits: list[SemanticSearchHit],
    limit: int,
) -> list[GraphRagPath]:
    requested_limit = max(1, min(limit, 100))
    paths: list[GraphRagPath] = []
    seen: set[str] = set()
    # Expand in semantic order. A single broad Cypher query can return paths in
    # planner/storage order and bury the best semantic hit under noisy neighbors.
    seed_window = min(len(semantic_hits), max(8, min(requested_limit, 16)))
    for hit in semantic_hits[:seed_window]:
        remaining = requested_limit - len(paths)
        if remaining <= 0:
            break
        evidence_ids = [hit.evidence_id] if hit.evidence_id else []
        entity_ids = [hit.entity_id] if hit.entity_id else []
        path_ranges = (
            [{"path": hit.path, "line_start": hit.line_start, "line_end": hit.line_end}] if hit.path and hit.line_start > 0 else []
        )
        if not evidence_ids and not entity_ids and not path_ranges:
            continue
        for path in graph_rag_paths(
            client=client,
            repo_id=repo_id,
            evidence_ids=evidence_ids,
            entity_ids=entity_ids,
            path_ranges=path_ranges,
            limit=min(5, remaining),
        ):
            if path.id in seen:
                continue
            seen.add(path.id)
            paths.append(path)
            if len(paths) >= requested_limit:
                return paths
    return paths


def graph_rag_paths(
    *,
    client: GraphClient,
    repo_id: str,
    evidence_ids: list[str],
    entity_ids: list[str],
    path_ranges: list[dict[str, Any]] | None = None,
    limit: int,
) -> list[GraphRagPath]:
    anchors = path_ranges or []
    if not evidence_ids and not entity_ids and not anchors:
        return []
    requested_limit = max(1, min(limit, 100))
    # Neo4j returns paths in storage/planner order, not semantic-hit order. Fetch
    # a wider candidate window and rank paths locally against semantic seeds so
    # the UI does not show unrelated graph context first.
    query_limit = min(max(requested_limit * 8, requested_limit), 500)
    try:
        rows = client.run(
            """
/* harnessgraph:graph_rag_paths */
MATCH (seed:HarnessGraphNode {repo_id: $repo_id})
WHERE seed.evidence_id IN $evidence_ids
  OR seed.id IN $entity_ids
  OR any(anchor IN $anchors
    WHERE seed.path = anchor.path
      AND seed.line_start IS NOT NULL
      AND anchor.line_start IS NOT NULL
      AND toInteger(seed.line_start) <= coalesce(anchor.line_end, anchor.line_start)
      AND coalesce(toInteger(seed.line_end), toInteger(seed.line_start)) >= anchor.line_start
  )
CALL (seed) {
  MATCH p = (seed)-[:SUPPORTED_BY|EXTRACTED_FROM|REGISTERS|ACTIVATES|INJECTS_CONTEXT|IMPLEMENTS|LAUNCHES|SPAWNS|USES_PROMPT_TEMPLATE|READS_STATE|WRITES_STATE*0..3]-(ctx:HarnessGraphNode)
  WHERE all(rel IN relationships(p) WHERE rel.repo_id IS NULL OR rel.repo_id = $repo_id)
  RETURN p
  LIMIT $path_limit
}
RETURN
  seed.id AS seed_id,
  [node IN nodes(p) |
    {id: node.id, type: node.type, label: node.label, evidence_id: node.evidence_id,
     path: node.path, line_start: node.line_start, line_end: node.line_end, data_json: node.data_json}] AS nodes,
  [rel IN relationships(p) |
    {id: rel.id, source: startNode(rel).id, target: endNode(rel).id, type: type(rel),
     evidence_id: rel.evidence_id, data_json: rel.data_json}] AS edges
LIMIT $path_limit
""".strip(),
            repo_id=repo_id,
            evidence_ids=evidence_ids,
            entity_ids=entity_ids,
            anchors=anchors,
            path_limit=query_limit,
        )
    except Exception as exc:
        raise Neo4jUnavailableError(f"Neo4j GraphRAG path expansion failed: {exc}") from exc
    return _paths_from_rows(rows, evidence_ids=evidence_ids, entity_ids=entity_ids, anchors=anchors)[:requested_limit]


def _scroll_payloads(client: QdrantClient, collection_name: str, *, limit: int) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    offset: Any = None
    while len(payloads) < limit:
        points, offset = client.scroll(
            collection_name=collection_name,
            limit=min(256, limit - len(payloads)),
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        payloads.extend(dict(point.payload or {}) for point in points)
        if offset is None or not points:
            break
    return payloads


def _semantic_hit_from_payload(score: float, payload: dict[str, Any]) -> SemanticSearchHit:
    evidence_id = _string_value(payload.get("evidence_id"))
    line_start = _int_value(payload.get("line_start")) or 0
    line_end = _int_value(payload.get("line_end")) or 0
    return SemanticSearchHit(
        score=score,
        repo_id=str(payload.get("repo_id")),
        run_id=_string_value(payload.get("run_id")),
        commit_sha=_string_value(payload.get("commit_sha")),
        path=str(payload.get("path")),
        line_start=line_start,
        line_end=line_end,
        heading_path=_heading_path(payload.get("heading_path")),
        entity_type=str(payload.get("entity_type")),
        entity_id=str(payload.get("entity_id")),
        entity_name=_string_value(payload.get("entity_name")),
        chunk_type=str(payload.get("chunk_type")),
        chunk_hash=str(payload.get("chunk_hash")),
        text_hash=str(payload.get("text_hash")),
        evidence_id=evidence_id,
        evidence_ids=[evidence_id] if evidence_id else [],
        source_path=_string_value(payload.get("path")),
        line_range=(line_start, line_end),
        rank_reason=_semantic_rank_reason(payload),
        text_preview=_string_value(payload.get("text_preview")),
        payload=dict(payload),
    )


def _semantic_rank_reason(payload: dict[str, Any]) -> str:
    reason = payload.get("score_reason")
    if isinstance(reason, dict):
        parts = []
        for key in ("dense_score", "lexical_hits", "phrase_bonus", "harness_signal_bonus"):
            if key in reason:
                parts.append(f"{key.replace('_', ' ')}={reason[key]}")
        if parts:
            return ", ".join(parts)
    return "Semantic vector/hybrid score from Qdrant payload."


def _paths_from_rows(
    rows: list[dict[str, Any]],
    *,
    evidence_ids: list[str],
    entity_ids: list[str],
    anchors: list[dict[str, Any]],
) -> list[GraphRagPath]:
    paths: list[GraphRagPath] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        seed_id = str(row.get("seed_id") or "")
        nodes = [_path_node(value) for value in row.get("nodes") or [] if isinstance(value, dict)]
        edges = [_path_edge(value) for value in row.get("edges") or [] if isinstance(value, dict)]
        if not nodes:
            continue
        path_id = ":".join([seed_id, *[edge.id for edge in edges]]) or f"path-{index}"
        if path_id in seen:
            continue
        seen.add(path_id)
        path_evidence_ids = _unique(
            [
                *[node.evidence_id for node in nodes if node.evidence_id],
                *[edge.evidence_id for edge in edges if edge.evidence_id],
            ]
        )
        paths.append(
            GraphRagPath(
                id=path_id,
                seed_id=seed_id,
                nodes=nodes,
                edges=edges,
                evidence_ids=path_evidence_ids,
                explanation=_path_explanation(nodes, edges),
            )
        )
    return sorted(
        paths,
        key=lambda path: (
            _path_extraction_only_bucket(path),
            -_path_semantic_relation_score(path),
            _path_seed_priority(path, evidence_ids=evidence_ids, entity_ids=entity_ids, anchors=anchors),
            1 if not path.edges else 0,
            -len(path.edges),
            path.explanation,
        ),
    )


_STRUCTURAL_EVIDENCE_EDGE_TYPES = {"SUPPORTED_BY", "EXTRACTED_FROM"}
_SEMANTIC_RELATION_WEIGHTS = {
    "ACTIVATES": 5,
    "IMPLEMENTS": 5,
    "SPAWNS": 5,
    "READS_STATE": 4,
    "WRITES_STATE": 4,
    "LAUNCHES": 4,
    "INJECTS_CONTEXT": 3,
    "REGISTERS": 3,
    "USES_PROMPT_TEMPLATE": 2,
}


def _path_extraction_only_bucket(path: GraphRagPath) -> int:
    if not path.edges:
        return 2
    edge_types = {edge.type for edge in path.edges}
    return 1 if edge_types and edge_types <= _STRUCTURAL_EVIDENCE_EDGE_TYPES else 0


def _path_semantic_relation_score(path: GraphRagPath) -> int:
    return sum(_SEMANTIC_RELATION_WEIGHTS.get(edge.type, 0) for edge in path.edges)


def _path_seed_priority(
    path: GraphRagPath,
    *,
    evidence_ids: list[str],
    entity_ids: list[str],
    anchors: list[dict[str, Any]],
) -> int:
    best = 100_000
    evidence_rank = {evidence_id: index for index, evidence_id in enumerate(evidence_ids)}
    entity_rank = {entity_id: index for index, entity_id in enumerate(entity_ids)}
    for node in path.nodes:
        if node.evidence_id in evidence_rank:
            best = min(best, evidence_rank[node.evidence_id])
        if node.id in entity_rank:
            best = min(best, entity_rank[node.id])
        for index, anchor in enumerate(anchors):
            if _node_overlaps_anchor(node, anchor):
                best = min(best, index)
    return best


def _node_overlaps_anchor(node: GraphRagPathNode, anchor: dict[str, Any]) -> bool:
    if node.path != anchor.get("path"):
        return False
    anchor_start = _int_value(anchor.get("line_start"))
    if anchor_start is None or node.line_start is None:
        return False
    anchor_end = _int_value(anchor.get("line_end")) or anchor_start
    node_end = node.line_end or node.line_start
    return node.line_start <= anchor_end and node_end >= anchor_start


def _path_node(value: dict[str, Any]) -> GraphRagPathNode:
    data = _data_json(value.get("data_json"))
    return GraphRagPathNode(
        id=str(value.get("id") or ""),
        type=str(value.get("type") or "Node"),
        label=str(value.get("label") or value.get("id") or "Node"),
        evidence_id=_string_value(value.get("evidence_id")) or _string_value(data.get("evidence_id")),
        path=_string_value(value.get("path")) or _string_value(data.get("path")),
        line_start=_int_value(value.get("line_start")) or _int_value(data.get("line_start")),
        line_end=_int_value(value.get("line_end")) or _int_value(data.get("line_end")),
        data=data,
    )


def _path_edge(value: dict[str, Any]) -> GraphRagPathEdge:
    data = _data_json(value.get("data_json"))
    return GraphRagPathEdge(
        id=str(value.get("id") or ""),
        source=str(value.get("source") or ""),
        target=str(value.get("target") or ""),
        type=str(value.get("type") or "RELATED_TO"),
        evidence_id=_string_value(value.get("evidence_id")) or _string_value(data.get("evidence_id")),
        confidence=_float_value(value.get("confidence")) or _float_value(data.get("confidence")),
        data=data,
    )


def _path_explanation(nodes: list[GraphRagPathNode], edges: list[GraphRagPathEdge]) -> str:
    if not edges:
        node = nodes[0]
        return f"Seed evidence resolves to {node.type} `{node.label}`."
    node_labels = {node.id: f"{node.type} `{node.label}`" for node in nodes}
    parts = []
    for edge in edges[:4]:
        source = node_labels.get(edge.source, edge.source)
        target = node_labels.get(edge.target, edge.target)
        parts.append(f"{source} {edge.type.lower().replace('_', ' ')} {target}")
    return "; ".join(parts)


def _data_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _embedding_dimension(collection: Any) -> int | None:
    vectors = getattr(getattr(collection, "config", None), "params", None)
    vectors = getattr(vectors, "vectors", None)
    size = getattr(vectors, "size", None)
    return size if isinstance(size, int) else None


def _facets(counter: Counter[str], limit: int = 20) -> list[SemanticMapFacet]:
    return [SemanticMapFacet(value=value, count=count) for value, count in counter.most_common(limit)]


def _signal_bucket(score: int) -> str:
    if score >= 80:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


def _heading_path(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str)]


def _unique(values: list[str | None]) -> list[str]:
    return list(dict.fromkeys([value for value in values if value]))


def _string_value(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _int_value(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _float_value(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None
