from __future__ import annotations

from pathlib import Path

from harnessgraph.chunks import build_chunks
from harnessgraph.file_index import build_file_index

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REPO = ROOT / "tests" / "fixtures" / "repos" / "fixture-oh-my-codex"


def test_chunks_preserve_required_semantic_metadata() -> None:
    file_index = build_file_index("fixture-oh-my-codex", FIXTURE_REPO)
    chunks = build_chunks("fixture-oh-my-codex", FIXTURE_REPO, file_index, run_id="run-1")

    assert chunks
    payloads = [chunk.payload for chunk in chunks]
    for payload in payloads:
        for key in (
            "repo_id",
            "run_id",
            "commit_sha",
            "path",
            "line_start",
            "line_end",
            "heading_path",
            "entity_type",
            "entity_id",
            "chunk_type",
            "chunk_hash",
            "text_hash",
            "evidence_id",
        ):
            assert key in payload
        assert payload["repo_id"] == "fixture-oh-my-codex"
        assert isinstance(payload["heading_path"], list)
        assert isinstance(payload["line_start"], int)
        assert isinstance(payload["line_end"], int)
        assert payload["line_start"] <= payload["line_end"]


def test_chunks_cover_demo_harness_surfaces() -> None:
    file_index = build_file_index("fixture-oh-my-codex", FIXTURE_REPO)
    chunks = build_chunks("fixture-oh-my-codex", FIXTURE_REPO, file_index, run_id="run-1")
    payloads = [chunk.payload for chunk in chunks]
    chunk_types = {payload["chunk_type"] for payload in payloads}
    paths = {payload["path"] for payload in payloads}

    assert "readme_section" in chunk_types
    assert "agent_instruction_section" in chunk_types
    assert "skill_workflow_section" in chunk_types
    assert "workflow_doc_section" in chunk_types
    assert "command_mention" in chunk_types
    assert "plugin_metadata_file" in chunk_types
    assert "hook_script" in chunk_types
    assert "CLAUDE.md" in paths
    assert "hooks/pre-review.sh" in paths

    durable_state = next(payload for payload in payloads if payload["path"] == "CLAUDE.md" and "Durable State" in payload["heading_path"])
    assert durable_state["entity_type"] == "agent_role"
    assert durable_state["line_start"] == 3
    assert durable_state["line_end"] == 6
