from __future__ import annotations

from pathlib import Path

from harnessgraph.analysis_policy import policy_version
from harnessgraph.entities import extract_entities, render_workflow_map
from harnessgraph.file_index import build_file_index

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"


def test_extract_entities_preserves_line_ranges_and_evidence_refs() -> None:
    repo_path = FIXTURES / "fixture-oh-my-codex"
    file_index = build_file_index("fixture-oh-my-codex", repo_path)
    entity_index = extract_entities(repo_path, file_index)
    entities = entity_index["entities"]

    entity_types = {entity["entity_type"] for entity in entities}
    assert {"skill", "command", "agent_role", "plugin_surface", "workflow", "workflow_step", "concept"} <= entity_types

    for entity in entities:
        assert entity["evidence_ref"]
        assert entity["evidence"]["repo_id"] == "fixture-oh-my-codex"
        assert entity["evidence"]["path"] == entity["path"]
        assert entity["line_start"] <= entity["line_end"]
        assert len(entity["evidence"]["snippet_hash"]) == 64
        assert entity["metadata"]["detector_id"]
        assert entity["metadata"]["detector_reason"]
        assert entity["metadata"]["policy_version"] == policy_version()

    review_workflow = _entity_named(entities, "workflow", "Review Workflow")
    assert review_workflow["path"] == "docs/usage.md"
    assert review_workflow["line_start"] == 3
    assert review_workflow["line_end"] == 15

    inspect_step = _entity_named(entities, "workflow_step", "Inspect the repository file map.")
    assert inspect_step["line_start"] == 5
    assert inspect_step["line_end"] == 5
    assert inspect_step["workflow_entity_id"] == review_workflow["entity_id"]

    command_mentions = [entity for entity in entities if entity["entity_type"] == "command" and entity["name"] == "/review"]
    assert command_mentions
    assert any(entity["path"] == "commands/review.md" for entity in command_mentions)


def test_ordered_lists_without_workflow_or_operational_context_are_not_steps(tmp_path: Path) -> None:
    repo_path = tmp_path / "repo"
    docs_path = repo_path / "docs"
    docs_path.mkdir(parents=True)
    (docs_path / "setup.md").write_text(
        "# Setup\n\n"
        "1. Install dependencies.\n"
        "2. Open the editor.\n",
        encoding="utf-8",
    )

    entity_index = extract_entities(repo_path, build_file_index("fixture", repo_path))

    assert not [entity for entity in entity_index["entities"] if entity["entity_type"] == "workflow_step"]


def test_workflow_map_renders_workflows_steps_and_evidence() -> None:
    repo_path = FIXTURES / "fixture-oh-my-codex"
    entity_index = extract_entities(repo_path, build_file_index("fixture-oh-my-codex", repo_path))

    markdown = render_workflow_map(entity_index)

    assert "# Workflow Map: fixture-oh-my-codex" in markdown
    assert "Review Workflow" in markdown
    assert "Inspect the repository file map." in markdown
    assert "evidence `" in markdown


def _entity_named(entities: list[dict], entity_type: str, name: str) -> dict:
    for entity in entities:
        if entity.get("entity_type") == entity_type and entity.get("name") == name:
            return entity
    raise AssertionError(f"missing {entity_type}: {name}")
