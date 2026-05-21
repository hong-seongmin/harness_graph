from __future__ import annotations

from typing import Any, Literal, cast

from deepagents import SubAgent
from pydantic import BaseModel, Field

SUBAGENT_NAMES = (
    "repo_architecture_analyst",
    "workflow_analyst",
    "evolution_analyst",
    "comparison_analyst",
    "evidence_checker",
    "report_writer",
)

COMPARISON_SUBAGENT_NAMES = (
    "surface_diff_analyst",
    "behavioral_diff_analyst",
    "design_implication_analyst",
    "comparison_evidence_checker",
    "comparison_report_writer",
)

SubagentClaimType = Literal["unique_to_a", "unique_to_b", "shared_different", "shared_same", "quantitative_diff"]
SubagentImplicationKind = Literal["design_intent", "behavioral_diff", "audience_diff", "trade_off", "discoverability"]
SubagentSectionKey = Literal["executive", "architecture", "workflow", "skill_command", "evolution"]


class SubagentComparativeClaim(BaseModel):
    claim_type: SubagentClaimType
    statement: str = Field(..., description="One direct repo-to-repo comparison, not separate repo summaries.")
    implication: str = Field(..., description="A non-tautological reason this difference matters to a harness analyst.")
    implication_kind: SubagentImplicationKind = "discoverability"
    primary_section: SubagentSectionKey = "executive"
    repo_a_evidence_ids: list[str] = Field(default_factory=list)
    repo_b_evidence_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)


class SurfaceDiffFindings(BaseModel):
    findings: list[SubagentComparativeClaim] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class BehavioralDiffFindings(BaseModel):
    findings: list[SubagentComparativeClaim] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class DesignImplicationFindings(BaseModel):
    findings: list[SubagentComparativeClaim] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class EvidenceReviewFindings(BaseModel):
    supported_evidence_ids: list[str] = Field(default_factory=list)
    rejected_claims: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def build_report_subagents(
    tools: list[Any] | None = None,
    model: Any | None = None,
    *,
    report_type: str | None = None,
    models: dict[str, Any] | None = None,
) -> list[SubAgent]:
    if report_type == "comparison":
        return _with_shared_options(_comparison_subagents(), tools=tools, model=model, models=models)
    return _with_shared_options(_default_subagents(), tools=tools, model=model, models=models)


def _default_subagents() -> list[dict[str, Any]]:
    subagents: list[dict[str, Any]] = [
        {
            "name": "repo_architecture_analyst",
            "description": "Maps repository architecture using only cited harnessGraph evidence.",
            "system_prompt": _prompt("architecture map, files, plugins, skills, commands, hooks"),
        },
        {
            "name": "workflow_analyst",
            "description": "Extracts workflow and command flow observations from evidence-backed artifacts.",
            "system_prompt": _prompt("workflow map, workflow steps, command routing, hook execution"),
        },
        {
            "name": "evolution_analyst",
            "description": "Explains git evolution from commit and change-event evidence.",
            "system_prompt": _prompt("git evolution, release notes, changed files, timeline"),
        },
        {
            "name": "comparison_analyst",
            "description": "Compares harness repositories while keeping claims tied to evidence from each repo.",
            "system_prompt": _prompt("similarities, differences, tradeoffs, comparison evidence"),
        },
        {
            "name": "evidence_checker",
            "description": "Rejects or moves unsupported claims when evidence refs are missing.",
            "system_prompt": _prompt("evidence validation, unsupported claims, citation coverage"),
        },
        {
            "name": "report_writer",
            "description": "Writes final human-readable reports with required sections and evidence appendix.",
            "system_prompt": _prompt("clear report writing, required sections, evidence appendix"),
        },
    ]
    return subagents


def _comparison_subagents() -> list[dict[str, Any]]:
    return [
        {
            "name": "surface_diff_analyst",
            "description": "Finds pairwise entity and surface differences between two harness repositories.",
            "system_prompt": _comparison_prompt(
                "Find unique-to-A, unique-to-B, shared-different, shared-same, and quantitative surface differences. "
                "Use find_unique_entities, find_similar_entity_pairs, compare_entity_pair, and count_distribution before writing claims."
            ),
            "response_format": SurfaceDiffFindings,
        },
        {
            "name": "behavioral_diff_analyst",
            "description": "Finds execution, workflow, hook, runtime, agent, and state behavior differences between two harness repositories.",
            "system_prompt": _comparison_prompt(
                "Focus on what behaves differently: activation point, command routing, workflow order, hook/runtime handling, agent spawning, state access, and failure mode. "
                "Do not restate that analysts should inspect different files unless that is the only evidence-backed conclusion."
            ),
            "response_format": BehavioralDiffFindings,
        },
        {
            "name": "design_implication_analyst",
            "description": "Turns evidence-backed surface and behavior differences into bounded design, audience, and trade-off implications.",
            "system_prompt": _comparison_prompt(
                "Classify implications as design_intent, audience_diff, trade_off, behavioral_diff, or discoverability. "
                "Use discoverability only as a last resort. If evidence does not support intent, record a gap instead of guessing."
            ),
            "response_format": DesignImplicationFindings,
        },
        {
            "name": "comparison_evidence_checker",
            "description": "Checks that comparison claims cite valid evidence from the relevant repository side.",
            "system_prompt": _comparison_prompt(
                "Reject claims that lack repo_a_evidence_ids, repo_b_evidence_ids, or artifact_ids. "
                "For absence claims, require evidence sampling counts showing zero evidence for the kind in that repo."
            ),
            "response_format": EvidenceReviewFindings,
        },
        {
            "name": "comparison_report_writer",
            "description": "Writes the final comparison report from pairwise findings without repeating claims across sections.",
            "system_prompt": _comparison_prompt(
                "Synthesize pairwise findings into the requested report schema. "
                "Render each factual claim once in its primary section and use cross-references instead of repeated text."
            ),
        },
    ]


def _with_shared_options(
    subagents: list[dict[str, Any]],
    *,
    tools: list[Any] | None,
    model: Any | None,
    models: dict[str, Any] | None,
) -> list[SubAgent]:
    for subagent in subagents:
        if tools is not None:
            subagent["tools"] = tools
        role_model = models.get(str(subagent.get("name"))) if models else None
        if role_model is not None:
            subagent["model"] = role_model
        elif model is not None:
            subagent["model"] = model
    return cast(list[SubAgent], subagents)


def _prompt(focus: str) -> str:
    return (
        "You are a harnessGraph Deep Agents subagent. "
        f"Focus on {focus}. "
        "Do not access secrets. Do not modify target repositories. "
        "Use only bounded tools and cite evidence markers such as evidence:<id>, artifact:<id>, source:<path>, or commit:<sha>. "
        "If evidence is incomplete, say it is incomplete instead of guessing."
    )


def _comparison_prompt(task: str) -> str:
    return (
        "You are a harnessGraph Deep Agents comparison subagent using cost-aware model routing, so keep the task narrow and tool-grounded. "
        f"{task} "
        "Never summarize repo A and repo B separately as a substitute for comparison. "
        "Every finding must compare both repositories or explicitly state that a surfaced item is unique to one repository. "
        "Every claim must cite valid evidence ids or artifact ids from the provided bundle. "
        "Every implication must be a complete explanatory sentence, not an enum label such as design_intent. "
        "Avoid tautological implications such as 'inspect A path for A and B path for B'. "
        "Do not access secrets and do not modify target repositories."
    )
