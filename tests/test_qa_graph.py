from __future__ import annotations

from harnessgraph.workflows.qa_graph import (
    _balanced_evidence_hits,
    _build_retrieval_plan,
    _classify_question_rule,
    _deterministic_answer_payload,
    _qa_rank,
    _question_type_evidence_hits,
    _retrieval_query,
    _verify_claims,
)


def test_retrieval_query_removes_question_and_repo_noise() -> None:
    query = _retrieval_query("How does oh-my-codex handle subagent delegation?", ["oh-my-codex"])

    assert query == "subagent delegation"


def test_retrieval_query_removes_operation_flow_generic_terms() -> None:
    query = _retrieval_query("How does Team operation execute?", ["oh-my-codex"])

    assert query == "team"


def test_qa_rank_prefers_evidence_backed_semantic_hits_over_test_exact_hits() -> None:
    exact_test_hit = {
        "source": "exact",
        "score": 3.0,
        "path": "src/hooks/__tests__/delegate.test.ts",
        "evidence_id": "ev-test",
    }
    semantic_hit = {
        "source": "semantic",
        "score": 2.0,
        "path": "skills/delegation/SKILL.md",
        "evidence_id": "ev-skill",
    }

    assert _qa_rank(semantic_hit) > _qa_rank(exact_test_hit)


def test_balanced_evidence_hits_keeps_graph_when_available() -> None:
    hits = [{"source": "semantic", "repo_id": "omx", "label": f"semantic-{index}", "score": 3.0 + index} for index in range(4)]
    hits.extend(
        [
            {"source": "exact", "repo_id": "omx", "label": "exact", "score": 5.0},
            {"source": "graph", "repo_id": "omx", "label": "Concept: Agent Delegation", "score": 1.0, "evidence_id": "ev-graph"},
        ]
    )

    selected = _balanced_evidence_hits(hits, 3)

    assert {item["source"] for item in selected} == {"exact", "semantic", "graph"}


def test_operation_questions_prioritize_operation_projection_over_noisy_exact_hits() -> None:
    hits = [
        {"source": "exact", "repo_id": "omx", "label": "src/cli/setup.ts", "score": 9.0},
        {"source": "semantic", "repo_id": "omx", "label": "README policy", "score": 3.0},
        {"source": "operation", "repo_id": "omx", "label": "Team operation", "score": 0.9, "evidence_id": "ev-op"},
    ]

    selected = _question_type_evidence_hits(hits, 3, "operation_flow")

    assert selected[0]["source"] == "operation"


def test_operation_answer_focuses_evidence_on_selected_operation() -> None:
    payload = _deterministic_answer_payload(
        "How does Team operation execute?",
        [
            {
                "source": "operation",
                "repo_id": "omx",
                "label": "Team operation",
                "path": "skills/team/SKILL.md",
                "line_start": 8,
                "line_end": 8,
                "preview": "Team operation path",
                "score": 1.0,
                "evidence_id": "ev-team",
                "metadata": {
                    "operation_id": "team",
                    "nodes": [{"path": "skills/team/SKILL.md", "label": "Team"}],
                    "edges": [],
                    "groups": [],
                    "evidence_ids": ["ev-team"],
                },
            },
            {
                "source": "operation",
                "repo_id": "omx",
                "label": "Ralplan operation",
                "path": "skills/ralplan/SKILL.md",
                "preview": "unrelated",
                "score": 0.5,
                "evidence_id": "ev-ralplan",
                "metadata": {},
            },
        ],
        [],
        {"question_type": "operation_flow"},
    )

    evidence_ids = [item["evidence_id"] for item in payload["_response_evidence"]]
    assert evidence_ids == ["ev-team"]


def test_operation_answer_focuses_graphrag_path_over_noisy_exact_hit() -> None:
    payload = _deterministic_answer_payload(
        "How are Team and Hud connected?",
        [
            {
                "source": "exact",
                "repo_id": "omx",
                "label": "noisy exact",
                "path": "dist/team/monitor.js",
                "preview": "Team summary for HUD monitoring",
                "score": 9.0,
                "evidence_id": "ev-exact",
                "metadata": {},
            },
            {
                "source": "graphrag",
                "repo_id": "omx",
                "label": "Team connects to HUD through monitor state",
                "path": "skills/team/SKILL.md",
                "line_start": 10,
                "line_end": 12,
                "preview": "Team runtime writes state consumed by HUD status rendering.",
                "score": 1.0,
                "evidence_id": "ev-path",
                "metadata": {
                    "nodes": [{"path": "skills/team/SKILL.md", "label": "Team"}],
                    "edges": [],
                    "evidence_ids": ["ev-path"],
                },
            },
        ],
        [],
        {"question_type": "operation_flow"},
    )

    evidence_ids = [item["evidence_id"] for item in payload["_response_evidence"]]
    assert evidence_ids == ["ev-path"]
    assert payload["answer"].startswith("The evidence-backed graph path")
    assert "Key evidence:" not in payload["answer"]


def test_question_classifier_recognizes_ask_taxonomy() -> None:
    assert _classify_question_rule("How does Team operation execute?")["question_type"] == "operation_flow"
    assert _classify_question_rule("What is the Hud skill?")["question_type"] == "definition"
    assert _classify_question_rule("Compare Team and Hud operations")["question_type"] == "comparison"
    assert _classify_question_rule("When was subagent delegation introduced?")["question_type"] == "evolution"
    assert _classify_question_rule("Which files define hooks?")["question_type"] == "source_file"
    assert _classify_question_rule("Tell me something useful")["question_type"] == "general"


def test_retrieval_plan_exposes_primary_fallback_and_skipped_reasons() -> None:
    plan = _build_retrieval_plan("operation_flow", "rule")

    assert plan["primary"] == ["operation", "graph"]
    assert "exact" in plan["fallback"]
    assert all(item["reason"] for item in plan["skipped"])


def test_evolution_plan_does_not_advertise_missing_retriever_as_executable() -> None:
    plan = _build_retrieval_plan("evolution", "rule")

    assert "evolution" not in [*plan["primary"], *plan["fallback"]]
    assert any(item["retriever"] == "evolution" and "not implemented" in item["reason"] for item in plan["skipped"])


def test_evidence_checker_catches_unsupported_entity_claim() -> None:
    claims = [
        {"text": "Team operation is defined in skills/team/SKILL.md", "evidence_ids": ["ev-1"]},
        {"text": "Dragon runtime controls Team operation", "evidence_ids": ["ev-1"]},
    ]
    evidence = [
        {
            "evidence_id": "ev-1",
            "preview": "Team operation is defined by the Team skill.",
            "label": "Team",
            "path": "skills/team/SKILL.md",
            "repo_id": "fixture",
            "source": "exact",
        }
    ]

    checked = _verify_claims(claims, evidence)

    assert checked[0]["supported"] is True
    assert checked[1]["supported"] is False
    assert checked[1]["unsupported_reason"]
