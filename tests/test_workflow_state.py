from __future__ import annotations

import pytest

from harnessgraph.workflows.analysis_graph import ANALYSIS_NODES, build_analysis_graph, repo_analysis_graph
from harnessgraph.workflows.qa_graph import QA_NODES, build_qa_graph, qa_graph
from harnessgraph.workflows.report_graph import REPORT_NODES, build_report_graph, comparison_report_graph
from harnessgraph.workflows.state import (
    MAX_STATE_REF_LIST_ITEMS,
    assert_artifact_ref_state,
    initial_workflow_state,
    migrate_state_if_needed,
)


def test_workflow_state_uses_stable_artifact_ref_keys() -> None:
    state = initial_workflow_state(
        run_id="run-1",
        task_type="analysis",
        target_repo_ids=["fixture-repo"],
    )
    state["artifact_refs"] = {"file_index": "artifact-1"}
    state["retrieval_refs"] = ["qdrant:fixture"]
    state["evidence_refs"] = ["evidence-1"]
    state["event_refs"] = ["event-1"]
    state["decision_log"] = ["stored artifact refs only"]

    assert_artifact_ref_state(state)


def test_workflow_state_rejects_large_payload_keys() -> None:
    state = initial_workflow_state(
        run_id="run-1",
        task_type="analysis",
        target_repo_ids=["fixture-repo"],
    )
    unsafe_state = dict(state)
    unsafe_state["file_index"] = {"files": [{"path": "README.md"}]}

    with pytest.raises(ValueError, match="unstable keys"):
        assert_artifact_ref_state(unsafe_state)


def test_workflow_state_rejects_large_payload_strings() -> None:
    state = initial_workflow_state(
        run_id="run-1",
        task_type="analysis",
        target_repo_ids=["fixture-repo"],
    )
    state["decision_log"] = ["x" * 5000]

    with pytest.raises(ValueError, match="too large"):
        assert_artifact_ref_state(state)


def test_workflow_state_migration_drops_legacy_payloads() -> None:
    migrated = migrate_state_if_needed(
        {
            "run_id": "run-1",
            "kind": "analysis",
            "repo_id": "fixture-repo",
            "file_index": {"files": [{"path": "README.md"}]},
            "entities": [{"name": "unsafe inline entity"}],
            "artifacts": {"file_index": "artifact-1", "inline": {"not": "a ref"}},
        }
    )

    assert migrated["schema_version"] == 1
    assert migrated["task_type"] == "analysis"
    assert migrated["target_repo_ids"] == ["fixture-repo"]
    assert migrated["artifact_refs"] == {"file_index": "artifact-1"}
    assert "file_index" not in set(migrated) - {"artifact_refs"}
    assert_artifact_ref_state(migrated)


def test_workflow_state_migration_bounds_legacy_ref_lists() -> None:
    migrated = migrate_state_if_needed(
        {
            "run_id": "run-1",
            "kind": "analysis",
            "repo_id": "fixture-repo",
            "evidence_refs": [f"evidence-{index}" for index in range(2000)],
            "event_refs": [f"event-{index}" for index in range(2000)],
        }
    )

    assert len(migrated["evidence_refs"]) == MAX_STATE_REF_LIST_ITEMS
    assert len(migrated["event_refs"]) == MAX_STATE_REF_LIST_ITEMS
    assert_artifact_ref_state(migrated)


def test_workflow_graphs_define_required_nodes() -> None:
    assert ANALYSIS_NODES == (
        "validate_targets",
        "scan_files",
        "extract_entities",
        "mine_evolution",
        "chunk_documents",
        "index_qdrant",
        "upsert_neo4j",
        "generate_deterministic_reports",
        "verify_evidence",
        "finish",
    )
    assert QA_NODES == (
        "classify_question",
        "plan_retrieval",
        "exact_retrieve",
        "semantic_retrieve",
        "graph_retrieve",
        "merge_evidence",
        "synthesize_answer",
        "verify_claims",
        "finish",
    )
    assert REPORT_NODES == (
        "plan_report",
        "collect_evidence",
        "write_report",
        "verify_evidence",
        "finish",
    )
    assert build_analysis_graph()
    assert build_qa_graph()
    assert build_report_graph()
    assert repo_analysis_graph()
    assert qa_graph()
    assert comparison_report_graph()
