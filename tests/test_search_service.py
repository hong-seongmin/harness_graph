from __future__ import annotations

from apps.api.harnessgraph_api.services.search import graph_search_hits
from harnessgraph.neo4j_graph import GraphData, GraphNode


def test_graph_search_prioritizes_evidence_backed_harness_nodes() -> None:
    graph = GraphData(
        nodes=[
            GraphNode(
                id="unsupported",
                type="Workflow",
                label="Autopilot",
                data={"display_rank": 1},
            ),
            GraphNode(
                id="supported",
                type="Workflow",
                label="Autopilot",
                data={"display_rank": 99, "evidence_id": "ev-1", "evidence_count": 1},
            ),
        ],
        edges=[],
    )

    hits = graph_search_hits(graph=graph, repo_id="repo", query="Autopilot", limit=2)

    assert [hit.node_id for hit in hits] == ["supported", "unsupported"]
