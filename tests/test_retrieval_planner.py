from __future__ import annotations

from harnessgraph.retrieval_planner import build_retrieval_plan, classify_query_rule, retrieval_query, selected_retrievers


def test_definition_query_uses_semantic_without_graphrag_by_default() -> None:
    classification = classify_query_rule("subagent")
    plan = build_retrieval_plan(classification["question_type"], classification["classifier"], query="subagent", allow_graphrag=True)

    assert classification["question_type"] == "definition"
    assert plan["primary"] == ["semantic"]
    assert "graphrag" not in selected_retrievers(plan)
    assert any(item["retriever"] == "graphrag" for item in plan["skipped"])


def test_relationship_query_selects_graphrag_and_does_not_duplicate_semantic_primary() -> None:
    classification = classify_query_rule("How are Team and Hud connected?")
    plan = build_retrieval_plan(
        classification["question_type"],
        classification["classifier"],
        query="How are Team and Hud connected?",
        allow_graphrag=True,
    )

    assert classification["question_type"] == "operation_flow"
    assert "graphrag" in plan["primary"]
    assert "semantic" not in plan["primary"]
    assert "semantic" in plan["fallback"]


def test_relationship_question_is_not_misclassified_as_definition() -> None:
    classification = classify_query_rule("What is the relationship between Team and Hud?")
    plan = build_retrieval_plan(
        classification["question_type"],
        classification["classifier"],
        query="What is the relationship between Team and Hud?",
        allow_graphrag=True,
    )

    assert classification["question_type"] == "operation_flow"
    assert "graphrag" in plan["primary"]


def test_evolution_plan_is_honest_about_unavailable_dedicated_retriever() -> None:
    classification = classify_query_rule("When was subagent delegation introduced?")
    plan = build_retrieval_plan(classification["question_type"], classification["classifier"], query="When was subagent delegation introduced?")

    assert plan["question_type"] == "evolution"
    assert "evolution" not in selected_retrievers(plan)
    assert any(item["retriever"] == "evolution" and "not implemented" in item["reason"] for item in plan["skipped"])


def test_retrieval_query_removes_repo_and_question_noise() -> None:
    assert retrieval_query("How does oh-my-codex handle subagent delegation?", ["oh-my-codex"]) == "subagent delegation"
