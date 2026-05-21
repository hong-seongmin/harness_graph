from __future__ import annotations

from harnessgraph.analyst_projection import (
    build_analyst_brief,
    build_evolution_themes,
    build_workflow_sequences,
)


def test_analyst_brief_groups_harness_signals_into_readable_sections() -> None:
    brief = build_analyst_brief(_harness_map_fixture())

    assert brief["repo_id"] == "fixture-oh-my-codex"
    assert brief["control_surfaces"][0]["label"] == "AGENTS.md"
    assert brief["primary_capabilities"][0]["label"] == "Review Skill"
    assert brief["workflow_sequences"][0]["label"] == "Review Workflow"
    assert brief["workflow_sequences"][0]["steps"][0]["step_kind"] == "review_gate"
    assert brief["evolution_themes"][0]["label"] == "Skill Surface Evolution"
    assert brief["summary_cards"]


def test_workflow_sequence_preserves_step_line_ranges_and_evidence_refs() -> None:
    payload = build_workflow_sequences(_harness_map_fixture())
    sequence = payload["sequences"][0]

    assert sequence["path"] == "skills/review/SKILL.md"
    assert sequence["evidence_ids"] == ["evidence-review-workflow", "evidence-review-step"]
    assert sequence["steps"][0]["line_start"] == 5
    assert sequence["steps"][0]["line_end"] == 6
    assert sequence["steps"][0]["evidence_id"] == "evidence-review-step"


def test_evolution_themes_use_commit_refs_when_no_evidence_id_exists() -> None:
    payload = build_evolution_themes(_harness_map_fixture())
    theme = payload["themes"][0]

    assert theme["id"] == "skill_surface_evolution"
    assert theme["first_seen_commit"] == "abc123"
    assert theme["latest_commit"] == "abc123"
    assert theme["evidence_refs"] == ["commit:abc123:skills/review/SKILL.md"]


def test_workflow_ranking_prefers_operational_surfaces_over_release_notes() -> None:
    harness_map = _harness_map_fixture()
    harness_map["lanes"][2]["items"].append(
        {
            "id": "workflow-changelog",
            "lane_id": "workflows",
            "type": "workflow",
            "label": "Release workflow notes",
            "description": "Release workflow notes",
            "path": "CHANGELOG.md",
            "line_start": 10,
            "line_end": 12,
            "evidence_id": "evidence-changelog",
            "commit_sha": "abc123",
            "snippet": "10: ## Release workflow notes",
            "metadata": {"category": "changelog_or_release_notes"},
        }
    )

    sequence = build_workflow_sequences(harness_map)["sequences"][0]

    assert sequence["label"] == "Review Workflow"
    assert "source_category:skills=100" in sequence["metadata"]["analysis_rank_reasons"]


def _harness_map_fixture() -> dict:
    return {
        "schema_version": 1,
        "repo_id": "fixture-oh-my-codex",
        "run_id": "run-1",
        "summary_cards": [{"id": "evidence", "label": "Evidence", "value": "100%", "detail": "selected"}],
        "evidence_coverage": {"ratio": 1.0},
        "warnings": [],
        "lanes": [
            {
                "id": "entry_surfaces",
                "items": [
                    {
                        "id": "surface-1",
                        "lane_id": "entry_surfaces",
                        "type": "plugin_surface",
                        "label": "AGENTS.md",
                        "description": "Instruction surface",
                        "path": "AGENTS.md",
                        "line_start": 1,
                        "line_end": 8,
                        "evidence_id": "evidence-agents",
                        "commit_sha": None,
                        "snippet": "1: # AGENTS",
                        "metadata": {},
                    }
                ],
            },
            {"id": "agent_roles", "items": []},
            {
                "id": "workflows",
                "items": [
                    {
                        "id": "workflow-1",
                        "lane_id": "workflows",
                        "type": "workflow",
                        "label": "Review Workflow",
                        "description": "Review gate",
                        "path": "skills/review/SKILL.md",
                        "line_start": 4,
                        "line_end": 12,
                        "evidence_id": "evidence-review-workflow",
                        "commit_sha": None,
                        "snippet": "4: ## Review Workflow",
                        "metadata": {},
                    },
                    {
                        "id": "step-1",
                        "lane_id": "workflows",
                        "type": "workflow_step",
                        "label": "Run review gate",
                        "description": "Review gate",
                        "path": "skills/review/SKILL.md",
                        "line_start": 5,
                        "line_end": 6,
                        "evidence_id": "evidence-review-step",
                        "commit_sha": None,
                        "snippet": "5: 1. Run review gate",
                        "metadata": {"workflow_entity_id": "workflow-1"},
                    },
                ],
            },
            {
                "id": "capabilities",
                "items": [
                    {
                        "id": "skill-1",
                        "lane_id": "capabilities",
                        "type": "skill",
                        "label": "Review Skill",
                        "description": "Review Skill",
                        "path": "skills/review/SKILL.md",
                        "line_start": 1,
                        "line_end": 12,
                        "evidence_id": "evidence-review-skill",
                        "commit_sha": None,
                        "snippet": "1: # Review Skill",
                        "metadata": {},
                    }
                ],
            },
            {
                "id": "evolution_signals",
                "items": [
                    {
                        "id": "evolution-1",
                        "lane_id": "evolution_signals",
                        "type": "skill_added",
                        "label": "Skill Added",
                        "description": "add review skill",
                        "path": "skills/review/SKILL.md",
                        "line_start": None,
                        "line_end": None,
                        "evidence_id": None,
                        "commit_sha": "abc123",
                        "snippet": None,
                        "metadata": {"date": "2024-01-01T00:00:00+00:00"},
                    }
                ],
            },
        ],
        "flows": [
            {
                "id": "HAS_STEP:workflow-1:step-1",
                "source": "workflow-1",
                "target": "step-1",
                "type": "HAS_STEP",
                "label": "contains",
                "evidence_id": "evidence-review-step",
            },
            {
                "id": "IMPLEMENTS:skill-1:workflow-1",
                "source": "skill-1",
                "target": "workflow-1",
                "type": "IMPLEMENTS",
                "label": "implements",
                "evidence_id": "evidence-review-workflow",
            },
        ],
    }
