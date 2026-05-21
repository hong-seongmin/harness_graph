from __future__ import annotations

from pathlib import Path

from harnessgraph.analysis_policy import policy_version
from harnessgraph.canonical import build_canonical_indexes, is_noisy_command_name
from harnessgraph.entities import extract_entities
from harnessgraph.evolution import mine_git_history
from harnessgraph.file_index import build_file_index

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REPO = ROOT / "tests" / "fixtures" / "repos" / "fixture-oh-my-codex"


def test_canonical_projection_groups_harness_entities_with_evidence() -> None:
    file_index = build_file_index("fixture-oh-my-codex", FIXTURE_REPO)
    entity_index = extract_entities(FIXTURE_REPO, file_index)
    evolution_index = mine_git_history(FIXTURE_REPO)

    canonical = build_canonical_indexes(
        repo_id="fixture-oh-my-codex",
        entity_index=entity_index,
        evolution_index=evolution_index,
    )

    canonical_entities = canonical["canonical_entity_index"]["entities"]
    projection = canonical["graph_projection_index"]["views"]["workflow"]
    assert canonical_entities
    assert projection["groups"]
    assert projection["health"]["evidence_coverage"] > 0.9
    assert any(group["type"] == "workflow" for group in projection["groups"])
    assert all(
        item["evidence_id"]
        for group in projection["groups"]
        for item in group["items"]
        if item["type"] in {"skill", "command", "workflow", "workflow_step", "agent_role", "hook", "plugin_surface"}
    )
    assert "coverage" in evolution_index
    assert "analyzed_commit_count" in evolution_index["coverage"]


def test_noisy_command_names_are_excluded_from_primary_canonical_views() -> None:
    assert is_noisy_command_name("/dev/null")
    assert is_noisy_command_name("$HOME")

    entity_index = {
        "schema_version": 1,
        "entities": [
            {
                "entity_id": "noisy-1",
                "entity_type": "command",
                "name": "/dev/null",
                "path": "README.md",
                "line_start": 1,
                "line_end": 1,
                "category": "docs",
                "evidence_ref": "evidence-noisy",
                "evidence": {"commit_sha": None, "snippet_hash": "x" * 64},
            },
            {
                "entity_id": "real-1",
                "entity_type": "command",
                "name": "/review",
                "path": "commands/review.md",
                "line_start": 1,
                "line_end": 4,
                "category": "commands",
                "evidence_ref": "evidence-real",
                "evidence": {"commit_sha": None, "snippet_hash": "y" * 64},
            },
        ],
    }

    canonical = build_canonical_indexes(repo_id="fixture", entity_index=entity_index)
    labels = {entity["display_name"] for entity in canonical["canonical_entity_index"]["entities"]}
    assert "/review" in labels
    assert "/dev/null" not in labels
    assert canonical["canonical_entity_index"]["quality"]["excluded_noisy_command_count"] == 1


def test_canonical_prefers_skill_file_identity_over_nested_checklist_headings() -> None:
    entity_index = {
        "schema_version": 1,
        "entities": [
            {
                "entity_id": "skill-file",
                "entity_type": "skill",
                "name": "Configure Notifications",
                "path": "plugins/oh-my-codex/skills/configure-notifications/SKILL.md",
                "line_start": 1,
                "line_end": 200,
                "category": "skills",
                "metadata": {"surface": "skill_file"},
                "evidence_ref": "evidence-file",
                "evidence": {"commit_sha": None, "snippet_hash": "x" * 64},
            },
            {
                "entity_id": "nested-heading",
                "entity_type": "skill",
                "name": "1) identify active OMX tmux sessions",
                "path": "plugins/oh-my-codex/skills/configure-notifications/SKILL.md",
                "line_start": 120,
                "line_end": 124,
                "category": "skills",
                "metadata": {"heading_level": 1},
                "evidence_ref": "evidence-heading",
                "evidence": {"commit_sha": None, "snippet_hash": "y" * 64},
            },
        ],
    }

    canonical = build_canonical_indexes(repo_id="fixture", entity_index=entity_index)
    skill = canonical["canonical_entity_index"]["entities"][0]

    assert skill["display_name"] == "Configure Notifications"
    assert skill["primary_evidence_id"] == "evidence-file"


def test_canonical_uses_agent_surface_name_for_generic_agent_headings() -> None:
    entity_index = {
        "schema_version": 1,
        "entities": [
            {
                "entity_id": "agent-setup",
                "entity_type": "agent_role",
                "name": "Setup",
                "path": "AGENTS.md",
                "line_start": 20,
                "line_end": 22,
                "category": "agents",
                "metadata": {"heading_level": 2},
                "evidence_ref": "evidence-agent",
                "evidence": {"commit_sha": None, "snippet_hash": "z" * 64},
            }
        ],
    }

    canonical = build_canonical_indexes(repo_id="fixture", entity_index=entity_index)
    agent = canonical["canonical_entity_index"]["entities"][0]

    assert agent["display_name"] == "AGENTS.md"


def test_canonical_relations_distinguish_direct_and_inferred_edges() -> None:
    workflow_id = "workflow-1"
    step_id = "step-1"
    entity_index = {
        "schema_version": 2,
        "entities": [
            {
                "entity_id": "skill-1",
                "entity_type": "skill",
                "name": "Review Skill",
                "path": "skills/review/SKILL.md",
                "line_start": 1,
                "line_end": 12,
                "category": "skills",
                "metadata": {"surface": "skill_file"},
                "evidence_ref": "evidence-skill",
                "evidence": {"commit_sha": None, "snippet_hash": "a" * 64},
            },
            {
                "entity_id": workflow_id,
                "entity_type": "workflow",
                "name": "Review Workflow",
                "path": "skills/review/SKILL.md",
                "line_start": 4,
                "line_end": 10,
                "category": "skills",
                "metadata": {"heading_path": ["Review Workflow"]},
                "evidence_ref": "evidence-workflow",
                "evidence": {"commit_sha": None, "snippet_hash": "b" * 64},
            },
            {
                "entity_id": step_id,
                "entity_type": "workflow_step",
                "name": "Run the review gate",
                "path": "skills/review/SKILL.md",
                "line_start": 5,
                "line_end": 5,
                "category": "skills",
                "parent_entity_id": workflow_id,
                "workflow_entity_id": workflow_id,
                "metadata": {"source": "ordered_list"},
                "evidence_ref": "evidence-step",
                "evidence": {"commit_sha": None, "snippet_hash": "c" * 64},
            },
            {
                "entity_id": "command-1",
                "entity_type": "command",
                "name": "/review",
                "path": "skills/review/SKILL.md",
                "line_start": 9,
                "line_end": 9,
                "category": "skills",
                "metadata": {"source": "markdown_mention"},
                "evidence_ref": "evidence-command",
                "evidence": {"commit_sha": None, "snippet_hash": "d" * 64},
            },
        ],
    }

    canonical = build_canonical_indexes(repo_id="fixture", entity_index=entity_index)
    relations = canonical["canonical_relation_index"]["relations"]

    direct_steps = [relation for relation in relations if relation["relation_type"] == "HAS_STEP" and relation["display_default"]]
    weak_commands = [relation for relation in relations if relation["relation_type"] == "DEFINES_COMMAND"]
    direct_implements = [relation for relation in relations if relation["relation_type"] == "IMPLEMENTS" and relation["display_default"]]

    assert canonical["canonical_relation_index"]["policy_version"] == policy_version()
    assert direct_steps[0]["relation_source"] == "parent_entity_id"
    assert direct_steps[0]["evidence_kind"] == "direct_parent"
    assert direct_steps[0]["confidence"] == 1.0
    assert direct_implements[0]["relation_source"] == "skill_document_scope"
    assert weak_commands[0]["relation_source"] == "co_location"
    assert weak_commands[0]["evidence_kind"] == "shared_path"
    assert weak_commands[0]["display_default"] is False
    assert weak_commands[0]["confidence"] <= 0.45

    projection = canonical["graph_projection_index"]["views"]["skill_command"]
    assert projection["health"]["hidden_weak_link_count"] >= 1
