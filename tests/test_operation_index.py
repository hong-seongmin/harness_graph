from __future__ import annotations

from pathlib import Path

from harnessgraph.operation_index import build_operation_index


def test_operation_index_detects_subagent_prompt_and_hook_context(tmp_path: Path) -> None:
    repo = tmp_path / "superpowers-like"
    skill_dir = repo / "skills" / "subagent-driven-development"
    hook_dir = repo / "hooks"
    skill_dir.mkdir(parents=True)
    hook_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Subagent-Driven Development",
                "",
                "Execute a plan by dispatching fresh subagent per task.",
                "- Dispatch implementer subagent (./implementer-prompt.md)",
                "- Dispatch spec reviewer subagent (./spec-reviewer-prompt.md)",
                "- Dispatch code quality reviewer subagent (./code-quality-reviewer-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "implementer-prompt.md").write_text("# Implementer\n", encoding="utf-8")
    (skill_dir / "spec-reviewer-prompt.md").write_text("# Spec reviewer\n", encoding="utf-8")
    (skill_dir / "code-quality-reviewer-prompt.md").write_text("# Code quality reviewer\n", encoding="utf-8")
    (repo / "skills" / "using-superpowers").mkdir(parents=True)
    (repo / "skills" / "using-superpowers" / "SKILL.md").write_text("# Using Superpowers\n", encoding="utf-8")
    (hook_dir / "hooks.json").write_text(
        '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"\\"${CLAUDE_PLUGIN_ROOT}/hooks/run-hook.cmd\\" session-start"}]}]}}',
        encoding="utf-8",
    )
    (hook_dir / "session-start").write_text(
        'cat "${CLAUDE_PLUGIN_ROOT}/skills/using-superpowers/SKILL.md"\n',
        encoding="utf-8",
    )

    index = build_operation_index("superpowers", repo)
    node_types = {node["type"] for node in index["nodes"]}
    edge_types = {edge["type"] for edge in index["edges"]}
    labels = {node["label"] for node in index["nodes"]}

    assert {"Skill", "AgentRole", "PromptTemplate", "HookEvent", "HookHandler"} <= node_types
    assert {"DISPATCHES", "USES_PROMPT_TEMPLATE", "REGISTERS", "INJECTS_CONTEXT"} <= edge_types
    assert "Implementer" in labels
    assert "SessionStart" in labels
    assert all("/implementer-prompt" not in node["label"] for node in index["nodes"] if node["type"] == "Command")
    assert index["chains"]
    assert index["operations"]
    assert any(operation["completeness"] == "inferred" for operation in index["operations"])


def test_operation_index_detects_command_runtime_worker_and_state(tmp_path: Path) -> None:
    repo = tmp_path / "omx-like"
    skill_dir = repo / "plugins" / "oh-my-codex" / "skills" / "team"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Team",
                "",
                "Use `$team` or `omx team` to start a team mode runtime.",
                "The runtime starts real Codex CLI workers in tmux panes.",
                "Claude mode workers launch with claude when configured.",
                "Inspect `.omx/state/team/<team>/mailbox/leader-fixed.json` for mailbox evidence.",
                "Persist task lifecycle in `.omx/state/team/<team>/tasks/task-<id>.json`.",
            ]
        ),
        encoding="utf-8",
    )

    index = build_operation_index("oh-my-codex", repo)
    node_types = {node["type"] for node in index["nodes"]}
    edge_types = {edge["type"] for edge in index["edges"]}
    labels = {node["label"] for node in index["nodes"]}

    assert {"Command", "Skill", "RuntimeOperation", "AgentRole", "StateStore"} <= node_types
    assert {"ACTIVATES", "IMPLEMENTS", "LAUNCHES", "SPAWNS", "READS_STATE", "WRITES_STATE"} <= edge_types
    assert "$team" in labels
    assert any(node["type"] == "AgentRole" and "worker" in node["label"].lower() for node in index["nodes"])
    assert any(node["type"] == "StateStore" and ".omx/state/team" in node["label"] for node in index["nodes"])
    assert any("runtime path" in chain["label"].lower() for chain in index["chains"])
    assert index["flows"]
    team_flows = [flow for flow in index["flows"] if flow["label"] == "Team operation"]
    assert len(team_flows) == 1
    assert {"$team", "omx team"} <= {alias["label"] for alias in team_flows[0]["activation_aliases"]}
    assert team_flows[0]["entry_node_ids"]
    assert team_flows[0]["capability_node_ids"]
    assert team_flows[0]["runtime_node_ids"]
    assert team_flows[0]["agent_state_node_ids"]
    assert index["operations"]
    team_operations = [operation for operation in index["operations"] if operation["label"] == "Team operation"]
    assert len(team_operations) == 1
    team_operation = team_operations[0]
    assert team_operation["completeness"] == "complete"
    assert [item["label"] for item in team_operation["entry_surfaces"]] == ["$team", "omx team"]
    assert team_operation["delegated_agents"]
    assert team_operation["state_stores"]
    assert {edge["verb"] for edge in team_operation["trace_edges"]} >= {"activates", "implements", "launches", "spawns"}
    assert index["quality"]["complete_operation_count"] >= 1


def test_operation_index_does_not_invent_runtime_from_subagent_language_only(tmp_path: Path) -> None:
    repo = tmp_path / "subagent-only"
    skill_dir = repo / "skills" / "subagent-driven-development"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Subagent-Driven Development",
                "",
                "Execute a plan by dispatching fresh subagent per task.",
                "- Dispatch implementer subagent (./implementer-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "implementer-prompt.md").write_text("# Implementer\n", encoding="utf-8")

    index = build_operation_index("superpowers", repo)

    assert "RuntimeOperation" not in {node["type"] for node in index["nodes"]}
    assert "IMPLEMENTS" not in {edge["type"] for edge in index["edges"]}
    assert {edge["type"] for edge in index["edges"]} == {"DISPATCHES", "USES_PROMPT_TEMPLATE"}


def test_operation_index_rejects_low_information_agent_role_labels(tmp_path: Path) -> None:
    repo = tmp_path / "ambiguous-labels"
    skill_dir = repo / "skills" / "ambiguous"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Ambiguous",
                "",
                "- Dispatch fix subagent (./fix-prompt.md)",
                "- Dispatch spec reviewer subagent (./spec-reviewer-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "fix-prompt.md").write_text("# Fix\n", encoding="utf-8")
    (skill_dir / "spec-reviewer-prompt.md").write_text("# Spec reviewer\n", encoding="utf-8")

    index = build_operation_index("superpowers", repo)
    agent_labels = {node["label"] for node in index["nodes"] if node["type"] == "AgentRole"}

    assert "Fix" not in agent_labels
    assert "Spec Reviewer" in agent_labels
    assert index["quality"]["rejected_label_candidate_count"] == 1
    assert index["quality"]["rejected_label_candidates"][0]["candidate"] == "fix"


def test_operation_index_detects_agent_invoked_skill_cycle(tmp_path: Path) -> None:
    repo = tmp_path / "recursive-skill"
    skill_dir = repo / "skills" / "review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Review",
                "",
                "- Dispatch review specialist subagent (./reviewer-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "reviewer-prompt.md").write_text(
        "When more context is needed, use $review again with the focused file list.\n",
        encoding="utf-8",
    )

    index = build_operation_index("recursive-fixture", repo)
    edge_types = {edge["type"] for edge in index["edges"]}
    labels = {node["label"] for node in index["nodes"]}

    assert {"DISPATCHES", "INVOKES_SKILL"} <= edge_types
    assert {"Review", "Review Specialist"} <= labels
    assert any("recursive agent path" in chain["label"].lower() for chain in index["chains"])


def test_operation_index_detects_agent_handoff(tmp_path: Path) -> None:
    repo = tmp_path / "handoff"
    skill_dir = repo / "skills" / "plan"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Plan",
                "",
                "- Dispatch planner subagent (./planner-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "planner-prompt.md").write_text(
        "After drafting, handoff to reviewer agent for a focused critique.\n",
        encoding="utf-8",
    )

    index = build_operation_index("handoff-fixture", repo)

    assert "HANDOFFS_TO_AGENT" in {edge["type"] for edge in index["edges"]}
    assert "Reviewer" in {node["label"] for node in index["nodes"] if node["type"] == "AgentRole"}
