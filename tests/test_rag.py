from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.support.embeddings import DeterministicEmbeddingProvider

from apps.api.harnessgraph_api.services.rag import graph_rag_paths, retrieve_graph_rag, semantic_map
from harnessgraph.qdrant_index import create_qdrant_client, index_repo_chunks

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REPO = ROOT / "tests" / "fixtures" / "repos" / "fixture-oh-my-codex"


class FakeGraphClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.cypher: list[str] = []

    def run(self, cypher: str, **parameters: Any) -> list[dict[str, Any]]:
        self.cypher.append(cypher)
        self.calls.append(parameters)
        seed_id = (parameters.get("evidence_ids") or parameters.get("entity_ids") or ["seed"])[0]
        return [
            {
                "seed_id": seed_id,
                "nodes": [
                    {
                        "id": "cmd-review",
                        "type": "Command",
                        "label": "$review",
                        "evidence_id": seed_id,
                        "path": "commands/review.md",
                        "line_start": 1,
                        "line_end": 4,
                        "data_json": '{"harness_signal_score": 90}',
                    },
                    {
                        "id": "skill-review",
                        "type": "Skill",
                        "label": "Review",
                        "evidence_id": "skill-evidence",
                        "path": "skills/review/SKILL.md",
                        "line_start": 1,
                        "line_end": 12,
                        "data_json": "{}",
                    },
                ],
                "edges": [
                    {
                        "id": "cmd-review:ACTIVATES:skill-review",
                        "source": "cmd-review",
                        "target": "skill-review",
                        "type": "ACTIVATES",
                        "evidence_id": seed_id,
                        "confidence": 0.95,
                        "data_json": '{"detector_id":"test"}',
                    }
                ],
            }
        ]


def test_semantic_map_summarizes_qdrant_payloads(tmp_path: Path) -> None:
    client = create_qdrant_client(path=tmp_path / "qdrant")
    index_repo_chunks(
        client=client,
        embedding_provider=DeterministicEmbeddingProvider(dimension=32),
        repo_id="fixture-oh-my-codex",
        repo_path=FIXTURE_REPO,
    )

    atlas = semantic_map(
        client=client,
        repo_id="fixture-oh-my-codex",
        collection_prefix="harnessgraph",
    )

    assert atlas.point_count > 0
    assert atlas.embedding_dimension == 32
    assert atlas.facets["entity_type"]
    assert atlas.paths
    assert any(sample.evidence_id for sample in atlas.samples)


def test_graph_rag_retrieval_uses_semantic_hits_as_graph_seeds(tmp_path: Path) -> None:
    qdrant_client = create_qdrant_client(path=tmp_path / "qdrant-rag")
    embedding_provider = DeterministicEmbeddingProvider(dimension=32)
    index_repo_chunks(
        client=qdrant_client,
        embedding_provider=embedding_provider,
        repo_id="fixture-oh-my-codex",
        repo_path=FIXTURE_REPO,
    )
    graph_client = FakeGraphClient()

    semantic_hits, paths, errors = retrieve_graph_rag(
        qdrant_client=qdrant_client,
        embedding_provider=embedding_provider,
        neo4j_client=graph_client,
        repo_id="fixture-oh-my-codex",
        query="review command",
        collection_prefix="harnessgraph",
        semantic_mode="hybrid",
        limit=3,
        entity_type=None,
        chunk_type=None,
        path_limit=5,
    )

    assert not errors
    assert semantic_hits
    assert graph_client.calls[0]["evidence_ids"]
    assert graph_client.calls[0]["anchors"]
    assert paths
    assert paths[0].edges[0].type == "ACTIVATES"
    assert "activates" in paths[0].explanation


def test_graph_rag_paths_returns_empty_without_seeds() -> None:
    assert (
        graph_rag_paths(
            client=FakeGraphClient(),
            repo_id="repo",
            evidence_ids=[],
            entity_ids=[],
            path_ranges=None,
            limit=5,
        )
        == []
    )


def test_graph_rag_paths_prioritizes_seed_order_and_non_empty_paths() -> None:
    class OrderedFakeGraphClient:
        def __init__(self) -> None:
            self.parameters: dict[str, Any] = {}

        def run(self, _cypher: str, **parameters: Any) -> list[dict[str, Any]]:
            self.parameters = parameters
            return [
                {
                    "seed_id": "less-relevant",
                    "nodes": [
                        {
                            "id": "less-relevant",
                            "type": "Evidence",
                            "label": "skill/SKILL.md",
                            "evidence_id": "less-relevant",
                            "path": "skill/SKILL.md",
                            "line_start": 1,
                            "line_end": 10,
                            "data_json": "{}",
                        }
                    ],
                    "edges": [],
                },
                {
                    "seed_id": "top-hit",
                    "nodes": [
                        {
                            "id": "cmd-review",
                            "type": "Command",
                            "label": "$review",
                            "evidence_id": "top-hit",
                            "path": "commands/review.md",
                            "line_start": 1,
                            "line_end": 2,
                            "data_json": "{}",
                        },
                        {
                            "id": "skill-review",
                            "type": "Skill",
                            "label": "Review",
                            "evidence_id": "skill-evidence",
                            "path": "skills/review/SKILL.md",
                            "line_start": 1,
                            "line_end": 12,
                            "data_json": "{}",
                        },
                    ],
                    "edges": [
                        {
                            "id": "edge",
                            "source": "cmd-review",
                            "target": "skill-review",
                            "type": "ACTIVATES",
                            "evidence_id": "top-hit",
                            "confidence": 0.9,
                            "data_json": "{}",
                        }
                    ],
                },
                {
                    "seed_id": "tail-noise",
                    "nodes": [
                        {
                            "id": "tail-noise",
                            "type": "Evidence",
                            "label": "tail.md",
                            "evidence_id": "tail-noise",
                            "path": "tail.md",
                            "line_start": 1,
                            "line_end": 1,
                            "data_json": "{}",
                        }
                    ],
                    "edges": [],
                },
            ]

    graph_client = OrderedFakeGraphClient()
    paths = graph_rag_paths(
        client=graph_client,
        repo_id="repo",
        evidence_ids=["top-hit", "less-relevant", "tail-noise"],
        entity_ids=[],
        path_ranges=None,
        limit=2,
    )

    assert graph_client.parameters["path_limit"] > 2
    assert len(paths) == 2
    assert paths[0].seed_id == "top-hit"
    assert paths[0].edges[0].type == "ACTIVATES"


def test_graph_rag_paths_query_matches_current_schema() -> None:
    graph_client = FakeGraphClient()
    graph_rag_paths(
        client=graph_client,
        repo_id="repo",
        evidence_ids=["seed"],
        entity_ids=[],
        path_ranges=None,
        limit=1,
    )

    cypher = graph_client.cypher[0]
    assert "ROUTES_KEYWORD_TO" not in cypher
    assert "rel.confidence" not in cypher
    assert "CALL (seed)" in cypher
    assert "CALL {\n  WITH seed" not in cypher


def test_graph_rag_paths_prioritize_semantic_relations_over_file_extraction() -> None:
    class RelationRankingFakeGraphClient:
        def run(self, _cypher: str, **_parameters: Any) -> list[dict[str, Any]]:
            return [
                {
                    "seed_id": "seed",
                    "nodes": [
                        {
                            "id": "seed",
                            "type": "Evidence",
                            "label": "seed.md",
                            "evidence_id": "seed",
                            "path": "seed.md",
                            "line_start": 1,
                            "line_end": 1,
                            "data_json": "{}",
                        },
                        {
                            "id": "file",
                            "type": "File",
                            "label": "seed.md",
                            "path": "seed.md",
                            "data_json": "{}",
                        },
                    ],
                    "edges": [
                        {
                            "id": "extracted",
                            "source": "seed",
                            "target": "file",
                            "type": "EXTRACTED_FROM",
                            "evidence_id": "seed",
                            "data_json": "{}",
                        }
                    ],
                },
                {
                    "seed_id": "seed",
                    "nodes": [
                        {
                            "id": "team",
                            "type": "Command",
                            "label": "$team",
                            "evidence_id": "seed",
                            "path": "commands/team.md",
                            "line_start": 1,
                            "line_end": 1,
                            "data_json": "{}",
                        },
                        {
                            "id": "runtime",
                            "type": "Runtime",
                            "label": "team runtime",
                            "path": "runtime/team.ts",
                            "data_json": "{}",
                        },
                    ],
                    "edges": [
                        {
                            "id": "activates",
                            "source": "team",
                            "target": "runtime",
                            "type": "ACTIVATES",
                            "evidence_id": "seed",
                            "data_json": "{}",
                        }
                    ],
                },
            ]

    paths = graph_rag_paths(
        client=RelationRankingFakeGraphClient(),
        repo_id="repo",
        evidence_ids=["seed"],
        entity_ids=[],
        path_ranges=None,
        limit=2,
    )

    assert paths[0].edges[0].type == "ACTIVATES"


def test_graph_rag_paths_prioritize_relationships_even_when_extraction_seed_ranks_first() -> None:
    class MixedSeedRankingFakeGraphClient:
        def run(self, _cypher: str, **_parameters: Any) -> list[dict[str, Any]]:
            return [
                {
                    "seed_id": "top-seed",
                    "nodes": [
                        {
                            "id": "top-seed",
                            "type": "Evidence",
                            "label": "README.md",
                            "evidence_id": "top-seed",
                            "path": "README.md",
                            "line_start": 1,
                            "line_end": 1,
                            "data_json": "{}",
                        },
                        {
                            "id": "readme-file",
                            "type": "File",
                            "label": "README.md",
                            "path": "README.md",
                            "data_json": "{}",
                        },
                    ],
                    "edges": [
                        {
                            "id": "top-seed:EXTRACTED_FROM:readme-file",
                            "source": "top-seed",
                            "target": "readme-file",
                            "type": "EXTRACTED_FROM",
                            "evidence_id": "top-seed",
                            "data_json": "{}",
                        }
                    ],
                },
                {
                    "seed_id": "lower-seed",
                    "nodes": [
                        {
                            "id": "team",
                            "type": "Command",
                            "label": "$team",
                            "evidence_id": "lower-seed",
                            "path": "commands/team.md",
                            "line_start": 1,
                            "line_end": 2,
                            "data_json": "{}",
                        },
                        {
                            "id": "runtime",
                            "type": "Runtime",
                            "label": "team runtime",
                            "path": "runtime/team.ts",
                            "data_json": "{}",
                        },
                    ],
                    "edges": [
                        {
                            "id": "team:SPAWNS:runtime",
                            "source": "team",
                            "target": "runtime",
                            "type": "SPAWNS",
                            "evidence_id": "lower-seed",
                            "data_json": "{}",
                        }
                    ],
                },
            ]

    paths = graph_rag_paths(
        client=MixedSeedRankingFakeGraphClient(),
        repo_id="repo",
        evidence_ids=["top-seed", "lower-seed"],
        entity_ids=[],
        path_ranges=None,
        limit=2,
    )

    assert paths[0].seed_id == "lower-seed"
    assert paths[0].edges[0].type == "SPAWNS"
