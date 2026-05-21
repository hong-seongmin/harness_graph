from __future__ import annotations

from pathlib import Path

from harnessgraph.operation_index import build_operation_index
from harnessgraph.operation_projection import build_operation_projection


def test_operation_projection_groups_delegation_fanout_and_hides_shortcuts(tmp_path: Path) -> None:
    repo = tmp_path / "superpowers-like"
    skill_dir = repo / "skills" / "subagent-driven-development"
    skill_dir.mkdir(parents=True)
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

    index = build_operation_index("superpowers", repo)
    projection = build_operation_projection(index)

    operation = projection["operations"][0]
    assert projection["policy_version"] == "operation-projection.v2"
    assert operation["groups"]
    assert any(group["type"] == "DISPATCHES" for group in operation["groups"])
    assert any(group["target_summaries"] for group in operation["groups"])
    assert all(edge["type"] != "MENTIONS" for edge in operation["edges"])
    assert all(edge["type"] != "DISPATCHES" for edge in operation["edges"])
    assert operation["projection_quality"]["group_count"] >= 1
    assert operation["interpretation"]["shape"] == "fanout"
    assert "fanout flow" in operation["interpretation"]["summary"]
    assert "delegation bundle x3" in operation["interpretation"]["summary"]
    assert "3 grouped target" not in operation["interpretation"]["summary"]


def test_operation_projection_keeps_singleton_delegation_direct(tmp_path: Path) -> None:
    repo = tmp_path / "singleton-delegation"
    skill_dir = repo / "skills" / "subagent-driven-development"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "\n".join(
            [
                "# Subagent-Driven Development",
                "",
                "- Dispatch implementer subagent (./implementer-prompt.md)",
            ]
        ),
        encoding="utf-8",
    )
    (skill_dir / "implementer-prompt.md").write_text("# Implementer\n", encoding="utf-8")

    index = build_operation_index("superpowers", repo)
    projection = build_operation_projection(index)
    operation = projection["operations"][0]

    assert operation["groups"] == []
    assert {edge["type"] for edge in operation["edges"]} == {"DISPATCHES", "USES_PROMPT_TEMPLATE"}
    assert all(edge["display_role"] == "direct_fanout" for edge in operation["edges"])
    assert {"Subagent Driven Development", "Implementer", "implementer-prompt.md"} <= {
        node["label"] for node in operation["nodes"]
    }


def test_operation_projection_groups_recursive_agent_skill_scc() -> None:
    projection = build_operation_projection(_recursive_operation_index())
    operation = projection["operations"][0]

    assert len(operation["recursive_groups"]) == 1
    recursive_group = operation["recursive_groups"][0]
    assert recursive_group["display_role"] == "recursive_group"
    assert {"Agent A", "Skill B"} <= set(recursive_group["member_labels"])
    assert {edge["type"] for edge in recursive_group["relations"]} == {"DISPATCHES", "INVOKES_SKILL"}
    assert any("Recursive call group detected" in warning for warning in operation["warnings"])
    assert not any(edge["source_label"] == "Agent A" and edge["target_label"] == "Skill B" for edge in operation["supporting_relations"])
    assert any(
        edge["target"] == recursive_group["id"] and edge["display_role"] == "recursive_group"
        for edge in operation["edges"]
    )
    assert operation["interpretation"]["shape"] == "recursive"


def test_operation_projection_ignores_handles_event_only_scc() -> None:
    projection = build_operation_projection(_hook_backreference_operation_index())
    operation = projection["operations"][0]

    assert operation["recursive_groups"] == []
    assert any(edge["type"] == "HANDLES_EVENT" for edge in operation["supporting_relations"])
    assert not any("Recursive call group detected" in warning for warning in operation["warnings"])


def test_operation_projection_keeps_linear_operation_without_recursive_groups() -> None:
    projection = build_operation_projection(_linear_operation_index())
    operation = projection["operations"][0]

    assert operation["recursive_groups"] == []
    assert [edge["type"] for edge in operation["edges"]] == ["ACTIVATES", "IMPLEMENTS", "SPAWNS"]
    assert operation["confidence_breakdown"]["score"] == 0.9
    assert operation["confidence_breakdown"]["lanes"][0]["status"] == "detected"
    assert operation["interpretation"]["shape"] == "linear"


def test_operation_projection_exposes_related_operations_for_shared_runtime() -> None:
    projection = build_operation_projection(_shared_runtime_operation_index())
    first = next(operation for operation in projection["operations"] if operation["id"] == "operation-a")
    second = next(operation for operation in projection["operations"] if operation["id"] == "operation-b")

    assert first["related_operations"][0]["operation_id"] == "operation-b"
    assert first["related_operations"][0]["relation_types"] == ["shared_runtime"]
    assert first["related_operations"][0]["shared_items"][0]["label"] == "shared runtime"
    assert second["related_operations"][0]["operation_id"] == "operation-a"


def test_operation_projection_explains_mixed_fanout_with_group_breakdown() -> None:
    projection = build_operation_projection(_fanout_breakdown_operation_index())
    operation = projection["operations"][0]

    assert operation["interpretation"]["shape"] == "fanout"
    assert operation["interpretation"]["metrics"]["fanout_target_count"] == 13
    assert "spawns x4 and state access x9" in operation["interpretation"]["summary"]
    assert "13 grouped target" not in operation["interpretation"]["summary"]
    fanout_signal = next(
        signal for signal in operation["interpretation"]["signals"] if signal["id"] == "fanout_rank"
    )
    assert fanout_signal["detail"] == "spawns x4 and state access x9"


def _operation_node(node_id: str, node_type: str, label: str) -> dict:
    return {
        "id": node_id,
        "type": node_type,
        "label": label,
        "path": "fixture.md",
        "line_start": 1,
        "line_end": 1,
        "evidence_id": f"ev-{node_id}",
        "commit_sha": "abc123",
        "metadata": {},
    }


def _operation_edge(edge_id: str, source: str, target: str, edge_type: str) -> dict:
    return {
        "id": edge_id,
        "source": source,
        "target": target,
        "type": edge_type,
        "label": edge_type.lower().replace("_", " "),
        "verb": edge_type.lower().replace("_", " "),
        "path": "fixture.md",
        "line_start": 1,
        "line_end": 1,
        "evidence_id": f"ev-{edge_id}",
        "evidence_ids": [f"ev-{edge_id}"],
        "commit_sha": "abc123",
        "detector_id": "fixture",
        "confidence": 0.9,
        "display_default": True,
        "metadata": {},
    }


def _projection_index(operation: dict) -> dict:
    return {
        "schema_version": 1,
        "repo_id": "fixture",
        "run_id": "run-1",
        "commit_sha": "abc123",
        "summary": {},
        "quality": {},
        "warnings": [],
        "operations": [operation],
    }


def _projection_index_many(operations: list[dict]) -> dict:
    return {
        "schema_version": 1,
        "repo_id": "fixture",
        "run_id": "run-1",
        "commit_sha": "abc123",
        "summary": {},
        "quality": {},
        "warnings": [],
        "operations": operations,
    }


def _linear_operation_index() -> dict:
    return _projection_index(
        {
            "id": "operation-linear",
            "label": "Linear operation",
            "summary": "A linear flow.",
            "completeness": "complete",
            "confidence": 0.9,
            "rank": 1,
            "entry_surfaces": [_operation_node("cmd", "Command", "/run")],
            "capabilities": [_operation_node("skill", "Skill", "Skill")],
            "runtime_handlers": [_operation_node("runtime", "RuntimeOperation", "runtime")],
            "delegated_agents": [_operation_node("agent", "AgentRole", "Agent")],
            "prompt_templates": [],
            "state_stores": [],
            "evidence_nodes": [],
            "trace_edges": [
                _operation_edge("e1", "cmd", "skill", "ACTIVATES"),
                _operation_edge("e2", "skill", "runtime", "IMPLEMENTS"),
                _operation_edge("e3", "runtime", "agent", "SPAWNS"),
            ],
            "evidence_ids": ["ev-e1", "ev-e2", "ev-e3"],
            "warnings": [],
            "analyst_questions": [],
        }
    )


def _shared_runtime_operation_index() -> dict:
    operation_a = {
        "id": "operation-a",
        "label": "A operation",
        "summary": "A flow.",
        "completeness": "complete",
        "confidence": 0.9,
        "rank": 2,
        "entry_surfaces": [_operation_node("cmd-a", "Command", "/a")],
        "capabilities": [_operation_node("skill-a", "Skill", "Skill A")],
        "runtime_handlers": [_operation_node("runtime-shared", "RuntimeOperation", "shared runtime")],
        "delegated_agents": [],
        "prompt_templates": [],
        "state_stores": [],
        "evidence_nodes": [],
        "trace_edges": [
            _operation_edge("a1", "cmd-a", "skill-a", "ACTIVATES"),
            _operation_edge("a2", "skill-a", "runtime-shared", "IMPLEMENTS"),
        ],
        "evidence_ids": ["ev-a1", "ev-a2"],
        "warnings": [],
        "analyst_questions": [],
    }
    operation_b = {
        "id": "operation-b",
        "label": "B operation",
        "summary": "B flow.",
        "completeness": "complete",
        "confidence": 0.9,
        "rank": 1,
        "entry_surfaces": [_operation_node("cmd-b", "Command", "/b")],
        "capabilities": [_operation_node("skill-b", "Skill", "Skill B")],
        "runtime_handlers": [_operation_node("runtime-shared", "RuntimeOperation", "shared runtime")],
        "delegated_agents": [],
        "prompt_templates": [],
        "state_stores": [],
        "evidence_nodes": [],
        "trace_edges": [
            _operation_edge("b1", "cmd-b", "skill-b", "ACTIVATES"),
            _operation_edge("b2", "skill-b", "runtime-shared", "IMPLEMENTS"),
        ],
        "evidence_ids": ["ev-b1", "ev-b2"],
        "warnings": [],
        "analyst_questions": [],
    }
    return _projection_index_many([operation_a, operation_b])


def _fanout_breakdown_operation_index() -> dict:
    agents = [_operation_node(f"agent-{index}", "AgentRole", f"Agent {index}") for index in range(4)]
    states = [_operation_node(f"state-{index}", "StateStore", f"State {index}") for index in range(9)]
    return _projection_index(
        {
            "id": "operation-fanout",
            "label": "Fanout operation",
            "summary": "A runtime fans out to agents and state.",
            "completeness": "complete",
            "confidence": 0.9,
            "rank": 1,
            "entry_surfaces": [_operation_node("cmd", "Command", "/team")],
            "capabilities": [_operation_node("skill", "Skill", "Team")],
            "runtime_handlers": [_operation_node("runtime", "RuntimeOperation", "team runtime")],
            "delegated_agents": agents,
            "prompt_templates": [],
            "state_stores": states,
            "evidence_nodes": [],
            "trace_edges": [
                _operation_edge("e1", "cmd", "skill", "ACTIVATES"),
                _operation_edge("e2", "skill", "runtime", "IMPLEMENTS"),
                *[
                    _operation_edge(f"spawn-{index}", "runtime", f"agent-{index}", "SPAWNS")
                    for index in range(4)
                ],
                *[
                    _operation_edge(f"read-state-{index}", "runtime", f"state-{index}", "READS_STATE")
                    for index in range(9)
                ],
            ],
            "evidence_ids": ["ev-e1", "ev-e2"],
            "warnings": [],
            "analyst_questions": [],
        }
    )


def _recursive_operation_index() -> dict:
    return _projection_index(
        {
            "id": "operation-recursive",
            "label": "Recursive operation",
            "summary": "A recursive flow.",
            "completeness": "complete",
            "confidence": 0.9,
            "rank": 1,
            "entry_surfaces": [_operation_node("cmd", "Command", "/run")],
            "capabilities": [
                _operation_node("skill-a", "Skill", "Skill A"),
                _operation_node("skill-b", "Skill", "Skill B"),
            ],
            "runtime_handlers": [_operation_node("runtime", "RuntimeOperation", "runtime")],
            "delegated_agents": [_operation_node("agent-a", "AgentRole", "Agent A")],
            "prompt_templates": [],
            "state_stores": [],
            "evidence_nodes": [],
            "trace_edges": [
                _operation_edge("e1", "cmd", "skill-a", "ACTIVATES"),
                _operation_edge("e2", "skill-a", "runtime", "IMPLEMENTS"),
                _operation_edge("e3", "runtime", "agent-a", "SPAWNS"),
                _operation_edge("e4", "agent-a", "skill-b", "INVOKES_SKILL"),
                _operation_edge("e5", "skill-b", "agent-a", "DISPATCHES"),
            ],
            "evidence_ids": ["ev-e1", "ev-e2", "ev-e3", "ev-e4", "ev-e5"],
            "warnings": [],
            "analyst_questions": [],
        }
    )


def _hook_backreference_operation_index() -> dict:
    return _projection_index(
        {
            "id": "operation-hook",
            "label": "Hook operation",
            "summary": "A hook flow.",
            "completeness": "partial",
            "confidence": 0.9,
            "rank": 1,
            "entry_surfaces": [_operation_node("event", "HookEvent", "SessionStart")],
            "capabilities": [_operation_node("skill", "Skill", "Skill")],
            "runtime_handlers": [_operation_node("handler", "HookHandler", "session-start")],
            "delegated_agents": [],
            "prompt_templates": [],
            "state_stores": [],
            "evidence_nodes": [],
            "trace_edges": [
                _operation_edge("e1", "event", "handler", "REGISTERS"),
                _operation_edge("e2", "handler", "event", "HANDLES_EVENT"),
                _operation_edge("e3", "handler", "skill", "INJECTS_CONTEXT"),
            ],
            "evidence_ids": ["ev-e1", "ev-e2", "ev-e3"],
            "warnings": [],
            "analyst_questions": [],
        }
    )
