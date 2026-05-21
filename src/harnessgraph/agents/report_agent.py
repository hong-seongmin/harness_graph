from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from harnessgraph.agents.evidence_checker import check_report_evidence
from harnessgraph.agents.subagents import build_report_subagents
from harnessgraph.agents.tools import ReportToolbox, ReportToolContext, make_deepagents_tools, redact_secrets
from harnessgraph.artifacts import ArtifactStore
from harnessgraph.db import Artifact, Evidence, Repo, Report
from harnessgraph.embeddings import EmbeddingProvider
from harnessgraph.neo4j_graph import GraphClient

ReportType = Literal["repo_teardown", "workflow_map", "evolution_timeline", "comparison", "onboarding_guide"]
REPORT_TYPES = {"repo_teardown", "workflow_map", "evolution_timeline", "comparison", "onboarding_guide"}
REPORT_EVIDENCE_KIND_PRIORITY = (
    "agent_role",
    "plugin_surface",
    "workflow",
    "workflow_step",
    "skill",
    "command",
    "hook",
    "skill_added",
    "skill_modified",
    "command_added",
    "workflow_added",
    "hook_added",
    "plugin_surface_added",
    "docs_changed",
    "git_change",
    "config",
    "readme",
    "source",
    "concept",
)

COMPARISON_EVIDENCE_FAMILIES: dict[str, set[str]] = {
    "agent_role": {"agent_role", "agentrole"},
    "skill": {"skill", "skill_added", "skill_modified", "skill_changed"},
    "command": {"command", "command_added", "command_modified", "command_changed"},
    "workflow": {"workflow", "workflow_step", "workflow_added", "workflow_modified", "workflow_changed"},
    "hook": {"hook", "hookhandler", "hookevent", "hook_added", "hook_modified", "hook_changed"},
    "plugin_surface": {
        "plugin_surface",
        "plugin_surface_added",
        "plugin_surface_modified",
        "plugin_surface_changed",
    },
    "state": {"statestore", "reads_state", "writes_state", "state"},
    "runtime": {"runtimeoperation", "launches", "injects_context", "runtime"},
    "evolution": {"docs_changed", "git_change", "source_added", "source_modified", "source_changed"},
}

COMPARISON_FAMILY_QUOTA: dict[str, int] = {
    "agent_role": 10,
    "skill": 12,
    "command": 12,
    "workflow": 12,
    "hook": 10,
    "plugin_surface": 8,
    "state": 6,
    "runtime": 6,
    "evolution": 4,
}


class ReportAgentUnavailableError(RuntimeError):
    pass


class ReportAgentRunner(Protocol):
    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict[str, Any], tools: list[Any]) -> str: ...


@dataclass(frozen=True)
class ReportGenerationRequest:
    report_type: ReportType
    repo_ids: list[str]
    title: str | None = None
    prompt: str | None = None


@dataclass(frozen=True)
class ReportGenerationResult:
    report_id: str
    report_type: str
    status: str
    artifact_id: str
    evidence_check_artifact_id: str
    markdown: str
    evidence_check: dict[str, Any]


class StructuredReportClaim(BaseModel):
    text: str = Field(..., description="One evidence-backed report claim.")
    evidence_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)


ComparisonClaimType = Literal[
    "unique_to_a",
    "unique_to_b",
    "shared_different",
    "shared_same",
    "quantitative_diff",
]

ComparisonImplicationKind = Literal[
    "design_intent",
    "behavioral_diff",
    "audience_diff",
    "trade_off",
    "discoverability",
]

ComparisonSectionKey = Literal["executive", "architecture", "workflow", "skill_command", "evolution"]


class StructuredComparativeClaim(BaseModel):
    claim_type: ComparisonClaimType
    statement: str = Field(..., description="A direct comparison between the requested repositories.")
    implication: str = Field(
        default="",
        description=(
            "Why the difference or similarity matters. Defaults empty when a small model omits the field; "
            "quality gates treat that as a hard failure instead of aborting the whole report."
        ),
    )
    implication_kind: ComparisonImplicationKind = Field(
        default="discoverability",
        description="The analytical implication category supported by the linked evidence. Defaults to discoverability when a small model omits the field; quality gates penalize overuse.",
    )
    primary_section: ComparisonSectionKey = Field(
        default="executive",
        description="The report section where this claim should be fully rendered. Defaults to executive when omitted so structured output remains recoverable.",
    )
    repo_a_evidence_ids: list[str] = Field(default_factory=list)
    repo_b_evidence_ids: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)


class RepairedComparativeClaim(BaseModel):
    claim_index: int = Field(..., ge=1)
    claim_type: ComparisonClaimType
    statement: str
    implication: str
    implication_kind: ComparisonImplicationKind


class RepairedComparativeClaimBatch(BaseModel):
    claims: list[RepairedComparativeClaim] = Field(default_factory=list)


class StructuredReportSection(BaseModel):
    heading: Literal[
        "Executive Summary",
        "Architecture Map",
        "Workflow Map",
        "Skill/Command Map",
        "Evolution Analysis",
    ]
    summary: str | None = None
    claims: list[StructuredReportClaim] = Field(default_factory=list)


class StructuredHarnessReport(BaseModel):
    title: str | None = None
    sections: list[StructuredReportSection] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    methodology_notes: str | None = None


class StructuredComparisonSection(BaseModel):
    heading: Literal[
        "Executive Summary",
        "Architecture Comparison",
        "Workflow Comparison",
        "Skill/Command Comparison",
        "Evolution Comparison",
        "Evidence Appendix",
        "Source Appendix",
        "Unsupported Claims",
    ]
    summary: str | None = None
    claims: list[StructuredComparativeClaim] = Field(default_factory=list)


class StructuredComparisonReport(BaseModel):
    title: str | None = None
    sections: list[StructuredComparisonSection] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    methodology_notes: str | None = None


@dataclass(frozen=True)
class ReportAgentContext:
    sessionmaker: async_sessionmaker
    artifact_store: ArtifactStore
    qdrant_client: QdrantClient | None = None
    embedding_provider: EmbeddingProvider | None = None
    qdrant_collection_prefix: str = "harnessgraph"
    neo4j_client: GraphClient | None = None
    model_name: str | None = None
    surface_model_name: str | None = None
    behavior_model_name: str | None = None
    implication_model_name: str | None = None
    writer_model_name: str | None = None
    checker_model_name: str | None = None
    critic_model_name: str | None = None
    agent_mode: str = "deterministic"
    max_evidence_per_repo: int = 80
    max_refinement_rounds: int = 2


class DeepAgentsReportRunner:
    def __init__(self, *, model_name: str | None, subagent_model_names: dict[str, str | None] | None = None) -> None:
        self.model_name = model_name
        self.subagent_model_names = dict(subagent_model_names or {})
        self.last_claim_flow: dict[str, Any] = {}
        self.last_timing: dict[str, Any] = {}

    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict[str, Any], tools: list[Any]) -> str:
        started_at = time.perf_counter()
        timing: dict[str, Any] = {
            "runner": "deepagents",
            "report_type": request.report_type,
            "model": self.model_name or "unset",
            "subagent_models": {key: value for key, value in self.subagent_model_names.items() if value},
            "steps": [],
        }
        self.last_timing = timing

        def record_step(name: str, step_started_at: float, **extra: Any) -> None:
            timing["steps"].append(
                {
                    "name": name,
                    "elapsed_ms": _elapsed_ms(step_started_at),
                    **extra,
                }
            )

        if not self.model_name:
            timing["result"] = "unavailable"
            raise ReportAgentUnavailableError("Deep Agents report generation requires HARNESSGRAPH_REPORT_MODEL.")
        if not os.environ.get("OPENAI_API_KEY"):
            timing["result"] = "unavailable"
            raise ReportAgentUnavailableError("Deep Agents report generation requires OPENAI_API_KEY.")

        import_started_at = time.perf_counter()
        from deepagents import create_deep_agent
        from langchain_openai import ChatOpenAI
        record_step("import_deepagents", import_started_at)

        configure_started_at = time.perf_counter()
        model = ChatOpenAI(model=self.model_name)
        subagent_models = {
            name: ChatOpenAI(model=model_name)
            for name, model_name in self.subagent_model_names.items()
            if model_name and model_name != self.model_name
        }
        response_format = StructuredComparisonReport if request.report_type == "comparison" else StructuredHarnessReport
        record_step("configure_models", configure_started_at, subagent_model_count=len(subagent_models))

        agent_started_at = time.perf_counter()
        agent = create_deep_agent(
            model=model,
            tools=tools,
            subagents=build_report_subagents(
                tools=tools,
                model=model,
                report_type=request.report_type,
                models=subagent_models,
            ),
            system_prompt=REPORT_SYSTEM_PROMPT,
            response_format=response_format,
            skills=_deepagents_skill_paths(request.report_type),
            memory=_deepagents_memory(request.report_type, self.model_name),
        )
        record_step("create_deep_agent", agent_started_at, tool_count=len(tools))

        prompt_started_at = time.perf_counter()
        prompt = _render_agent_prompt(request, evidence_bundle)
        timing["prompt_chars"] = len(prompt)
        record_step("render_prompt", prompt_started_at, prompt_chars=len(prompt))

        try:
            invoke_started_at = time.perf_counter()
            result = await agent.ainvoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": prompt,
                        }
                    ]
                }
            )
            record_step("agent_ainvoke", invoke_started_at)

            render_started_at = time.perf_counter()
            if request.report_type == "comparison":
                structured_comparison = _extract_structured_comparison_report(result)
                if structured_comparison is not None:
                    self.last_claim_flow = _structured_comparison_claim_flow(structured_comparison)
                    rendered = render_structured_comparison_report(structured_comparison, request, evidence_bundle)
                    self.last_claim_flow["rendered_claims"] = len(_extract_comparative_claims(rendered))
                    self.last_claim_flow["rendered_claims_by_section"] = _comparison_claims_by_section(rendered)
                    record_step("extract_and_render_structured", render_started_at, rendered_claims=self.last_claim_flow["rendered_claims"])
                    timing["result"] = "success"
                    return rendered
            else:
                structured = _extract_structured_report(result)
                if structured is not None:
                    rendered = render_structured_report(structured, request, evidence_bundle)
                    record_step("extract_and_render_structured", render_started_at)
                    timing["result"] = "success"
                    return rendered
            text = _extract_agent_text(result)
            record_step("extract_text_fallback", render_started_at, chars=len(text))
            timing["result"] = "success"
            return text
        except asyncio.CancelledError as exc:
            timing["result"] = "cancelled"
            timing["error_type"] = exc.__class__.__name__
            raise
        except Exception as exc:
            timing["result"] = "error"
            timing["error_type"] = exc.__class__.__name__
            raise
        finally:
            timing["elapsed_ms"] = _elapsed_ms(started_at)


class DeterministicReportRunner:
    def __init__(self) -> None:
        self.last_timing: dict[str, Any] = {}

    async def generate(self, *, request: ReportGenerationRequest, evidence_bundle: dict[str, Any], tools: list[Any]) -> str:
        del tools
        started_at = time.perf_counter()
        try:
            return render_deterministic_report(request, evidence_bundle)
        finally:
            self.last_timing = {
                "runner": "deterministic",
                "report_type": request.report_type,
                "result": "success",
                "elapsed_ms": _elapsed_ms(started_at),
            }


REPORT_SYSTEM_PROMPT = (
    "You are harnessGraph's evidence-backed harness analyst. "
    "Return only the requested structured report schema. "
    "ABSOLUTE RULES: every claim must cite at least one evidence_id or artifact_id from the provided evidence bundle; "
    "never invent evidence_ids or artifact_ids; omit sections with no evidence instead of filling prose; "
    "use only the allowed section headings; do not create source evidence; do not modify target repositories; "
    "do not request or reveal secrets. "
    "If a claim cannot be tied to a valid evidence_id, put that text in unsupported_claims."
)

COMPARISON_DEEPAGENTS_MEMORY = (
    "harnessGraph comparison reports must be pairwise. Do not write A summary plus B summary. "
    "Start with differences, shared-but-different surfaces, unique entities, behavior consequences, and trade-offs. "
    "gpt-5-nano is the primary cost-control model; implication, writer, and critic roles may route to gpt-5-mini "
    "when diversity and synthesis quality matter. Critique must not create evidence ids. Use tools and subagents "
    "instead of broad free-form reasoning."
)

COMPARISON_REPORT_SECTIONS = (
    "Executive Summary",
    "Architecture Comparison",
    "Workflow Comparison",
    "Skill/Command Comparison",
    "Evolution Comparison",
    "Evidence Appendix",
    "Source Appendix",
    "Unsupported Claims",
)

COMPARISON_CLAIM_SECTIONS = (
    "Architecture Comparison",
    "Workflow Comparison",
    "Skill/Command Comparison",
    "Evolution Comparison",
)
COMPARISON_MIN_CLAIMS_PER_SECTION = 2
COMPARISON_TOTAL_CLAIM_TARGET = len(COMPARISON_CLAIM_SECTIONS) * COMPARISON_MIN_CLAIMS_PER_SECTION
COMPARISON_FALLBACK_QUALITY_CAP = 60

COMPARISON_IMPLICATION_KINDS = (
    "design_intent",
    "behavioral_diff",
    "audience_diff",
    "trade_off",
    "discoverability",
)

COMPARATIVE_CLAIM_EXAMPLES = (
    {
        "claim_type": "shared_different",
        "implication_kind": "design_intent",
        "statement": (
            "Both repositories expose hook handlers, but repo A packages them under a built runtime surface "
            "while repo B anchors them in an editor plugin surface."
        ),
        "implication": (
            "This suggests repo A optimizes for a distributable CLI/runtime boundary, while repo B optimizes "
            "for in-editor activation where the plugin host is the primary integration point."
        ),
    },
    {
        "claim_type": "shared_different",
        "implication_kind": "behavioral_diff",
        "statement": (
            "Both repositories document worker delegation, but repo A routes delegation through explicit command files "
            "while repo B describes delegation in central agent instructions."
        ),
        "implication": (
            "The command-routed design makes behavior easier to trigger from a named entry point, whereas the central "
            "instruction design makes behavior depend more on the agent reading policy before choosing tools."
        ),
    },
    {
        "claim_type": "unique_to_a",
        "implication_kind": "audience_diff",
        "statement": "Repo A has a release-body workflow surface that is not present in repo B's extracted evidence.",
        "implication": (
            "That unique workflow surface points to maintainers who need release-note automation, not only local "
            "agent execution guidance."
        ),
    },
    {
        "claim_type": "quantitative_diff",
        "implication_kind": "trade_off",
        "statement": "Repo B exposes more agent-role evidence than repo A in the extracted corpus.",
        "implication": (
            "The denser role catalogue can improve delegation specificity, but it also increases the analyst burden "
            "to verify whether roles encode distinct behavior or repeated boilerplate."
        ),
    },
    {
        "claim_type": "shared_same",
        "implication_kind": "discoverability",
        "statement": "Both repositories keep top-level agent instructions in immediately visible documentation files.",
        "implication": (
            "This shared placement reduces first-pass orientation cost because analysts can start from repository-root "
            "guidance before drilling into operation-specific evidence."
        ),
    },
)

REPORT_TEMPLATES: dict[str, dict[str, str]] = {
    "repo_teardown": {
        "purpose": "architecture teardown",
        "executive": "what this harness exposes and how confident the evidence is",
        "architecture": "repo surfaces, plugin boundaries, config, docs, and source entry points",
        "workflow": "workflow phases, hooks, and agent-facing process guidance",
        "skills": "skills, commands, agent roles, and command surfaces",
        "evolution": "git-backed changes and artifact-backed timeline limits",
    },
    "workflow_map": {
        "purpose": "workflow map",
        "executive": "how work moves through the harness",
        "architecture": "surfaces that shape workflow execution",
        "workflow": "ordered phases, steps, hooks, gates, and handoffs",
        "skills": "commands and skills that participate in workflows",
        "evolution": "workflow-related changes visible in evidence",
    },
    "evolution_timeline": {
        "purpose": "evolution timeline",
        "executive": "what changed and how strong the git evidence is",
        "architecture": "architecture areas touched by change events",
        "workflow": "workflow changes visible in git or artifacts",
        "skills": "skill and command changes visible in git or artifacts",
        "evolution": "commit-backed chronology and limitations",
    },
    "onboarding_guide": {
        "purpose": "onboarding guide",
        "executive": "what a new maintainer should inspect first",
        "architecture": "source and documentation landmarks for orientation",
        "workflow": "workflow instructions a maintainer should follow",
        "skills": "skills and command references a maintainer should learn",
        "evolution": "recently changed areas that deserve extra care",
    },
    "comparison": {
        "purpose": "comparison",
        "executive": "where the repositories align and differ",
        "architecture": "surface-level architecture similarities and differences",
        "workflow": "workflow and hook differences",
        "skills": "skill, command, and role surface differences",
        "evolution": "comparative change evidence and limitations",
    },
}


async def generate_report(
    *,
    context: ReportAgentContext,
    request: ReportGenerationRequest,
    runner: ReportAgentRunner | None = None,
    evidence_bundle: dict[str, Any] | None = None,
    generator_fallback_reason: str | None = None,
) -> ReportGenerationResult:
    if request.report_type not in REPORT_TYPES:
        raise ValueError(f"Unsupported report type: {request.report_type}")
    if not request.repo_ids:
        raise ValueError("At least one repo id is required.")
    if request.report_type == "comparison" and len(request.repo_ids) < 2:
        raise ValueError("Comparison reports require at least two repo ids.")

    await _validate_repos(context, request.repo_ids)
    toolbox = ReportToolbox(
        ReportToolContext(
            sessionmaker=context.sessionmaker,
            artifact_store=context.artifact_store,
            qdrant_client=context.qdrant_client,
            embedding_provider=context.embedding_provider,
            qdrant_collection_prefix=context.qdrant_collection_prefix,
            neo4j_client=context.neo4j_client,
        )
    )
    tools = make_deepagents_tools(toolbox)
    if evidence_bundle is None:
        evidence_bundle = await collect_evidence_bundle(context, request.repo_ids)
    selected_runner = runner or _default_runner(context)
    fallback_reason: str | None = generator_fallback_reason
    refinement_failure_reason: str | None = None
    refinement_count = 0
    claim_flow: dict[str, Any] = {}
    try:
        draft = await selected_runner.generate(request=request, evidence_bundle=evidence_bundle, tools=tools)
    except ReportAgentUnavailableError as exc:
        fallback_reason = _report_exception_summary(exc)
        draft = await DeterministicReportRunner().generate(request=request, evidence_bundle=evidence_bundle, tools=tools)
    except Exception as exc:
        fallback_reason = _report_exception_summary(exc)
        draft = await DeterministicReportRunner().generate(request=request, evidence_bundle=evidence_bundle, tools=tools)
    normalized = ensure_report_shape(draft, request, evidence_bundle)
    normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
    if request.report_type == "comparison":
        claim_flow.update(_runner_claim_flow(selected_runner))
        claim_flow["initial_rendered_claims"] = len(_extract_comparative_claims(normalized))
        claim_flow["initial_claims_by_section"] = _comparison_claims_by_section(normalized)
    evidence_check = check_report_evidence(
        normalized,
        valid_markers=evidence_markers(evidence_bundle),
        required_sections=_required_report_sections(request.report_type),
    )
    quality_fallback_reason = None
    if fallback_reason is None:
        quality_fallback_reason = _report_quality_fallback_reason(evidence_check.to_dict(), evidence_bundle, request, normalized)
    max_refinement_rounds = max(0, context.max_refinement_rounds)
    while quality_fallback_reason and fallback_reason is None and refinement_count < max_refinement_rounds:
        refinement_count += 1
        feedback = _comparison_report_quality_feedback(normalized) if request.report_type == "comparison" else []
        feedback = await _augment_comparison_feedback_with_critic(
            feedback,
            markdown=normalized,
            critic_model_name=context.critic_model_name,
        )
        refined_request = replace(
            request,
            prompt=_quality_refinement_prompt(request.prompt, quality_fallback_reason, feedback=feedback),
        )
        try:
            refined_draft = await selected_runner.generate(request=refined_request, evidence_bundle=evidence_bundle, tools=tools)
            refined_normalized = ensure_report_shape(refined_draft, request, evidence_bundle)
            refined_normalized = ensure_comparison_repo_coverage(refined_normalized, request, evidence_bundle)
            refined_check = check_report_evidence(
                refined_normalized,
                valid_markers=evidence_markers(evidence_bundle),
                required_sections=_required_report_sections(request.report_type),
            )
            refined_quality_reason = _report_quality_fallback_reason(refined_check.to_dict(), evidence_bundle, request, refined_normalized)
            refined_flow = {
                "round": refinement_count,
                **_runner_claim_flow(selected_runner),
                "rendered_claims": len(_extract_comparative_claims(refined_normalized)),
                "claims_by_section": _comparison_claims_by_section(refined_normalized),
                "accepted": False,
            }
            if _report_quality_rank(refined_check.to_dict(), refined_normalized) >= _report_quality_rank(evidence_check.to_dict(), normalized):
                normalized = refined_normalized
                evidence_check = refined_check
                quality_fallback_reason = refined_quality_reason
                refined_flow["accepted"] = True
            claim_flow.setdefault("refinement_rounds", []).append(refined_flow)
        except ReportAgentUnavailableError as exc:
            fallback_reason = str(exc)
            draft = await DeterministicReportRunner().generate(request=request, evidence_bundle=evidence_bundle, tools=tools)
            normalized = ensure_report_shape(draft, request, evidence_bundle)
            normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
            evidence_check = check_report_evidence(
                normalized,
                valid_markers=evidence_markers(evidence_bundle),
                required_sections=_required_report_sections(request.report_type),
            )
            quality_fallback_reason = None
        except Exception as exc:
            refinement_failure_reason = _report_exception_summary(exc)
            break
    dropped_degenerate_claim_count = 0
    hard_fail_diagnostics: list[dict[str, Any]] = []
    claim_repair_attempts: list[dict[str, Any]] = []
    if request.report_type == "comparison":
        hard_fail_diagnostics = _hard_fail_comparison_claim_diagnostics(normalized)
        if hard_fail_diagnostics:
            claim_flow["hard_fail_diagnostics_before_repair"] = hard_fail_diagnostics
            repair_model = context.critic_model_name or context.implication_model_name or context.writer_model_name or context.model_name
            normalized, claim_repair_attempts = await _repair_hard_failed_comparison_claims(
                markdown=normalized,
                diagnostics=hard_fail_diagnostics,
                evidence_bundle=evidence_bundle,
                model_name=repair_model,
            )
            if claim_repair_attempts:
                claim_flow["claim_repair_attempts"] = claim_repair_attempts
                accepted_repairs = sum(1 for attempt in claim_repair_attempts if attempt.get("status") == "accepted")
                claim_flow["claim_repairs_accepted"] = accepted_repairs
                if accepted_repairs:
                    normalized = ensure_report_shape(normalized, request, evidence_bundle)
                    normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
                    evidence_check = check_report_evidence(
                        normalized,
                        valid_markers=evidence_markers(evidence_bundle),
                        required_sections=_required_report_sections(request.report_type),
                    )
                    quality_fallback_reason = _report_quality_fallback_reason(
                        evidence_check.to_dict(),
                        evidence_bundle,
                        request,
                        normalized,
                    )
            hard_fail_diagnostics = _hard_fail_comparison_claim_diagnostics(normalized)
            if hard_fail_diagnostics:
                claim_flow["hard_fail_diagnostics_after_repair"] = hard_fail_diagnostics
        soft_warning_diagnostics = _soft_warning_comparison_claim_diagnostics(normalized)
        if soft_warning_diagnostics:
            claim_flow["soft_warning_diagnostics_before_repair"] = soft_warning_diagnostics
        diversity_repair_diagnostics = _diversity_repair_claim_diagnostics(normalized)
        if diversity_repair_diagnostics:
            claim_flow["diversity_repair_diagnostics_before_repair"] = diversity_repair_diagnostics
        repair_diagnostics = _dedupe_claim_diagnostics([*soft_warning_diagnostics, *diversity_repair_diagnostics])
        if repair_diagnostics:
            repair_model = context.critic_model_name or context.implication_model_name or context.writer_model_name or context.model_name
            normalized, soft_repair_attempts = await _repair_hard_failed_comparison_claims(
                markdown=normalized,
                diagnostics=repair_diagnostics,
                evidence_bundle=evidence_bundle,
                model_name=repair_model,
            )
            if soft_repair_attempts:
                claim_flow["soft_warning_repair_attempts"] = soft_repair_attempts
                soft_repairs_accepted = sum(1 for attempt in soft_repair_attempts if attempt.get("status") == "accepted")
                claim_flow["soft_warning_repairs_accepted"] = soft_repairs_accepted
                claim_repair_attempts.extend(soft_repair_attempts)
                if soft_repairs_accepted:
                    normalized = ensure_report_shape(normalized, request, evidence_bundle)
                    normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
                    evidence_check = check_report_evidence(
                        normalized,
                        valid_markers=evidence_markers(evidence_bundle),
                        required_sections=_required_report_sections(request.report_type),
                    )
                    quality_fallback_reason = _report_quality_fallback_reason(
                        evidence_check.to_dict(),
                        evidence_bundle,
                        request,
                        normalized,
                    )
        claim_flow["before_hard_fail_drop"] = len(_extract_comparative_claims(normalized))
        cleaned_normalized, dropped_degenerate_claim_count = _drop_degenerate_comparison_claim_lines(normalized)
        claim_flow["hard_fail_dropped"] = dropped_degenerate_claim_count
        claim_flow["after_hard_fail_drop"] = len(_extract_comparative_claims(cleaned_normalized))
        if dropped_degenerate_claim_count:
            normalized = ensure_report_shape(cleaned_normalized, request, evidence_bundle)
            normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
            evidence_check = check_report_evidence(
                normalized,
                valid_markers=evidence_markers(evidence_bundle),
                required_sections=_required_report_sections(request.report_type),
            )
            quality_fallback_reason = _report_quality_fallback_reason(
                evidence_check.to_dict(),
                evidence_bundle,
                request,
                normalized,
            )
    comparison_claim_scaffold = False
    quality_decisions: list[dict[str, Any]] = []
    if request.report_type == "comparison":
        scaffold = _render_comparison_template(request.title or default_report_title(request), request, evidence_bundle)
        claim_flow["section_claims_before_salvage"] = _comparison_claims_by_section(normalized)
        normalized, quality_decisions = _salvage_comparison_sections(
            draft_markdown=normalized,
            scaffold_markdown=scaffold,
            fallback_reason=quality_fallback_reason,
        )
        normalized = ensure_report_shape(normalized, request, evidence_bundle)
        normalized = ensure_comparison_repo_coverage(normalized, request, evidence_bundle)
        normalized = _strip_executive_count_highlights(normalized)
        claim_flow["section_claims_after_salvage"] = _comparison_claims_by_section(normalized)
        claim_flow["after_salvage"] = len(_extract_comparative_claims(normalized))
        evidence_check = check_report_evidence(
            normalized,
            valid_markers=evidence_markers(evidence_bundle),
            required_sections=_required_report_sections(request.report_type),
        )
        comparison_claim_scaffold = any(
            decision.get("section") in COMPARISON_CLAIM_SECTIONS and decision.get("action") == "scaffolded"
            for decision in quality_decisions
        )
        quality_fallback_reason = None
    evidence_check_payload = evidence_check.to_dict()
    if request.report_type == "comparison":
        claim_flow["final_narrative_claims"] = len(_extract_comparative_claims(evidence_check.checked_markdown))
        evidence_check_payload.update(_comparison_quality_payload(evidence_check.checked_markdown, evidence_bundle))
        evidence_check_payload["claim_flow"] = claim_flow
        evidence_check_payload["deepagents"] = {
            "mode": context.agent_mode,
            "model": context.model_name or "unset",
            "model_routing": _comparison_model_routing(context),
            "estimated_model_cost_usd": _estimate_model_routing_cost_usd(_comparison_model_routing(context)),
            "critic_model": context.critic_model_name or "unset",
            "refinement_count": refinement_count,
            "refinement_rounds": refinement_count,
            "comparison_claim_scaffold": comparison_claim_scaffold,
        }
        if quality_decisions:
            evidence_check_payload["quality_decisions"] = quality_decisions
            evidence_check_payload["section_generation_status"] = _section_generation_status(
                quality_decisions,
                claim_repair_attempts=claim_repair_attempts,
            )
            evidence_check_payload = _apply_section_generation_quality_adjustments(
                evidence_check_payload,
                quality_decisions=quality_decisions,
                dropped_hard_fail_count=dropped_degenerate_claim_count,
                repair_attempts=claim_repair_attempts,
            )
        if hard_fail_diagnostics:
            evidence_check_payload["hard_fail_claim_diagnostics"] = hard_fail_diagnostics
        if claim_repair_attempts:
            evidence_check_payload["claim_repair_attempts"] = claim_repair_attempts
        if refinement_failure_reason:
            evidence_check_payload["quality_warnings"] = [
                *list(evidence_check_payload.get("quality_warnings", [])),
                f"comparison report refinement failed; preserved the previous draft: {refinement_failure_reason}",
            ]
            evidence_check_payload["status"] = "ready_with_quality_warnings"
            evidence_check_payload["deepagents"]["refinement_failure"] = refinement_failure_reason
        if dropped_degenerate_claim_count:
            evidence_check_payload["dropped_degenerate_claim_count"] = dropped_degenerate_claim_count
            evidence_check_payload["quality_warnings"] = [
                *list(evidence_check_payload.get("quality_warnings", [])),
                f"comparison report dropped {dropped_degenerate_claim_count} hard-failed implication claim(s)",
            ]
            evidence_check_payload["status"] = "ready_with_quality_warnings"
        if quality_fallback_reason and fallback_reason is None:
            evidence_check_payload["quality_warnings"] = [
                *list(evidence_check_payload.get("quality_warnings", [])),
                quality_fallback_reason,
            ]
            evidence_check_payload["status"] = "ready_with_quality_warnings"
    if fallback_reason:
        evidence_check_payload["generator_fallback"] = {
            "from": "deepagents",
            "to": "deterministic",
            "reason": fallback_reason,
        }
        if request.report_type == "comparison":
            evidence_check_payload = _apply_comparison_fallback_quality_cap(evidence_check_payload)
    return await persist_report(context, request, evidence_check.checked_markdown, evidence_check_payload)


MAIN_REPORT_SECTIONS = (
    "Executive Summary",
    "Architecture Map",
    "Workflow Map",
    "Skill/Command Map",
    "Evolution Analysis",
)


def _required_report_sections(report_type: ReportType) -> tuple[str, ...] | None:
    if report_type == "comparison":
        return COMPARISON_REPORT_SECTIONS
    return None


def _report_exception_summary(exc: Exception, *, limit: int = 500) -> str:
    text = str(exc).strip()
    if not text:
        return exc.__class__.__name__
    first_line = text.splitlines()[0].strip()
    if len(first_line) > limit:
        return first_line[:limit].rstrip() + "..."
    return first_line


def _elapsed_ms(started_at: float) -> int:
    return int(round((time.perf_counter() - started_at) * 1000))


def build_report_runner(context: ReportAgentContext) -> ReportAgentRunner:
    return _default_runner(context)


def _report_quality_fallback_reason(
    evidence_check: dict[str, Any],
    evidence_bundle: dict[str, Any],
    request: ReportGenerationRequest,
    markdown: str,
) -> str | None:
    if not (_flatten_evidence(evidence_bundle) or _flatten_artifacts(evidence_bundle)):
        return None
    if request.report_type == "comparison":
        comparative_claims = _extract_comparative_claims(markdown)
        if not comparative_claims:
            return "generated comparison report did not contain comparative claims"
        if _contains_count_listing_comparison(markdown):
            return "generated comparison report listed counts instead of comparative claims"
        implication_kinds = [
            str(claim.get("implication_kind"))
            for claim in comparative_claims
            if isinstance(claim.get("implication_kind"), str)
        ]
        if not implication_kinds:
            return "generated comparison report did not classify analytical implication kinds"
        diversity = _comparison_implication_diversity_from_claims(comparative_claims)
        if not diversity["passed"]:
            return "generated comparison report lacks implication diversity"
        if implication_kinds.count("discoverability") > max(2, len(implication_kinds) // 2):
            return "generated comparison report overused discoverability implications"
        claim_quality_issues = [
            issue for issue in _comparison_claim_quality_issues(markdown) if issue.get("severity") == COMPARISON_QUALITY_HARD_FAIL
        ]
        if claim_quality_issues:
            examples = "; ".join(
                f"claim {issue['claim_index']}: {', '.join(issue['issues'][:2])}" for issue in claim_quality_issues[:3]
            )
            return f"generated comparison report had hard-failed implications ({examples})"
    missing_sections = {str(section) for section in evidence_check.get("missing_sections", [])}
    required_main = COMPARISON_REPORT_SECTIONS[:5] if request.report_type == "comparison" else MAIN_REPORT_SECTIONS
    missing_main = [section for section in required_main if section in missing_sections]
    if len(missing_main) >= 2:
        return f"generated report missed required supported sections: {', '.join(missing_main)}"
    supported_count = len(evidence_check.get("supported_claims", []) or [])
    unsupported_count = len(evidence_check.get("unsupported_claims", []) or [])
    if supported_count == 0 and unsupported_count > 0:
        return "generated report contained unsupported claims but no supported claims"
    if unsupported_count > max(12, supported_count * 2):
        return f"generated report had too many unsupported claims ({unsupported_count}) for supported claims ({supported_count})"
    return None


def _salvage_comparison_sections(
    *,
    draft_markdown: str,
    scaffold_markdown: str,
    fallback_reason: str | None,
) -> tuple[str, list[dict[str, Any]]]:
    draft_sections = _split_markdown_sections(draft_markdown)
    scaffold_sections = _split_markdown_sections(scaffold_markdown)
    title = _markdown_title(draft_markdown) or _markdown_title(scaffold_markdown) or "# Comparison Report"
    lines = [title, ""]
    decisions: list[dict[str, Any]] = []

    for heading in COMPARISON_REPORT_SECTIONS:
        if heading not in COMPARISON_REPORT_SECTIONS[:5]:
            body = scaffold_sections.get(heading) or draft_sections.get(heading) or []
            lines.extend([f"## {heading}", "", *body, ""])
            continue

        draft_body = draft_sections.get(heading, [])
        cleaned_body, dropped_count = _drop_weak_comparison_claim_lines(draft_body)
        claims_before = len(_section_comparative_claims(draft_body))
        claims_after = len(_section_comparative_claims(cleaned_body))
        if claims_after > 0:
            action = "dropped_hard_failed_claims" if dropped_count else "kept"
            reason = (
                f"dropped {dropped_count} hard-failed comparative claim(s)"
                if dropped_count
                else "section retained from generated draft"
            )
            body = cleaned_body
        else:
            action = "scaffolded"
            if draft_body and dropped_count:
                reason = f"all {dropped_count} comparative claim(s) failed hard quality checks"
            elif draft_body:
                reason = "draft had no comparative claims for this section"
            else:
                reason = "section missing from generated draft"
            body = scaffold_sections.get(heading) or [
                "- No comparative claim was available for this section in the current evidence bundle. (source:unknown)"
            ]
        decisions.append(
            {
                "section": heading,
                "action": action,
                "reason": reason,
                "global_reason": fallback_reason,
                "dropped_hard_failed_claims": dropped_count,
                "claim_count_before": claims_before,
                "claim_count_after": claims_after if action != "scaffolded" else len(_section_comparative_claims(body)),
            }
        )
        lines.extend([f"## {heading}", "", *body, ""])
    return "\n".join(lines).rstrip() + "\n", decisions


def _section_generation_status(
    quality_decisions: list[dict[str, Any]],
    *,
    claim_repair_attempts: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    repaired_by_section = Counter(
        str(attempt.get("section"))
        for attempt in claim_repair_attempts
        if attempt.get("status") == "accepted" and attempt.get("section")
    )
    statuses: dict[str, dict[str, Any]] = {}
    for decision in quality_decisions:
        section = str(decision.get("section") or "")
        if section not in COMPARISON_CLAIM_SECTIONS:
            continue
        action = str(decision.get("action") or "")
        repaired_count = int(repaired_by_section.get(section, 0))
        if action == "scaffolded":
            status = "scaffolded"
        elif repaired_count:
            status = "repaired"
        else:
            status = "analyzed"
        statuses[section] = {
            "status": status,
            "action": action,
            "reason": decision.get("reason"),
            "claim_count_before": decision.get("claim_count_before"),
            "claim_count_after": decision.get("claim_count_after"),
            "dropped_hard_failed_claims": decision.get("dropped_hard_failed_claims", 0),
            "repaired_claims": repaired_count,
        }
    return statuses


def _apply_section_generation_quality_adjustments(
    payload: dict[str, Any],
    *,
    quality_decisions: list[dict[str, Any]],
    dropped_hard_fail_count: int,
    repair_attempts: list[dict[str, Any]],
) -> dict[str, Any]:
    adjusted = dict(payload)
    scaffold_count = sum(
        1
        for decision in quality_decisions
        if decision.get("section") in COMPARISON_CLAIM_SECTIONS and decision.get("action") == "scaffolded"
    )
    repaired_count = sum(1 for attempt in repair_attempts if attempt.get("status") == "accepted")
    repaired_hard_count = sum(
        1
        for attempt in repair_attempts
        if attempt.get("status") == "accepted"
        and str(attempt.get("repair_severity") or COMPARISON_QUALITY_HARD_FAIL) == COMPARISON_QUALITY_HARD_FAIL
    )
    repaired_soft_count = sum(
        1
        for attempt in repair_attempts
        if attempt.get("status") == "accepted"
        and str(attempt.get("repair_severity") or "") == COMPARISON_QUALITY_SOFT_WARN
    )
    section_penalty = min(36, scaffold_count * 12)
    dropped_penalty = min(30, dropped_hard_fail_count * 5)
    repair_credit = min(section_penalty + dropped_penalty, repaired_count * 3)
    penalty = max(0, section_penalty + dropped_penalty - repair_credit)
    if penalty:
        raw_score = adjusted.get("quality_score")
        current_score = int(raw_score) if isinstance(raw_score, int) else 0
        adjusted["quality_score"] = max(0, current_score - penalty)
        score_breakdown = dict(adjusted.get("score_breakdown") or {})
        score_breakdown["section_generation_penalty"] = penalty
        score_breakdown["section_scaffold_count"] = scaffold_count
        score_breakdown["dropped_hard_fail_count"] = dropped_hard_fail_count
        score_breakdown["claim_repair_credit"] = repair_credit
        score_breakdown["pre_section_generation_quality_score"] = current_score
        adjusted["score_breakdown"] = score_breakdown
    warnings = [str(value) for value in adjusted.get("quality_warnings", []) if isinstance(value, str)]
    notes = [str(value) for value in adjusted.get("quality_notes", []) if isinstance(value, str)]
    failed_repair_count = sum(1 for attempt in repair_attempts if attempt.get("status") != "accepted")
    if scaffold_count:
        warnings.append(
            f"comparison report used deterministic scaffold content for {scaffold_count} section(s)"
        )
    if dropped_hard_fail_count:
        warnings.append(
            f"comparison report removed {dropped_hard_fail_count} hard-failed claim(s) after repair attempts"
        )
    if failed_repair_count:
        warnings.append(f"comparison report had {failed_repair_count} unsuccessful claim repair attempt(s)")
    if repaired_hard_count:
        notes.append(f"comparison report repaired {repaired_hard_count} hard-failed claim(s) before final rendering")
    if repaired_soft_count:
        notes.append(f"comparison report repaired {repaired_soft_count} claim(s) needing review before final rendering")
    adjusted["quality_warnings"] = list(dict.fromkeys(warnings))
    adjusted["quality_notes"] = list(dict.fromkeys(notes))
    if warnings and adjusted.get("status") == "ready":
        adjusted["status"] = "ready_with_quality_warnings"
    if not warnings and adjusted.get("status") == "ready_with_quality_warnings":
        adjusted["status"] = "ready"
    return adjusted


def _markdown_title(markdown: str) -> str | None:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return line.strip()
    return None


def _split_markdown_sections(markdown: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in markdown.splitlines():
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            current = match.group(1).strip()
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return {heading: _trim_blank_lines(lines) for heading, lines in sections.items()}


def _strip_executive_count_highlights(markdown: str) -> str:
    lines: list[str] = []
    current: str | None = None
    for line in markdown.splitlines():
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            current = match.group(1).strip()
        if current == "Executive Summary" and "claim-level comparison point" in line and "contains" in line:
            continue
        if current == "Executive Summary" and _parse_comparative_claim_line(line.strip()):
            continue
        lines.append(line)
    return "\n".join(lines).rstrip() + "\n"


def _trim_blank_lines(lines: list[str]) -> list[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def _section_comparative_claims(lines: list[str]) -> list[dict[str, Any]]:
    return [claim for line in lines if (claim := _parse_comparative_claim_line(line.strip()))]


def _comparison_claims_by_section(markdown: str) -> dict[str, int]:
    sections = _split_markdown_sections(markdown)
    return {
        section: len(_section_comparative_claims(sections.get(section, [])))
        for section in COMPARISON_CLAIM_SECTIONS
    }


def _runner_claim_flow(runner: ReportAgentRunner) -> dict[str, Any]:
    raw = getattr(runner, "last_claim_flow", None)
    return dict(raw) if isinstance(raw, dict) else {}


def _structured_comparison_claim_flow(report: StructuredComparisonReport) -> dict[str, Any]:
    claims_by_section = {section: 0 for section in COMPARISON_REPORT_SECTIONS[:5]}
    claims_by_all_section = {section: 0 for section in COMPARISON_REPORT_SECTIONS}
    seen: set[str] = set()
    duplicate_count = 0
    total = 0
    non_rendered_claim_details: list[dict[str, Any]] = []
    for section in report.sections:
        heading = str(section.heading)
        section_claim_count = len(section.claims)
        total += section_claim_count
        if heading in claims_by_all_section:
            claims_by_all_section[heading] += section_claim_count
        else:
            claims_by_all_section[heading] = section_claim_count
        if heading in claims_by_section:
            claims_by_section[heading] += section_claim_count
        for claim in section.claims:
            normalized = _normalize_claim_statement(claim.statement)
            if normalized and normalized in seen:
                duplicate_count += 1
            if normalized:
                seen.add(normalized)
            if heading not in COMPARISON_REPORT_SECTIONS[:5]:
                non_rendered_claim_details.append(
                    {
                        "section": heading,
                        "claim_type": claim.claim_type,
                        "implication_kind": claim.implication_kind,
                        "primary_section": claim.primary_section,
                        "statement": _truncate_for_metadata(claim.statement, 300),
                    }
                )
    core_total = sum(claims_by_all_section.get(section, 0) for section in COMPARISON_CLAIM_SECTIONS)
    render_eligible_total = sum(claims_by_all_section.get(section, 0) for section in COMPARISON_REPORT_SECTIONS[:5])
    non_rendered_by_section = {
        section: count
        for section, count in claims_by_all_section.items()
        if section not in COMPARISON_REPORT_SECTIONS[:5] and count
    }
    non_rendered_total = sum(non_rendered_by_section.values())
    return {
        # Legacy field: total claim objects emitted by DeepAgents across every structured section.
        "deepagents_structured_claims": total,
        "deepagents_structured_claims_total": total,
        "deepagents_structured_core_claims": core_total,
        "deepagents_structured_render_eligible_claims": render_eligible_total,
        "deepagents_structured_non_rendered_claims": non_rendered_total,
        "deepagents_structured_claims_by_section": claims_by_section,
        "deepagents_structured_claims_by_all_section": claims_by_all_section,
        "deepagents_structured_non_rendered_claims_by_section": non_rendered_by_section,
        "deepagents_structured_non_rendered_claim_details": non_rendered_claim_details[:12],
        "deepagents_duplicate_claims": duplicate_count,
    }


def _drop_weak_comparison_claim_lines(lines: list[str]) -> tuple[list[str], int]:
    output: list[str] = []
    dropped = 0
    for line in lines:
        claim = _parse_comparative_claim_line(line.strip())
        if claim and _claim_has_hard_fail(claim):
            dropped += 1
            continue
        output.append(line)
    return _trim_blank_lines(output), dropped


def _comparison_claim_records(markdown: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    current_section = "Preamble"
    claim_index = 0
    for line_number, line in enumerate(markdown.splitlines()):
        heading_match = re.match(r"^##\s+(.+?)\s*$", line)
        if heading_match:
            current_section = heading_match.group(1).strip()
            continue
        claim = _parse_comparative_claim_line(line.strip())
        if not claim:
            continue
        claim_index += 1
        issue_details = _claim_quality_issues_for_claim(claim)
        records.append(
            {
                "claim_index": claim_index,
                "line_number": line_number,
                "section": current_section,
                "line": line.strip(),
                "claim": claim,
                "issue_details": issue_details,
                "issues": [str(issue.get("reason")) for issue in issue_details],
                "severity": _max_issue_severity(issue_details) if issue_details else COMPARISON_QUALITY_INFO,
            }
        )
    return records


def _hard_fail_comparison_claim_diagnostics(markdown: str) -> list[dict[str, Any]]:
    return _comparison_claim_diagnostics(markdown, severities={COMPARISON_QUALITY_HARD_FAIL})


def _soft_warning_comparison_claim_diagnostics(markdown: str) -> list[dict[str, Any]]:
    return _comparison_claim_diagnostics(
        markdown,
        severities={COMPARISON_QUALITY_SOFT_WARN},
        limit=COMPARISON_SOFT_REPAIR_BUDGET,
    )


def _diversity_repair_claim_diagnostics(markdown: str) -> list[dict[str, Any]]:
    diversity = _comparison_implication_diversity(markdown)
    if diversity["passed"] or not diversity["claim_count"]:
        return []
    distribution = {
        str(kind): int(count or 0)
        for kind, count in (diversity.get("kind_distribution") or {}).items()
    }
    overused_kind = max(distribution, key=lambda kind: distribution.get(kind, 0), default="")
    if not overused_kind:
        return []
    target_kinds = _diversity_target_kinds(diversity)
    diagnostics: list[dict[str, Any]] = []
    for record in _comparison_claim_records(markdown):
        claim = record["claim"]
        if claim.get("implication_kind") != overused_kind:
            continue
        if not (claim.get("evidence_ids") or claim.get("artifact_ids")):
            continue
        diagnostics.append(
            {
                "claim_index": record["claim_index"],
                "section": record["section"],
                "line_number": record["line_number"],
                "claim_type": claim.get("claim_type"),
                "implication_kind": claim.get("implication_kind"),
                "statement": _truncate_for_metadata(str(claim.get("statement") or ""), 500),
                "implication": _truncate_for_metadata(str(claim.get("implication") or ""), 500),
                "evidence_ids": list(claim.get("evidence_ids") or []),
                "artifact_ids": list(claim.get("artifact_ids") or []),
                "issues": [
                    str(diversity["warning"]),
                    f"Reframe this claim toward: {', '.join(target_kinds)}",
                ],
                "issue_details": [
                    {
                        "reason": str(diversity["warning"]),
                        "severity": COMPARISON_QUALITY_SOFT_WARN,
                    }
                ],
                "severity": COMPARISON_QUALITY_SOFT_WARN,
                "quality_score": 4,
                "suggested_target_kinds": target_kinds,
                "line": _truncate_for_metadata(str(record.get("line") or ""), 1000),
            }
        )
        if len(diagnostics) >= COMPARISON_SOFT_REPAIR_BUDGET:
            break
    return diagnostics


def _dedupe_claim_diagnostics(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_claim: dict[int, dict[str, Any]] = {}
    for diagnostic in diagnostics:
        raw_claim_index = diagnostic.get("claim_index")
        if raw_claim_index is None:
            continue
        try:
            claim_index = int(raw_claim_index)
        except (TypeError, ValueError):
            continue
        previous = by_claim.get(claim_index)
        if previous is None:
            by_claim[claim_index] = diagnostic
            continue
        previous_issues = [str(issue) for issue in previous.get("issues", [])]
        merged_issues = [*previous_issues, *[str(issue) for issue in diagnostic.get("issues", [])]]
        previous["issues"] = list(dict.fromkeys(merged_issues))
        previous_details = list(previous.get("issue_details") or [])
        previous["issue_details"] = [*previous_details, *list(diagnostic.get("issue_details") or [])]
        if diagnostic.get("suggested_target_kinds"):
            previous["suggested_target_kinds"] = diagnostic.get("suggested_target_kinds")
    return list(by_claim.values())[:COMPARISON_SOFT_REPAIR_BUDGET]


def _comparison_claim_diagnostics(
    markdown: str,
    *,
    severities: set[str],
    limit: int | None = None,
) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    for record in _comparison_claim_records(markdown):
        if record.get("severity") not in severities:
            continue
        claim = record["claim"]
        diagnostics.append(
            {
                "claim_index": record["claim_index"],
                "section": record["section"],
                "line_number": record["line_number"],
                "claim_type": claim.get("claim_type"),
                "implication_kind": claim.get("implication_kind"),
                "statement": _truncate_for_metadata(str(claim.get("statement") or ""), 500),
                "implication": _truncate_for_metadata(str(claim.get("implication") or ""), 500),
                "evidence_ids": list(claim.get("evidence_ids") or []),
                "artifact_ids": list(claim.get("artifact_ids") or []),
                "issues": list(record.get("issues") or []),
                "issue_details": list(record.get("issue_details") or []),
                "severity": record.get("severity"),
                "quality_score": _claim_quality_score_from_issues(record.get("issue_details") or []),
                "line": _truncate_for_metadata(str(record.get("line") or ""), 1000),
            }
        )
        if limit is not None and len(diagnostics) >= limit:
            break
    return diagnostics


async def _repair_hard_failed_comparison_claims(
    *,
    markdown: str,
    diagnostics: list[dict[str, Any]],
    evidence_bundle: dict[str, Any],
    model_name: str | None,
) -> tuple[str, list[dict[str, Any]]]:
    if not diagnostics or not model_name or not os.environ.get("OPENAI_API_KEY"):
        return markdown, []
    repairable = [
        diagnostic
        for diagnostic in diagnostics[:8]
        if diagnostic.get("evidence_ids") or diagnostic.get("artifact_ids")
    ]
    if not repairable:
        return markdown, []
    try:
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(model=model_name, temperature=0).with_structured_output(RepairedComparativeClaimBatch)
        response = await model.ainvoke(
            [
                {
                    "role": "system",
                    "content": (
                        "You repair individual harnessGraph comparison claims. "
                        "Return only the requested structured repair batch. "
                        "Do not create, remove, or rename evidence ids. "
                        "Rewrite only statement, implication, implication_kind, and claim_type when needed. "
                        "Every implication must be a complete explanatory sentence of at least 8 words. "
                        "For claims marked as soft warnings, add concrete analytical information instead of merely paraphrasing the statement."
                    ),
                },
                {
                    "role": "user",
                    "content": _claim_repair_prompt(repairable, evidence_bundle),
                },
            ]
        )
        batch = (
            response
            if isinstance(response, RepairedComparativeClaimBatch)
            else RepairedComparativeClaimBatch.model_validate(response)
        )
    except Exception as exc:
        return markdown, [
            {
                "status": "repair_failed",
                "reason": _report_exception_summary(exc),
                "claim_count": len(repairable),
            }
        ]

    records = {int(record["claim_index"]): record for record in _comparison_claim_records(markdown)}
    diagnostics_by_claim: dict[int, dict[str, Any]] = {}
    for diagnostic in repairable:
        try:
            diagnostics_by_claim[int(diagnostic["claim_index"])] = diagnostic
        except (KeyError, TypeError, ValueError):
            continue
    valid_evidence_ids = _valid_evidence_ids(evidence_bundle)
    valid_artifact_ids = _valid_artifact_ids(evidence_bundle)
    lines = markdown.splitlines()
    attempts: list[dict[str, Any]] = []
    for repaired in batch.claims:
        record = records.get(repaired.claim_index)
        if not record:
            attempts.append(
                {
                    "claim_index": repaired.claim_index,
                    "status": "rejected",
                    "reason": "claim index not present in current draft",
                }
            )
            continue
        claim = dict(record["claim"])
        repaired_line = _render_repaired_comparative_claim_line(
            repaired,
            original_claim=claim,
            valid_evidence_ids=valid_evidence_ids,
            valid_artifact_ids=valid_artifact_ids,
        )
        parsed = _parse_comparative_claim_line(repaired_line.strip())
        if parsed is None:
            attempts.append(
                {
                    "claim_index": repaired.claim_index,
                    "section": record.get("section"),
                    "status": "rejected",
                    "reason": "repair did not render as a comparative claim",
                }
            )
            continue
        issues = _claim_quality_issues_for_claim(parsed)
        if any(issue.get("severity") == COMPARISON_QUALITY_HARD_FAIL for issue in issues):
            attempts.append(
                {
                    "claim_index": repaired.claim_index,
                    "section": record.get("section"),
                    "status": "rejected",
                    "reason": "repair still has hard-fail quality issues",
                    "issues": [str(issue.get("reason")) for issue in issues],
                }
            )
            continue
        diagnostic = diagnostics_by_claim.get(repaired.claim_index, {})
        original_issues = list(diagnostic.get("issue_details") or record.get("issue_details") or [])
        original_severity = str(diagnostic.get("severity") or record.get("severity") or COMPARISON_QUALITY_INFO)
        if original_severity != COMPARISON_QUALITY_HARD_FAIL and not _claim_repair_improves_quality(
            original_issues,
            issues,
        ):
            attempts.append(
                {
                    "claim_index": repaired.claim_index,
                    "section": record.get("section"),
                    "status": "rejected_no_improvement",
                    "reason": "repair did not improve the claim quality score",
                    "original_issues": [str(issue.get("reason")) for issue in original_issues],
                    "issues": [str(issue.get("reason")) for issue in issues],
                    "repair_severity": original_severity,
                }
            )
            continue
        line_number = int(record["line_number"])
        if 0 <= line_number < len(lines):
            lines[line_number] = repaired_line
            attempts.append(
                {
                    "claim_index": repaired.claim_index,
                    "section": record.get("section"),
                    "status": "accepted",
                    "implication_kind": repaired.implication_kind,
                    "original_issues": list(record.get("issues") or []),
                    "repair_severity": original_severity,
                    "remaining_issues": [str(issue.get("reason")) for issue in issues],
                }
            )
    if not any(attempt.get("status") == "accepted" for attempt in attempts):
        return markdown, attempts
    return "\n".join(lines).rstrip() + "\n", attempts


def _claim_repair_prompt(diagnostics: list[dict[str, Any]], evidence_bundle: dict[str, Any]) -> str:
    lines = [
        "Repair the following comparative claims.",
        "Keep claim_index values exactly.",
        "Use the existing evidence/artifact markers; do not invent ids.",
        "Prefer behavioral_diff, audience_diff, or trade_off when the claim text supports those kinds.",
        "If a claim only compresses or rephrases the statement, rewrite the implication so it explains operational consequence, audience, or trade-off.",
        "",
        "Claims needing repair:",
    ]
    for diagnostic in diagnostics:
        lines.extend(
            [
                f"- claim_index: {diagnostic.get('claim_index')}",
                f"  section: {diagnostic.get('section')}",
                f"  severity: {diagnostic.get('severity')}",
                f"  claim_type: {diagnostic.get('claim_type')}",
                f"  current implication_kind: {diagnostic.get('implication_kind')}",
                f"  suggested target kinds: {diagnostic.get('suggested_target_kinds')}",
                f"  statement: {diagnostic.get('statement')}",
                f"  implication: {diagnostic.get('implication')}",
                f"  issues: {diagnostic.get('issues')}",
                f"  evidence_ids: {diagnostic.get('evidence_ids')}",
                f"  artifact_ids: {diagnostic.get('artifact_ids')}",
                "",
            ]
        )
    lines.extend(["Evidence context:", *_repair_evidence_context_lines(diagnostics, evidence_bundle)])
    return "\n".join(lines).strip()


def _repair_evidence_context_lines(diagnostics: list[dict[str, Any]], evidence_bundle: dict[str, Any]) -> list[str]:
    evidence_by_id = {str(item.get("evidence_id")): item for item in _flatten_evidence(evidence_bundle) if item.get("evidence_id")}
    artifact_by_id = {str(item.get("artifact_id")): item for item in _flatten_artifacts(evidence_bundle) if item.get("artifact_id")}
    wanted_evidence = {
        str(evidence_id)
        for diagnostic in diagnostics
        for evidence_id in diagnostic.get("evidence_ids", [])
        if evidence_id
    }
    wanted_artifacts = {
        str(artifact_id)
        for diagnostic in diagnostics
        for artifact_id in diagnostic.get("artifact_ids", [])
        if artifact_id
    }
    lines: list[str] = []
    for evidence_id in sorted(wanted_evidence)[:16]:
        item = evidence_by_id.get(evidence_id)
        if not item:
            continue
        lines.append(
            f"- evidence:{evidence_id} repo:{item.get('repo_id')} kind:{_evidence_kind(item)} source:{_source_location(item)}"
        )
        snippet = item.get("snippet")
        if isinstance(snippet, str) and snippet.strip():
            for snippet_line in snippet.splitlines()[:4]:
                lines.append(f"  {snippet_line}")
    for artifact_id in sorted(wanted_artifacts)[:8]:
        item = artifact_by_id.get(artifact_id)
        if not item:
            continue
        lines.append(
            f"- artifact:{artifact_id} repo:{item.get('repo_id')} kind:{item.get('kind')} sha256:{item.get('sha256')}"
        )
    return lines or ["- no evidence context available beyond the original markers"]


def _render_repaired_comparative_claim_line(
    repaired: RepairedComparativeClaim,
    *,
    original_claim: dict[str, Any],
    valid_evidence_ids: set[str],
    valid_artifact_ids: set[str],
) -> str:
    evidence_ids = [
        str(evidence_id)
        for evidence_id in original_claim.get("evidence_ids", [])
        if str(evidence_id) in valid_evidence_ids
    ]
    artifact_ids = [
        str(artifact_id)
        for artifact_id in original_claim.get("artifact_ids", [])
        if str(artifact_id) in valid_artifact_ids
    ]
    markers = ", ".join([f"evidence:{evidence_id}" for evidence_id in evidence_ids[:6]] + [f"artifact:{artifact_id}" for artifact_id in artifact_ids[:4]])
    marker_suffix = f" ({markers})" if markers else ""
    return (
        f"- **{repaired.claim_type}**: {repaired.statement.rstrip('.')}. "
        f"Implication ({repaired.implication_kind}): {repaired.implication.rstrip('.')}.{marker_suffix}"
    )


def _truncate_for_metadata(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"


def _quality_refinement_prompt(existing_prompt: str | None, reason: str, *, feedback: list[dict[str, Any]] | None = None) -> str:
    base = existing_prompt.strip() if existing_prompt else ""
    feedback_lines = ""
    if feedback:
        feedback_lines = "\n".join(
            (
                f"- Claim {item.get('claim_index')}: {', '.join(str(issue) for issue in item.get('issues', [])[:4])}. "
                f"Statement: {item.get('statement')}. Current implication: {item.get('implication')}."
            )
            for item in feedback[:8]
        )
    return (
        f"{base}\n\n"
        "QUALITY REFINEMENT REQUIRED:\n"
        f"- Previous draft issue: {reason}\n"
        f"{feedback_lines}\n"
        "- Rewrite with stronger pairwise comparison, not deterministic count listings.\n"
        "- Every implication must be a complete explanatory sentence of at least 8 words.\n"
        "- Never use an enum label such as design_intent, behavioral_diff, audience_diff, trade_off, or discoverability as the implication body.\n"
        "- Do not merely relabel a design_intent claim; rewrite the implication sentence so it actually explains the selected kind.\n"
        "- Use behavioral_diff for consequences in execution, activation, workflow, or contributor behavior.\n"
        "- Use audience_diff for differences in who the harness is optimized for or how different tool users encounter it.\n"
        "- Use trade_off when one design gains specificity, centralization, flexibility, portability, or reuse at a cost.\n"
        "- Use design_intent only when the implication explains why the project appears to choose that design.\n"
        "- If evidence only supports navigation, label it discoverability and explain the navigation consequence.\n"
        "- For reports with 5 or more comparative claims, use at least three distinct implication kinds where evidence permits.\n"
        "- Aim for at least two direct comparative claims in Architecture, Workflow, Skill/Command, and Evolution when evidence permits.\n"
        "- Do not add Executive Summary count lines such as 'Workflow Comparison contains N claim-level comparison points'.\n"
        "- Do not repeat the same claim in multiple sections; use primary_section to choose one home.\n"
        "- If evidence only supports discoverability, keep that claim but do not overuse discoverability.\n"
    ).strip()


def _supported_claim_count(evidence_check: dict[str, Any]) -> int:
    supported = evidence_check.get("supported_claims")
    return len(supported) if isinstance(supported, list) else 0


def _report_quality_rank(evidence_check: dict[str, Any], markdown: str) -> tuple[int, int, int, int, int, int, int]:
    issue_counts = _comparison_issue_counts(markdown)
    diversity = _comparison_implication_diversity(markdown)
    section_coverage = _comparison_section_coverage(markdown)
    return (
        int(section_coverage["covered"]),
        -len(section_coverage.get("sections_below_target") or []),
        int(diversity["distinct_kind_count"]),
        -issue_counts["hard_fail"],
        -issue_counts["soft_warn"],
        _supported_claim_count(evidence_check),
        len(_extract_comparative_claims(markdown)),
    )


async def _augment_comparison_feedback_with_critic(
    feedback: list[dict[str, Any]],
    *,
    markdown: str,
    critic_model_name: str | None,
) -> list[dict[str, Any]]:
    if not feedback or not critic_model_name or not os.environ.get("OPENAI_API_KEY"):
        return feedback
    try:
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(model=critic_model_name, temperature=0)
        response = await model.ainvoke(
            [
                {
                    "role": "system",
                    "content": (
                        "You are a terse harnessGraph comparison critic. "
                        "Return plain text feedback only. Do not invent evidence ids. "
                        "When diversity is weak, propose concrete reframings that keep the existing evidence markers."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Review only the weak implication issues below. For each, give one concrete rewrite instruction. "
                        "If the issue is report-level implication diversity, choose 2-3 existing claims and propose "
                        "a target kind plus a one-sentence implication rewrite. Prefer behavioral_diff, audience_diff, "
                        "or trade_off when supported by the claim text. Do not rewrite the full report.\n\n"
                        f"Weak issues: {feedback[:8]}\n\nReport excerpt:\n{markdown[:6000]}"
                    ),
                },
            ]
        )
        content = getattr(response, "content", "")
        if isinstance(content, str) and content.strip():
            return [
                *feedback,
                {
                    "claim_index": "critic",
                    "claim_type": "critic_feedback",
                    "implication_kind": "critic",
                    "statement": "gpt-4.1-nano critic feedback",
                    "implication": content.strip()[:2000],
                    "issues": [content.strip()[:2000]],
                    "quality_score": 0,
                },
            ]
    except Exception:
        return feedback
    return feedback


def _contains_count_listing_comparison(markdown: str) -> bool:
    lowered = markdown.lower()
    count_listing_markers = (
        "matching evidence records for this comparison area",
        "representative source is",
        "currently exposes evidence kinds",
    )
    return any(marker in lowered for marker in count_listing_markers)


COMPARISON_QUALITY_HARD_FAIL = "hard_fail"
COMPARISON_QUALITY_SOFT_WARN = "soft_warn"
COMPARISON_QUALITY_INFO = "info"
COMPARISON_SOFT_REPAIR_BUDGET = 4

QUALITY_TOKEN_STOPWORDS = {
    "about",
    "against",
    "also",
    "and",
    "are",
    "because",
    "between",
    "both",
    "but",
    "can",
    "for",
    "from",
    "has",
    "have",
    "how",
    "into",
    "its",
    "more",
    "not",
    "only",
    "or",
    "other",
    "repo",
    "repositories",
    "repository",
    "same",
    "should",
    "than",
    "that",
    "the",
    "their",
    "this",
    "through",
    "while",
    "with",
}


def _comparison_claim_quality_issues(markdown: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index, claim in enumerate(_extract_comparative_claims(markdown), start=1):
        issue_details = _claim_quality_issues_for_claim(claim)
        claim_issues = [str(issue["reason"]) for issue in issue_details]
        if not claim_issues:
            continue
        issues.append(
            {
                "claim_index": index,
                "claim_type": claim.get("claim_type"),
                "implication_kind": claim.get("implication_kind"),
                "statement": claim.get("statement"),
                "implication": claim.get("implication"),
                "issues": claim_issues,
                "issue_details": issue_details,
                "severity": _max_issue_severity(issue_details),
                "quality_score": _claim_quality_score_from_issues(issue_details),
            }
        )
    return issues


def _comparison_report_quality_feedback(markdown: str) -> list[dict[str, Any]]:
    feedback = list(_comparison_claim_quality_issues(markdown))
    diversity = _comparison_implication_diversity(markdown)
    if not diversity["passed"] and diversity["claim_count"]:
        target_kinds = _diversity_target_kinds(diversity)
        feedback.append(
            {
                "claim_index": "report",
                "claim_type": "implication_diversity",
                "implication_kind": "report_level",
                "statement": f"Implication kind distribution: {diversity['kind_distribution']}",
                "implication": diversity["warning"],
                "issues": [
                    diversity["warning"],
                    f"Reframe suitable claims toward: {', '.join(target_kinds)}",
                ],
                "issue_details": [
                    {
                        "reason": str(diversity["warning"]),
                        "severity": COMPARISON_QUALITY_HARD_FAIL,
                    }
                ],
                "severity": COMPARISON_QUALITY_HARD_FAIL,
                "quality_score": 1,
                "diversity": diversity,
                "suggested_target_kinds": target_kinds,
            }
        )
    return feedback


def _claim_quality_issue_labels(claim: dict[str, Any]) -> list[str]:
    return [str(issue["reason"]) for issue in _claim_quality_issues_for_claim(claim)]


def _claim_quality_issues_for_claim(claim: dict[str, Any]) -> list[dict[str, str]]:
    statement = str(claim.get("statement") or "")
    implication = str(claim.get("implication") or "")
    implication_kind = str(claim.get("implication_kind") or "")
    normalized_implication = _normalize_labelish_text(implication)
    normalized_kind = _normalize_labelish_text(implication_kind)
    issues: list[dict[str, str]] = []
    if not normalized_implication:
        issues.append(_quality_issue("implication is empty", COMPARISON_QUALITY_HARD_FAIL))
    if normalized_kind and normalized_implication == normalized_kind:
        issues.append(_quality_issue("implication repeats the enum label", COMPARISON_QUALITY_HARD_FAIL))
    if len(_word_tokens(implication)) < 8:
        issues.append(_quality_issue("implication is too short", COMPARISON_QUALITY_HARD_FAIL))
    if not (claim.get("evidence_ids") or claim.get("artifact_ids")):
        issues.append(_quality_issue("claim has no linked evidence or artifact", COMPARISON_QUALITY_HARD_FAIL))
    if normalized_implication and _statement_equivalent_implication(statement, implication):
        issues.append(_quality_issue("implication repeats the statement", COMPARISON_QUALITY_HARD_FAIL))
    if _ngram_jaccard(statement, implication) > 0.55:
        issues.append(_quality_issue("implication has excessive lexical overlap with the statement", COMPARISON_QUALITY_SOFT_WARN))
    if _path_repetition_without_new_information(statement, implication):
        issues.append(_quality_issue("implication repeats source paths without new information", COMPARISON_QUALITY_SOFT_WARN))
    if _low_information_gain(statement, implication):
        issues.append(_quality_issue("implication adds little information beyond the statement", COMPARISON_QUALITY_SOFT_WARN))
    if _compressed_restatement_implication(statement, implication):
        issues.append(_quality_issue("implication compresses the statement instead of explaining impact", COMPARISON_QUALITY_SOFT_WARN))
    return issues


def _quality_issue(reason: str, severity: str) -> dict[str, str]:
    return {"reason": reason, "severity": severity}


def _max_issue_severity(issues: list[dict[str, str]]) -> str:
    severities = {str(issue.get("severity")) for issue in issues}
    if COMPARISON_QUALITY_HARD_FAIL in severities:
        return COMPARISON_QUALITY_HARD_FAIL
    if COMPARISON_QUALITY_SOFT_WARN in severities:
        return COMPARISON_QUALITY_SOFT_WARN
    return COMPARISON_QUALITY_INFO


def _claim_quality_score_from_issues(issues: list[dict[str, str]]) -> int:
    score = 5
    for issue in issues:
        severity = issue.get("severity")
        if severity == COMPARISON_QUALITY_HARD_FAIL:
            score -= 3
        elif severity == COMPARISON_QUALITY_SOFT_WARN:
            score -= 1
    return max(1, score)


def _claim_repair_improves_quality(
    original_issues: list[dict[str, str]],
    repaired_issues: list[dict[str, str]],
) -> bool:
    original_score = _claim_quality_score_from_issues(original_issues)
    repaired_score = _claim_quality_score_from_issues(repaired_issues)
    if repaired_score > original_score:
        return True
    original_counts = Counter(str(issue.get("severity") or COMPARISON_QUALITY_INFO) for issue in original_issues)
    repaired_counts = Counter(str(issue.get("severity") or COMPARISON_QUALITY_INFO) for issue in repaired_issues)
    if repaired_counts[COMPARISON_QUALITY_HARD_FAIL] < original_counts[COMPARISON_QUALITY_HARD_FAIL]:
        return True
    return repaired_counts[COMPARISON_QUALITY_SOFT_WARN] < original_counts[COMPARISON_QUALITY_SOFT_WARN]


def _claim_has_hard_fail(claim: dict[str, Any]) -> bool:
    return any(issue.get("severity") == COMPARISON_QUALITY_HARD_FAIL for issue in _claim_quality_issues_for_claim(claim))


def _normalize_labelish_text(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


def _word_tokens(value: str) -> list[str]:
    return re.findall(r"[a-z][a-z0-9]+", value.lower())


def _content_tokens(value: str) -> set[str]:
    return {token for token in _word_tokens(_strip_paths(value)) if token not in QUALITY_TOKEN_STOPWORDS and len(token) > 2}


def _content_token_stems(value: str) -> set[str]:
    return {_quality_token_stem(token) for token in _content_tokens(value)}


def _quality_token_stem(token: str) -> str:
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("s"):
        return token[:-1]
    return token


def _ngram_jaccard(left: str, right: str, *, n: int = 3) -> float:
    left_tokens = _word_tokens(left)
    right_tokens = _word_tokens(right)
    if len(left_tokens) < n or len(right_tokens) < n:
        return 0.0
    left_grams = {tuple(left_tokens[index : index + n]) for index in range(len(left_tokens) - n + 1)}
    right_grams = {tuple(right_tokens[index : index + n]) for index in range(len(right_tokens) - n + 1)}
    if not left_grams or not right_grams:
        return 0.0
    return len(left_grams & right_grams) / len(left_grams | right_grams)


def _strip_paths(value: str) -> str:
    return re.sub(r"[\w./-]+\.[A-Za-z0-9]+(?::\d+(?:-\d+)?)?", " ", value)


def _statement_equivalent_implication(statement: str, implication: str) -> bool:
    normalized_statement = _normalize_labelish_text(statement)
    normalized_implication = _normalize_labelish_text(implication)
    if not normalized_statement or not normalized_implication:
        return False
    if normalized_implication == normalized_statement:
        return True
    implication_tokens = set(_word_tokens(implication))
    if not implication_tokens:
        return False
    statement_tokens = set(_word_tokens(statement))
    return implication_tokens.issubset(statement_tokens) and len(implication_tokens) >= 8


def _path_repetition_without_new_information(statement: str, implication: str) -> bool:
    statement_paths = set(re.findall(r"[\w./-]+\.[A-Za-z0-9]+(?::\d+(?:-\d+)?)?", statement))
    if not statement_paths:
        return False
    implication_paths = set(re.findall(r"[\w./-]+\.[A-Za-z0-9]+(?::\d+(?:-\d+)?)?", implication))
    if not statement_paths.issubset(implication_paths):
        return False
    return len(_content_tokens(implication) - _content_tokens(statement)) < 3


def _low_information_gain(statement: str, implication: str) -> bool:
    implication_tokens = _content_token_stems(implication)
    if len(implication_tokens) < 4:
        return True
    return len(implication_tokens - _content_token_stems(statement)) < 2


def _compressed_restatement_implication(statement: str, implication: str) -> bool:
    implication_word_count = len(_word_tokens(implication))
    if implication_word_count < 6 or implication_word_count > 14:
        return False
    normalized = _normalize_labelish_text(implication)
    if re.match(r"^differences? in how\b", normalized):
        return True
    if re.match(r"^different\b.+\b(reflect|reflects|show|shows|suggest|suggests|indicate|indicates)\b", normalized):
        return True
    if re.match(r"^trade offs? between\b", normalized):
        return True
    statement_tokens = _content_token_stems(statement)
    implication_tokens = _content_token_stems(implication)
    if not statement_tokens or not implication_tokens:
        return False
    shared_count = len(statement_tokens & implication_tokens)
    new_count = len(implication_tokens - statement_tokens)
    return (
        implication_word_count <= 12
        and shared_count >= 2
        and new_count <= 3
        and not _has_explanatory_clause(implication)
    )


def _has_explanatory_clause(value: str) -> bool:
    normalized = _normalize_labelish_text(value)
    return bool(
        re.search(
            r"\b(because|therefore|thereby|so|enables?|causes?|requires?|reduces?|increases?|changes?|forces?|allows?|rather than|at the cost of|as a result)\b",
            normalized,
        )
    )


def _drop_degenerate_comparison_claim_lines(markdown: str) -> tuple[str, int]:
    output: list[str] = []
    dropped = 0
    for line in markdown.splitlines():
        claim = _parse_comparative_claim_line(line.strip())
        if claim and _claim_has_hard_fail(claim):
            dropped += 1
            continue
        output.append(line)
    return "\n".join(output).strip() + "\n", dropped


def _comparison_quality_payload(markdown: str, evidence_bundle: dict[str, Any]) -> dict[str, Any]:
    comparative_claims = _extract_comparative_claims(markdown)
    claim_quality = _comparison_claim_quality_issues(markdown)
    issue_counts = _issue_counts_from_claim_quality(claim_quality)
    hard_fail_count = issue_counts[COMPARISON_QUALITY_HARD_FAIL]
    soft_warn_count = issue_counts[COMPARISON_QUALITY_SOFT_WARN]
    diversity = _comparison_implication_diversity_from_claims(comparative_claims)
    warnings: list[str] = []
    if not comparative_claims:
        warnings.append("comparison report contains no comparative claims")
    if _contains_count_listing_comparison(markdown):
        warnings.append("comparison report contains count-listing language")
    implication_kinds = [
        str(claim.get("implication_kind"))
        for claim in comparative_claims
        if isinstance(claim.get("implication_kind"), str)
    ]
    if not diversity["passed"] and diversity["warning"]:
        warnings.append(str(diversity["warning"]))
    if implication_kinds.count("discoverability") > max(2, len(implication_kinds) // 2):
        warnings.append("comparison report overuses discoverability implications")
    duplicate_count = _duplicate_claim_count(comparative_claims)
    if duplicate_count:
        warnings.append(f"comparison report repeats {duplicate_count} normalized claim statements")
    if hard_fail_count:
        warnings.append(f"comparison report contains {hard_fail_count} hard-failed implication claim(s)")
    if soft_warn_count:
        warnings.append(f"comparison report contains {soft_warn_count} claim(s) needing review")
    section_coverage = _comparison_section_coverage(markdown)
    if section_coverage["total_claims"] < section_coverage["total_claim_target"]:
        warnings.append(
            f"comparison report has {section_coverage['total_claims']}/{section_coverage['total_claim_target']} target comparative claims"
        )
    if section_coverage["sections_below_target"]:
        warnings.append(
            "comparison report has fewer than "
            f"{section_coverage['min_claims_per_section']} comparative claims in: "
            f"{', '.join(section_coverage['sections_below_target'])}"
        )
    quality_score = _comparison_quality_score(
        comparative_claims,
        warnings,
        hard_fail_count=hard_fail_count,
        soft_warn_count=soft_warn_count,
        diversity=diversity,
        section_coverage=section_coverage,
    )
    source_appendix_rows = [
        line
        for line in _split_markdown_sections(markdown).get("Source Appendix", [])
        if line.strip().startswith("- evidence:")
    ]
    return {
        "report_quality_schema_version": 4,
        "comparative_claims": comparative_claims,
        "narrative_claim_count": len(comparative_claims),
        "appendix_supported_count": len(source_appendix_rows),
        "claim_quality": claim_quality,
        "hard_failed_implication_count": hard_fail_count,
        "soft_warning_implication_count": soft_warn_count,
        "degenerate_implication_count": hard_fail_count,
        "implication_kinds": implication_kinds,
        "implication_kind_distribution": diversity["kind_distribution"],
        "implication_diversity": diversity,
        "section_coverage": section_coverage,
        "quality_issue_counts": issue_counts,
        "sampling_summary": _comparison_sampling_summary(evidence_bundle),
        "quality_score": quality_score,
        "score_breakdown": _comparison_score_breakdown(
            comparative_claims,
            warnings,
            hard_fail_count=hard_fail_count,
            soft_warn_count=soft_warn_count,
            diversity=diversity,
            section_coverage=section_coverage,
        ),
        "quality_warnings": warnings,
        "quality_notes": [],
    }


def _duplicate_claim_count(comparative_claims: list[dict[str, Any]]) -> int:
    seen: set[str] = set()
    duplicates = 0
    for claim in comparative_claims:
        normalized = _normalize_claim_statement(str(claim.get("statement") or claim.get("text") or ""))
        if not normalized:
            continue
        if normalized in seen:
            duplicates += 1
        seen.add(normalized)
    return duplicates


def _issue_counts_from_claim_quality(claim_quality: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        COMPARISON_QUALITY_HARD_FAIL: 0,
        COMPARISON_QUALITY_SOFT_WARN: 0,
        COMPARISON_QUALITY_INFO: 0,
    }
    for claim in claim_quality:
        severity = str(claim.get("severity") or COMPARISON_QUALITY_INFO)
        counts[severity if severity in counts else COMPARISON_QUALITY_INFO] += 1
    return counts


def _comparison_issue_counts(markdown: str) -> dict[str, int]:
    return _issue_counts_from_claim_quality(_comparison_claim_quality_issues(markdown))


def _comparison_section_coverage(markdown: str) -> dict[str, Any]:
    by_section = _comparison_claims_by_section(markdown)
    required = COMPARISON_CLAIM_SECTIONS
    covered = sum(1 for count in by_section.values() if count > 0)
    total_claims = sum(by_section.values())
    sections_below_target = [
        section for section, count in by_section.items() if count < COMPARISON_MIN_CLAIMS_PER_SECTION
    ]
    return {
        "covered": covered,
        "required": len(required),
        "ratio": round(covered / len(required), 3) if required else 1.0,
        "claims_by_section": by_section,
        "missing_sections": [section for section, count in by_section.items() if count == 0],
        "sections_below_target": sections_below_target,
        "min_claims_per_section": COMPARISON_MIN_CLAIMS_PER_SECTION,
        "total_claims": total_claims,
        "total_claim_target": COMPARISON_TOTAL_CLAIM_TARGET,
        "target_met": total_claims >= COMPARISON_TOTAL_CLAIM_TARGET and not sections_below_target,
    }


def _comparison_implication_diversity(markdown: str) -> dict[str, Any]:
    return _comparison_implication_diversity_from_claims(_extract_comparative_claims(markdown))


def _comparison_implication_diversity_from_claims(comparative_claims: list[dict[str, Any]]) -> dict[str, Any]:
    kinds = [
        str(claim.get("implication_kind"))
        for claim in comparative_claims
        if isinstance(claim.get("implication_kind"), str) and str(claim.get("implication_kind"))
    ]
    distribution: dict[str, int] = {kind: 0 for kind in COMPARISON_IMPLICATION_KINDS}
    for kind in kinds:
        distribution[kind] = distribution.get(kind, 0) + 1
    distinct_count = sum(1 for count in distribution.values() if count > 0)
    required_count = _required_implication_kind_count(len(kinds))
    passed = required_count == 0 or distinct_count >= required_count
    warning = ""
    if not passed:
        if distinct_count == 1:
            used_kind = next((kind for kind, count in distribution.items() if count > 0), "one implication kind")
            warning = (
                f"Report leans on {used_kind} only; behavioral, audience, or trade-off implications are missing."
            )
        else:
            warning = (
                f"Report uses {distinct_count}/{required_count} required implication kinds; add behavioral, audience, or trade-off framing where evidence supports it."
            )
    return {
        "claim_count": len(kinds),
        "kind_distribution": distribution,
        "distinct_kind_count": distinct_count,
        "required_distinct_kind_count": required_count,
        "passed": passed,
        "warning": warning,
        "target_kinds": _diversity_target_kinds_from_distribution(distribution),
    }


def _required_implication_kind_count(claim_count: int) -> int:
    if claim_count >= 5:
        return 3
    if claim_count >= 3:
        return 2
    return 0


def _diversity_target_kinds(diversity: dict[str, Any]) -> list[str]:
    distribution = diversity.get("kind_distribution")
    if not isinstance(distribution, dict):
        return ["behavioral_diff", "audience_diff", "trade_off"]
    return _diversity_target_kinds_from_distribution({str(key): int(value or 0) for key, value in distribution.items()})


def _diversity_target_kinds_from_distribution(distribution: dict[str, int]) -> list[str]:
    priority = ("behavioral_diff", "audience_diff", "trade_off", "discoverability", "design_intent")
    return [kind for kind in priority if distribution.get(kind, 0) == 0][:3]


def _comparison_quality_score(
    comparative_claims: list[dict[str, Any]],
    warnings: list[str],
    *,
    hard_fail_count: int = 0,
    soft_warn_count: int = 0,
    diversity: dict[str, Any] | None = None,
    section_coverage: dict[str, Any] | None = None,
) -> int:
    if not comparative_claims:
        return 0
    kinds = {str(claim.get("implication_kind")) for claim in comparative_claims if claim.get("implication_kind")}
    claim_types = {str(claim.get("claim_type")) for claim in comparative_claims if claim.get("claim_type")}
    evidence_backed = sum(1 for claim in comparative_claims if claim.get("evidence_ids") or claim.get("artifact_ids"))
    diversity_penalty = _comparison_diversity_penalty(diversity or _comparison_implication_diversity_from_claims(comparative_claims))
    coverage_penalty = _comparison_section_coverage_penalty(section_coverage)
    claim_count_penalty = _comparison_claim_count_penalty(section_coverage)
    score = 40
    score += min(25, len(kinds) * 6)
    score += min(20, len(claim_types) * 4)
    score += min(15, round((evidence_backed / len(comparative_claims)) * 15))
    score -= min(35, len(warnings) * 8)
    score -= diversity_penalty
    score -= coverage_penalty
    score -= claim_count_penalty
    score -= min(30, hard_fail_count * 12)
    score -= min(15, soft_warn_count * 3)
    return max(0, min(100, score))


def _apply_comparison_fallback_quality_cap(payload: dict[str, Any]) -> dict[str, Any]:
    capped_payload = dict(payload)
    raw_score = capped_payload.get("quality_score")
    original_score = int(raw_score) if isinstance(raw_score, int) else 0
    capped_payload["quality_score"] = min(original_score, COMPARISON_FALLBACK_QUALITY_CAP)
    score_breakdown = dict(capped_payload.get("score_breakdown") or {})
    score_breakdown["fallback_cap_applied"] = True
    score_breakdown["fallback_quality_cap"] = COMPARISON_FALLBACK_QUALITY_CAP
    score_breakdown["uncapped_quality_score"] = original_score
    capped_payload["score_breakdown"] = score_breakdown
    warning = (
        "DeepAgents report generation fell back to a deterministic comparison; "
        f"quality score is capped at {COMPARISON_FALLBACK_QUALITY_CAP}."
    )
    warnings = [str(value) for value in capped_payload.get("quality_warnings", []) if isinstance(value, str)]
    if warning not in warnings:
        warnings.append(warning)
    capped_payload["quality_warnings"] = warnings
    if capped_payload.get("status") == "ready":
        capped_payload["status"] = "ready_with_quality_warnings"
    return capped_payload


def _comparison_score_breakdown(
    comparative_claims: list[dict[str, Any]],
    warnings: list[str],
    *,
    hard_fail_count: int,
    soft_warn_count: int,
    diversity: dict[str, Any] | None = None,
    section_coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not comparative_claims:
        return {"base": 0, "implication_diversity": 0, "claim_type_diversity": 0, "evidence_backed": 0, "penalties": 0}
    kinds = {str(claim.get("implication_kind")) for claim in comparative_claims if claim.get("implication_kind")}
    claim_types = {str(claim.get("claim_type")) for claim in comparative_claims if claim.get("claim_type")}
    evidence_backed = sum(1 for claim in comparative_claims if claim.get("evidence_ids") or claim.get("artifact_ids"))
    resolved_diversity = diversity or _comparison_implication_diversity_from_claims(comparative_claims)
    return {
        "base": 40,
        "implication_diversity": min(25, len(kinds) * 6),
        "implication_diversity_required": resolved_diversity["required_distinct_kind_count"],
        "implication_diversity_distinct": resolved_diversity["distinct_kind_count"],
        "claim_type_diversity": min(20, len(claim_types) * 4),
        "evidence_backed": min(15, round((evidence_backed / len(comparative_claims)) * 15)),
        "warning_penalty": min(35, len(warnings) * 8),
        "diversity_penalty": _comparison_diversity_penalty(resolved_diversity),
        "section_coverage_penalty": _comparison_section_coverage_penalty(section_coverage),
        "claim_count_penalty": _comparison_claim_count_penalty(section_coverage),
        "hard_fail_penalty": min(30, hard_fail_count * 12),
        "soft_warning_penalty": min(15, soft_warn_count * 3),
    }


def _comparison_diversity_penalty(diversity: dict[str, Any]) -> int:
    required = int(diversity.get("required_distinct_kind_count") or 0)
    distinct = int(diversity.get("distinct_kind_count") or 0)
    if required <= 0 or distinct >= required:
        return 0
    return min(18, (required - distinct) * 9)


def _comparison_claim_count_penalty(section_coverage: dict[str, Any] | None) -> int:
    if not section_coverage:
        return 0
    target = int(section_coverage.get("total_claim_target") or 0)
    total = int(section_coverage.get("total_claims") or 0)
    if target <= 0 or total >= target:
        return 0
    return min(24, (target - total) * 4)


def _comparison_section_coverage_penalty(section_coverage: dict[str, Any] | None) -> int:
    if not section_coverage:
        return 0
    missing = len(section_coverage.get("missing_sections") or [])
    below_target = len(section_coverage.get("sections_below_target") or [])
    return min(28, missing * 8 + below_target * 4)


def _extract_comparative_claims(markdown: str) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for line in markdown.splitlines():
        parsed = _parse_comparative_claim_line(line.strip())
        if parsed:
            claims.append(parsed)
    return claims


def _parse_comparative_claim_line(stripped: str) -> dict[str, Any] | None:
    valid_types = {"unique_to_a", "unique_to_b", "shared_different", "shared_same", "quantitative_diff"}
    if not stripped.startswith("- **"):
        return None
    prefix, _, rest = stripped.partition("**:")
    claim_type = prefix.removeprefix("- **").strip()
    if claim_type not in valid_types:
        return None
    text = rest.strip()
    statement = text
    implication = ""
    implication_kind = _extract_implication_kind(stripped)
    match = re.search(
        r"^(?P<statement>.*?)\s+Implication\s*\((?P<kind>[a-z_]+)\):\s*(?P<implication>.*?)(?:\s+\((?P<markers>(?:evidence|artifact):[^)]*)\))?$",
        text,
    )
    if match:
        statement = match.group("statement").strip().rstrip(".")
        implication_kind = match.group("kind")
        implication = match.group("implication").strip().rstrip(".")
    return {
        "claim_type": claim_type,
        "text": text,
        "statement": statement,
        "implication": implication,
        "implication_kind": implication_kind,
        "evidence_ids": [match.removeprefix("evidence:") for match in _marker_matches(stripped, "evidence")],
        "artifact_ids": [match.removeprefix("artifact:") for match in _marker_matches(stripped, "artifact")],
    }


def _extract_implication_kind(text: str) -> str | None:
    match = re.search(r"Implication\s*\(([a-z_]+)\):", text)
    return match.group(1) if match else None


def _marker_matches(text: str, prefix: str) -> list[str]:
    return re.findall(rf"{prefix}:[A-Za-z0-9._:/#-]+", text)


def _comparison_sampling_summary(evidence_bundle: dict[str, Any]) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for repo in _bundle_repos(evidence_bundle):
        sampling = repo.get("evidence_sampling")
        diagnostics = sampling.get("comparison_selection_diagnostics") if isinstance(sampling, dict) else None
        summary.append(
            {
                "repo_id": repo.get("repo_id"),
                "total_evidence_count": sampling.get("total_evidence_count") if isinstance(sampling, dict) else len(repo.get("evidence", [])),
                "selected_evidence_count": sampling.get("selected_evidence_count") if isinstance(sampling, dict) else len(repo.get("evidence", [])),
                "selected_counts_by_kind": sampling.get("selected_counts_by_kind", {}) if isinstance(sampling, dict) else {},
                "selected_counts_by_family": diagnostics.get("selected_counts_by_family", {}) if isinstance(diagnostics, dict) else {},
                "dominant_family": diagnostics.get("dominant_family") if isinstance(diagnostics, dict) else None,
                "dominant_family_ratio": diagnostics.get("dominant_family_ratio") if isinstance(diagnostics, dict) else None,
            }
        )
    return summary


MODEL_PRICE_USD_PER_1M_TOKENS: dict[str, tuple[float, float]] = {
    "gpt-5-nano": (0.05, 0.40),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.4-mini": (0.75, 4.50),
}

COMPARISON_MODEL_TOKEN_BUDGETS: dict[str, tuple[int, int]] = {
    "orchestrator": (20_000, 2_000),
    "surface_diff_analyst": (8_000, 1_200),
    "behavioral_diff_analyst": (8_000, 1_200),
    "design_implication_analyst": (10_000, 1_500),
    "comparison_evidence_checker": (4_000, 800),
    "comparison_report_writer": (10_000, 2_500),
    "critic": (6_000, 1_000),
}


def _comparison_subagent_model_names(context: ReportAgentContext) -> dict[str, str | None]:
    base_model = context.model_name
    return {
        "surface_diff_analyst": context.surface_model_name or base_model,
        "behavioral_diff_analyst": context.behavior_model_name or base_model,
        "design_implication_analyst": context.implication_model_name or base_model,
        "comparison_evidence_checker": context.checker_model_name or base_model,
        "comparison_report_writer": context.writer_model_name or base_model,
    }


def _comparison_model_routing(context: ReportAgentContext) -> dict[str, str]:
    base_model = context.model_name or "unset"
    routing = {"orchestrator": base_model}
    routing.update({role: model or base_model for role, model in _comparison_subagent_model_names(context).items()})
    routing["critic"] = context.critic_model_name or "unset"
    return routing


def _estimate_model_routing_cost_usd(model_routing: dict[str, str]) -> float:
    total = 0.0
    for role, model_name in model_routing.items():
        token_budget = COMPARISON_MODEL_TOKEN_BUDGETS.get(role)
        prices = MODEL_PRICE_USD_PER_1M_TOKENS.get(model_name)
        if token_budget is None or prices is None:
            continue
        input_tokens, output_tokens = token_budget
        input_price, output_price = prices
        total += (input_tokens / 1_000_000) * input_price
        total += (output_tokens / 1_000_000) * output_price
    return round(total, 4)


def _default_runner(context: ReportAgentContext) -> ReportAgentRunner:
    if context.agent_mode == "deepagents":
        return DeepAgentsReportRunner(
            model_name=context.model_name,
            subagent_model_names=_comparison_subagent_model_names(context),
        )
    return DeterministicReportRunner()


def _deepagents_skill_paths(report_type: str) -> list[str]:
    if report_type != "comparison":
        return []
    skill_dir = Path(__file__).resolve().parents[1] / "resources" / "deepagents" / "comparison"
    return [str(skill_dir)] if (skill_dir / "SKILL.md").is_file() else []


def _deepagents_memory(report_type: str, model_name: str | None) -> list[str]:
    if report_type != "comparison":
        return []
    del model_name
    memory_file = Path(__file__).resolve().parents[1] / "resources" / "deepagents" / "comparison" / "AGENTS.md"
    return [str(memory_file)] if memory_file.is_file() else []


async def collect_evidence_bundle(context: ReportAgentContext, repo_ids: list[str], *, max_evidence_per_repo: int | None = None) -> dict[str, Any]:
    max_items = max_evidence_per_repo if max_evidence_per_repo is not None else context.max_evidence_per_repo
    raw_repos: list[dict[str, Any]] = []
    async with context.sessionmaker() as session:
        for repo_id in repo_ids:
            repo = await session.get(Repo, repo_id)
            if repo is None:
                continue
            evidence_result = await session.scalars(
                select(Evidence)
                .where(Evidence.repo_id == repo_id)
                .order_by(Evidence.evidence_kind, Evidence.source_path, Evidence.start_line)
            )
            artifacts_result = await session.scalars(
                select(Artifact).where(Artifact.repo_id == repo_id).order_by(Artifact.created_at.desc()).limit(20)
            )
            all_evidence = list(evidence_result)
            artifact_items = [
                {
                    "artifact_id": artifact.artifact_id,
                    "kind": artifact.kind,
                    "media_type": artifact.media_type,
                    "sha256": artifact.sha256,
                    "run_id": artifact.run_id,
                }
                for artifact in artifacts_result
            ]
            raw_repos.append({"repo": repo, "all_evidence": all_evidence, "artifacts": artifact_items})

    comparison_mode = len(raw_repos) >= 2
    selected_by_repo = (
        _comparison_aware_evidence_by_repo(raw_repos, max_items)
        if comparison_mode
        else {str(raw["repo"].repo_id): _stratified_evidence(raw["all_evidence"], max_items) for raw in raw_repos}
    )
    repos: list[dict[str, Any]] = []
    for raw in raw_repos:
        repo = raw["repo"]
        all_evidence = raw["all_evidence"]
        selected_evidence = selected_by_repo.get(str(repo.repo_id), [])
        sampling_summary = _evidence_sampling_summary(
            all_evidence,
            selected_evidence,
            max_items,
            selection_strategy="comparison family-quota selection with paired diff-first fill"
            if comparison_mode
            else "deterministic evidence-kind priority with source-path ordering",
        )
        if comparison_mode:
            sampling_summary["comparison_selection_diagnostics"] = _comparison_selection_diagnostics(
                raw_repos,
                str(repo.repo_id),
                selected_evidence,
            )
        repos.append(
            {
                "repo_id": repo.repo_id,
                "display_name": repo.display_name,
                "read_only": repo.read_only,
                "evidence": [_evidence_item(evidence, repo_path=Path(repo.local_path)) for evidence in selected_evidence],
                "evidence_sampling": sampling_summary,
                "artifacts": raw["artifacts"],
            }
        )
    return {"schema_version": 1, "repo_ids": repo_ids, "repos": repos}


def _comparison_aware_evidence_by_repo(raw_repos: list[dict[str, Any]], max_items: int) -> dict[str, list[Evidence]]:
    selected: dict[str, list[Evidence]] = {str(raw["repo"].repo_id): [] for raw in raw_repos}
    seen: dict[str, set[str]] = {repo_id: set() for repo_id in selected}
    by_repo_family: dict[str, dict[str, list[Evidence]]] = {}
    by_repo_family_key: dict[str, dict[str, dict[str, Evidence]]] = {}
    for raw in raw_repos:
        repo_id = str(raw["repo"].repo_id)
        by_family: dict[str, list[Evidence]] = {}
        by_family_key: dict[str, dict[str, Evidence]] = {}
        for evidence in raw["all_evidence"]:
            family = _comparison_family(evidence.evidence_kind)
            by_family.setdefault(family, []).append(evidence)
            key = _comparison_evidence_key(evidence)
            # Keep the earliest source-ordered record as the representative for
            # this comparison key. The query already orders evidence by
            # kind/path/line, so setdefault gives stable behavior without
            # repeatedly scanning large lists.
            by_family_key.setdefault(family, {}).setdefault(key, evidence)
        by_repo_family[repo_id] = by_family
        by_repo_family_key[repo_id] = by_family_key

    quotas = _scaled_comparison_family_quotas(max_items)
    for family, quota in quotas.items():
        if quota <= 0:
            continue
        for repo_id in selected:
            candidates = by_repo_family.get(repo_id, {}).get(family, [])
            ranked = _rank_comparison_family_candidates(
                repo_id,
                family,
                candidates,
                by_repo_family_key,
            )
            for evidence in ranked[:quota]:
                _add_selected_evidence(selected, seen, repo_id, evidence, max_items)

    # Fill any remaining room with families that are underrepresented in the
    # current bundle. This keeps the prompt broad while still making rare
    # one-sided surfaces visible for unique_to_a/unique_to_b claims.
    family_order = list(COMPARISON_FAMILY_QUOTA)
    for repo_id in selected:
        while len(selected[repo_id]) < max_items:
            current_counts = Counter(_comparison_family(evidence.evidence_kind) for evidence in selected[repo_id])
            candidate_added = False
            ranked_families = sorted(
                family_order,
                key=lambda family: (
                    current_counts.get(family, 0),
                    family_order.index(family),
                ),
            )
            for family in ranked_families:
                family_cap = _comparison_family_dominance_limit(max_items, quotas.get(family, 0))
                if current_counts.get(family, 0) >= family_cap:
                    continue
                candidates = by_repo_family.get(repo_id, {}).get(family, [])
                ranked = _rank_comparison_family_candidates(repo_id, family, candidates, by_repo_family_key)
                for evidence in ranked:
                    if _add_selected_evidence(selected, seen, repo_id, evidence, max_items):
                        candidate_added = True
                        break
                if candidate_added or len(selected[repo_id]) >= max_items:
                    break
            if not candidate_added:
                break

    for raw in raw_repos:
        repo_id = str(raw["repo"].repo_id)
        if len(selected[repo_id]) >= max_items:
            selected[repo_id] = selected[repo_id][:max_items]
            continue
        remaining = [evidence for evidence in _stratified_evidence(raw["all_evidence"], max_items) if evidence.evidence_id not in seen[repo_id]]
        for evidence in remaining:
            family = _comparison_family(evidence.evidence_kind)
            counts = Counter(_comparison_family(item.evidence_kind) for item in selected[repo_id])
            family_cap = _comparison_family_dominance_limit(max_items, quotas.get(family, 0))
            if len(counts) >= 3 and counts.get(family, 0) >= family_cap:
                continue
            if not _add_selected_evidence(selected, seen, repo_id, evidence, max_items):
                break
    return selected


def _scaled_comparison_family_quotas(max_items: int) -> dict[str, int]:
    if max_items <= 0:
        return {family: 0 for family in COMPARISON_FAMILY_QUOTA}
    total = sum(COMPARISON_FAMILY_QUOTA.values())
    if max_items >= total:
        return dict(COMPARISON_FAMILY_QUOTA)
    quotas: dict[str, int] = {}
    remaining = max_items
    ordered = list(COMPARISON_FAMILY_QUOTA.items())
    for index, (family, quota) in enumerate(ordered):
        families_left = len(ordered) - index
        if remaining <= 0:
            quotas[family] = 0
            continue
        if remaining < families_left:
            quotas[family] = 1 if index < remaining else 0
            continue
        scaled = max(1, round((quota / total) * max_items))
        take = min(quota, scaled, remaining - (families_left - 1))
        quotas[family] = take
        remaining -= take
    return quotas


def _rank_comparison_family_candidates(
    repo_id: str,
    family: str,
    candidates: list[Evidence],
    by_repo_family_key: dict[str, dict[str, dict[str, Evidence]]],
) -> list[Evidence]:
    peer_key_maps = [
        family_map.get(family, {})
        for other_repo_id, family_map in by_repo_family_key.items()
        if other_repo_id != repo_id
    ]

    def rank(evidence: Evidence) -> tuple[int, int, int, str, int, str]:
        key = _comparison_evidence_key(evidence)
        matching_peers = [peer_map[key] for peer_map in peer_key_maps if key in peer_map]
        peer_surfaces = {_evidence_surface_key(peer) for peer in matching_peers}
        surface = _evidence_surface_key(evidence)
        if peer_surfaces and surface not in peer_surfaces:
            match_rank = 0
        elif peer_surfaces:
            match_rank = 1
        else:
            match_rank = 2
        metadata = evidence.metadata_json if isinstance(evidence.metadata_json, dict) else {}
        confidence = metadata.get("confidence")
        confidence_rank = -int(float(confidence) * 100) if isinstance(confidence, (int, float)) else 0
        return (
            match_rank,
            confidence_rank,
            _evidence_priority(evidence.evidence_kind),
            evidence.source_path,
            evidence.start_line or 0,
            evidence.evidence_id,
        )

    return sorted(candidates, key=rank)


def _comparison_family(kind: str | None) -> str:
    normalized = _normalize_evidence_kind(kind)
    for family, aliases in COMPARISON_EVIDENCE_FAMILIES.items():
        if normalized in aliases:
            return family
    return normalized or "other"


def _normalize_evidence_kind(kind: str | None) -> str:
    return str(kind or "").strip().replace("-", "_").lower()


def _comparison_family_dominance_limit(max_items: int, quota: int) -> int:
    return max(max_items // 2, quota + 4, 1)


def _comparison_selection_diagnostics(
    raw_repos: list[dict[str, Any]],
    repo_id: str,
    selected_evidence: list[Evidence],
) -> dict[str, Any]:
    all_counts_by_repo = {
        str(raw["repo"].repo_id): Counter(_comparison_family(evidence.evidence_kind) for evidence in raw["all_evidence"])
        for raw in raw_repos
    }
    selected_counts = Counter(_comparison_family(evidence.evidence_kind) for evidence in selected_evidence)
    family_gaps = {
        family: [candidate_repo_id for candidate_repo_id, counts in all_counts_by_repo.items() if counts.get(family, 0) == 0]
        for family in COMPARISON_FAMILY_QUOTA
        if any(counts.get(family, 0) > 0 for counts in all_counts_by_repo.values())
        and any(counts.get(family, 0) == 0 for counts in all_counts_by_repo.values())
    }
    dominant_family = None
    dominant_family_ratio = 0.0
    if selected_evidence and selected_counts:
        dominant_family, dominant_count = selected_counts.most_common(1)[0]
        dominant_family_ratio = round(dominant_count / len(selected_evidence), 3)
    return {
        "repo_id": repo_id,
        "selected_counts_by_family": dict(sorted(selected_counts.items())),
        "available_counts_by_family": dict(sorted(all_counts_by_repo.get(repo_id, {}).items())),
        "family_gaps": family_gaps,
        "dominant_family": dominant_family,
        "dominant_family_ratio": dominant_family_ratio,
    }


def _add_selected_evidence(
    selected: dict[str, list[Evidence]],
    seen: dict[str, set[str]],
    repo_id: str,
    evidence: Evidence,
    max_items: int,
) -> bool:
    if len(selected[repo_id]) >= max_items or evidence.evidence_id in seen[repo_id]:
        return False
    seen[repo_id].add(evidence.evidence_id)
    selected[repo_id].append(evidence)
    return True


def _comparison_evidence_key(evidence: Evidence) -> str:
    metadata = evidence.metadata_json if isinstance(evidence.metadata_json, dict) else {}
    for field in ("entity_id", "entity_name", "display_name", "name", "title"):
        value = metadata.get(field)
        if isinstance(value, str) and value.strip():
            return _normalize_evidence_label(value)
    return _normalize_evidence_label(evidence.source_path.rsplit("/", 1)[-1].removesuffix(".md"))


def _normalize_evidence_label(value: str) -> str:
    import re

    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


def _evidence_surface_key(evidence: Evidence | None) -> str:
    if evidence is None:
        return "unknown"
    parts = [part for part in evidence.source_path.split("/") if part]
    if not parts:
        return "root"
    if parts[0].startswith(".") and len(parts) > 1:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _evidence_sampling_summary(
    all_evidence: list[Evidence],
    selected_evidence: list[Evidence],
    max_items: int,
    *,
    selection_strategy: str,
) -> dict[str, Any]:
    counts_by_kind: dict[str, int] = {}
    selected_counts_by_kind: dict[str, int] = {}
    counts_by_family: dict[str, int] = {}
    selected_counts_by_family: dict[str, int] = {}
    for evidence in all_evidence:
        counts_by_kind[evidence.evidence_kind] = counts_by_kind.get(evidence.evidence_kind, 0) + 1
        family = _comparison_family(evidence.evidence_kind)
        counts_by_family[family] = counts_by_family.get(family, 0) + 1
    for evidence in selected_evidence:
        selected_counts_by_kind[evidence.evidence_kind] = selected_counts_by_kind.get(evidence.evidence_kind, 0) + 1
        family = _comparison_family(evidence.evidence_kind)
        selected_counts_by_family[family] = selected_counts_by_family.get(family, 0) + 1
    return {
        "total_evidence_count": len(all_evidence),
        "selected_evidence_count": len(selected_evidence),
        "max_evidence_per_repo": max_items,
        "selection_strategy": selection_strategy,
        "counts_by_kind": counts_by_kind,
        "selected_counts_by_kind": selected_counts_by_kind,
        "counts_by_family": counts_by_family,
        "selected_counts_by_family": selected_counts_by_family,
    }


def _stratified_evidence(evidence_items: list[Evidence], max_items: int) -> list[Evidence]:
    if max_items <= 0:
        return []
    selected: list[Evidence] = []
    seen: set[str] = set()
    by_kind: dict[str, list[Evidence]] = {}
    for evidence in evidence_items:
        by_kind.setdefault(evidence.evidence_kind, []).append(evidence)

    per_priority_kind = max(1, max_items // max(len(REPORT_EVIDENCE_KIND_PRIORITY), 1))
    for kind in REPORT_EVIDENCE_KIND_PRIORITY:
        for evidence in by_kind.get(kind, [])[:per_priority_kind]:
            if evidence.evidence_id not in seen:
                seen.add(evidence.evidence_id)
                selected.append(evidence)
        if len(selected) >= max_items:
            return selected[:max_items]

    remaining = sorted(
        (evidence for evidence in evidence_items if evidence.evidence_id not in seen),
        key=lambda evidence: (
            _evidence_priority(evidence.evidence_kind),
            evidence.source_path,
            evidence.start_line or 0,
            evidence.evidence_id,
        ),
    )
    for evidence in remaining:
        selected.append(evidence)
        if len(selected) >= max_items:
            break
    return selected


def _evidence_priority(kind: str) -> int:
    try:
        return REPORT_EVIDENCE_KIND_PRIORITY.index(kind)
    except ValueError:
        return len(REPORT_EVIDENCE_KIND_PRIORITY)


def _evidence_item(evidence: Evidence, *, repo_path: Path | None = None) -> dict[str, Any]:
    return {
        "evidence_id": evidence.evidence_id,
        "repo_id": evidence.repo_id,
        "source_path": evidence.source_path,
        "line_start": evidence.start_line,
        "line_end": evidence.end_line,
        "commit_hash": evidence.commit_hash,
        "evidence_kind": evidence.evidence_kind,
        "metadata": evidence.metadata_json,
        "snippet": _read_evidence_snippet_for_bundle(evidence, repo_path=repo_path),
    }


def _read_evidence_snippet_for_bundle(
    evidence: Evidence,
    *,
    repo_path: Path | None,
    context_lines: int = 2,
    max_lines: int = 8,
) -> str | None:
    if repo_path is None or not evidence.source_path:
        return None
    root = repo_path.expanduser().resolve()
    candidate = (root / evidence.source_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    try:
        lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if not lines:
        return ""
    start_line = max(1, evidence.start_line or 1)
    end_line = max(start_line, evidence.end_line or start_line)
    start = max(1, start_line - context_lines)
    end = min(len(lines), end_line + context_lines, start + max_lines - 1)
    if start > len(lines):
        return ""
    snippet = "\n".join(f"{line_number}: {lines[line_number - 1]}" for line_number in range(start, end + 1))
    return redact_secrets(snippet)


def render_deterministic_report(request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    title = request.title or default_report_title(request)
    if not (_flatten_evidence(evidence_bundle) or _flatten_artifacts(evidence_bundle)):
        return _empty_evidence_report(title, request)
    if request.report_type == "comparison":
        return _render_comparison_template(title, request, evidence_bundle)
    return _render_repo_template(title, request, evidence_bundle)


def render_structured_report(
    report: StructuredHarnessReport,
    request: ReportGenerationRequest,
    evidence_bundle: dict[str, Any],
) -> str:
    title = report.title or request.title or default_report_title(request)
    valid_ids = _valid_evidence_ids(evidence_bundle)
    valid_artifact_ids = _valid_artifact_ids(evidence_bundle)
    unsupported = list(report.unsupported_claims)
    sections_by_heading: dict[str, StructuredReportSection] = {section.heading: section for section in report.sections}
    lines = [f"# {title}", ""]

    for heading in (
        "Executive Summary",
        "Architecture Map",
        "Workflow Map",
        "Skill/Command Map",
        "Evolution Analysis",
    ):
        section = sections_by_heading.get(heading)
        if section is None:
            continue
        claim_lines: list[str] = []
        for claim in section.claims:
            evidence_ids = [evidence_id for evidence_id in claim.evidence_ids if evidence_id in valid_ids]
            artifact_ids = [artifact_id for artifact_id in claim.artifact_ids if artifact_id in valid_artifact_ids]
            if not evidence_ids and not artifact_ids:
                unsupported.append(claim.text)
                continue
            markers = ", ".join(
                [f"evidence:{evidence_id}" for evidence_id in evidence_ids[:5]]
                + [f"artifact:{artifact_id}" for artifact_id in artifact_ids[:3]]
            )
            claim_lines.append(f"- {claim.text.rstrip('.')} ({markers})")
        if not claim_lines:
            if section.summary:
                unsupported.append(section.summary)
            continue
        lines.extend([f"## {heading}", ""])
        if section.summary:
            first_marker = _first_structured_claim_marker(section.claims, valid_ids, valid_artifact_ids)
            if first_marker:
                lines.extend([f"- {section.summary.rstrip('.')} ({first_marker})", ""])
            else:
                unsupported.append(section.summary)
        lines.extend(claim_lines)
        lines.append("")

    lines.extend(
        [
            "## Evidence Appendix",
            "",
            *_evidence_appendix_lines(_bundle_repos(evidence_bundle), _first_valid_marker(evidence_bundle) or "source:unknown"),
            "",
        ]
    )
    lines.extend(
        [
            "## Source Appendix",
            "",
            *_source_appendix_lines(_bundle_repos(evidence_bundle), _first_valid_marker(evidence_bundle) or "source:unknown"),
            "",
        ]
    )
    lines.extend(["## Unsupported Claims", ""])
    if unsupported:
        lines.extend(f"- {claim.removeprefix('- ').strip()}" for claim in dict.fromkeys(unsupported) if claim.strip())
    else:
        lines.append("- None.")
    if report.methodology_notes:
        marker = _first_valid_marker(evidence_bundle)
        if marker:
            lines.extend(["", "## Methodology Notes", "", f"- {report.methodology_notes.rstrip('.')} ({marker})"])
    return "\n".join(lines).rstrip() + "\n"


def render_structured_comparison_report(
    report: StructuredComparisonReport,
    request: ReportGenerationRequest,
    evidence_bundle: dict[str, Any],
) -> str:
    title = report.title or request.title or default_report_title(request)
    valid_ids = _valid_evidence_ids(evidence_bundle)
    valid_artifact_ids = _valid_artifact_ids(evidence_bundle)
    unsupported = list(report.unsupported_claims)
    sections_by_heading: dict[str, StructuredComparisonSection] = {section.heading: section for section in report.sections}
    lines = [f"# {title}", ""]
    seen_claims: set[str] = set()

    for heading in COMPARISON_REPORT_SECTIONS[:5]:
        section = sections_by_heading.get(heading)
        if section is None:
            continue
        claim_lines: list[str] = []
        for claim in section.claims:
            normalized = _normalize_claim_statement(claim.statement)
            if normalized in seen_claims:
                reference = _render_comparative_claim_reference(claim, heading, valid_ids, valid_artifact_ids)
                if reference:
                    claim_lines.append(reference)
                continue
            line = _render_comparative_claim_line(claim, valid_ids, valid_artifact_ids)
            if line is None:
                unsupported.append(claim.statement)
                continue
            seen_claims.add(normalized)
            claim_lines.append(line)
        if not claim_lines:
            continue
        lines.extend([f"## {heading}", ""])
        if section.summary:
            marker = _first_comparative_claim_marker(section.claims, valid_ids, valid_artifact_ids)
            if marker:
                lines.extend([f"- {section.summary.rstrip('.')} ({marker})", ""])
        lines.extend(claim_lines)
        lines.append("")

    lines.extend(
        [
            "## Evidence Appendix",
            "",
            *_evidence_appendix_lines(_bundle_repos(evidence_bundle), _first_valid_marker(evidence_bundle) or "source:unknown"),
            "",
            "## Source Appendix",
            "",
            *_source_appendix_lines(_bundle_repos(evidence_bundle), _first_valid_marker(evidence_bundle) or "source:unknown"),
            "",
            "## Unsupported Claims",
            "",
        ]
    )
    if unsupported:
        lines.extend(f"- {claim.removeprefix('- ').strip()}" for claim in dict.fromkeys(unsupported) if claim.strip())
    else:
        lines.append("- None.")
    if report.methodology_notes:
        marker = _first_valid_marker(evidence_bundle)
        if marker:
            lines.extend(["", "## Methodology Notes", "", f"- {report.methodology_notes.rstrip('.')} ({marker})"])
    return "\n".join(lines).rstrip() + "\n"


def _render_repo_template(title: str, request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    template = REPORT_TEMPLATES[request.report_type]
    repos = _bundle_repos(evidence_bundle)
    evidence_items = _flatten_evidence(evidence_bundle)
    artifact_items = _flatten_artifacts(evidence_bundle)
    first_marker = _first_valid_marker(evidence_bundle)
    if first_marker is None:
        return _empty_evidence_report(title, request)

    lines = [
        f"# {title}",
        "",
        "## Executive Summary",
        "",
        f"- This deterministic fallback report is a {template['purpose']} for {', '.join(request.repo_ids)} using {len(evidence_items)} evidence records and {len(artifact_items)} stored artifacts. ({first_marker})",
    ]
    for repo in repos:
        marker = _repo_marker(repo)
        if marker:
            lines.append(
                f"- `{repo.get('repo_id')}` contributes {len(repo.get('evidence', []))} source evidence records and {len(repo.get('artifacts', []))} artifact references to this report. ({marker})"
            )
    lines.extend(
        [
            "",
            "## Architecture Map",
            "",
            *_evidence_focus_lines(
                evidence_items, {"plugin_surface", "agent_role", "hook", "config", "readme", "source"}, first_marker, limit=6
            ),
            "",
            "## Workflow Map",
            "",
            *_evidence_focus_lines(evidence_items, {"workflow", "workflow_step", "hook", "concept"}, first_marker, limit=6),
            "",
            "## Skill/Command Map",
            "",
            *_evidence_focus_lines(evidence_items, {"skill", "command", "agent_role", "plugin_surface"}, first_marker, limit=8),
            "",
            "## Evolution Analysis",
            "",
            *_evolution_lines(evidence_items, artifact_items, first_marker),
            "",
            "## Evidence Appendix",
            "",
            *_evidence_appendix_lines(repos, first_marker),
            "",
            "## Source Appendix",
            "",
            *_source_appendix_lines(repos, first_marker),
            "",
            "## Unsupported Claims",
            "",
            "- None.",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _render_comparison_template(title: str, request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    repos = _bundle_repos(evidence_bundle)
    first_marker = _first_valid_marker(evidence_bundle)
    if first_marker is None:
        return _empty_evidence_report(title, request)
    repo_labels = " vs. ".join(str(repo.get("repo_id")) for repo in repos[:2])
    comparative_sections = _deterministic_comparison_sections(repos)
    lines = [
        f"# {title}",
        "",
        "## Executive Summary",
        "",
        f"- This comparison focuses on evidence-backed differences and shared surfaces between {repo_labels}; raw coverage counts are kept in the appendices rather than treated as findings. ({first_marker})",
    ]
    lines.extend(
        [
            "",
            "## Architecture Comparison",
            "",
            *_render_comparison_section_claims(comparative_sections.get("Architecture Comparison", []), first_marker),
            "",
            "## Workflow Comparison",
            "",
            *_render_comparison_section_claims(comparative_sections.get("Workflow Comparison", []), first_marker),
            "",
            "## Skill/Command Comparison",
            "",
            *_render_comparison_section_claims(comparative_sections.get("Skill/Command Comparison", []), first_marker),
            "",
            "## Evolution Comparison",
            "",
            *_render_comparison_section_claims(comparative_sections.get("Evolution Comparison", []), first_marker),
            "",
            "## Evidence Appendix",
            "",
            *_evidence_appendix_lines(repos, first_marker),
            "",
            "## Source Appendix",
            "",
            *_source_appendix_lines(repos, first_marker),
            "",
            "## Unsupported Claims",
            "",
            "- None.",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _render_comparison_section_claims(claims: list[StructuredComparativeClaim], fallback_marker: str) -> list[str]:
    if not claims:
        return [f"- No comparative claim was available for this section in the current evidence bundle. ({fallback_marker})"]
    return [
        line
        for claim in claims
        if (line := _render_comparative_claim_line(claim, set(claim.repo_a_evidence_ids + claim.repo_b_evidence_ids), set(claim.artifact_ids)))
        is not None
    ] or [f"- No comparative claim was available for this section in the current evidence bundle. ({fallback_marker})"]


def _render_executive_comparison_highlights(
    comparative_sections: dict[str, list[StructuredComparativeClaim]],
    fallback_marker: str,
) -> list[str]:
    highlights: list[str] = []
    for heading in ("Architecture Comparison", "Workflow Comparison", "Skill/Command Comparison", "Evolution Comparison"):
        claims = comparative_sections.get(heading, [])
        valid_evidence_ids = {evidence_id for claim in claims for evidence_id in claim.repo_a_evidence_ids + claim.repo_b_evidence_ids}
        valid_artifact_ids = {artifact_id for claim in claims for artifact_id in claim.artifact_ids}
        marker = _first_comparative_claim_marker(claims, valid_evidence_ids, valid_artifact_ids)
        if not marker:
            marker = fallback_marker
        if claims:
            kinds = ", ".join(dict.fromkeys(claim.implication_kind.replace("_", " ") for claim in claims[:2]))
            highlights.append(f"- {heading} contains {len(claims)} claim-level comparison point{'s' if len(claims) != 1 else ''}; strongest implication type{'s' if ',' in kinds else ''}: {kinds}. ({marker})")
    return highlights or [f"- No section-level comparison highlights were available in the current evidence bundle. ({fallback_marker})"]


def _deterministic_comparison_sections(repos: list[dict[str, Any]]) -> dict[str, list[StructuredComparativeClaim]]:
    if len(repos) < 2:
        return {}
    sections = {
        "Architecture Comparison": _comparative_claims_for_kinds(
            repos,
            ("plugin_surface", "config", "readme", "source"),
            primary_section="architecture",
            limit=4,
        ),
        "Workflow Comparison": _comparative_claims_for_kinds(
            repos,
            ("workflow", "workflow_step", "hook", "concept"),
            primary_section="workflow",
            limit=4,
        ),
        "Skill/Command Comparison": _comparative_claims_for_kinds(
            repos,
            ("skill", "command", "agent_role"),
            primary_section="skill_command",
            limit=4,
        ),
        "Evolution Comparison": _evolution_comparative_claims(repos, limit=4),
    }
    return sections


def _comparative_claims_for_kinds(
    repos: list[dict[str, Any]],
    kinds: tuple[str, ...],
    *,
    primary_section: ComparisonSectionKey,
    limit: int,
) -> list[StructuredComparativeClaim]:
    repo_a, repo_b = repos[0], repos[1]
    repo_a_id = str(repo_a.get("repo_id"))
    repo_b_id = str(repo_b.get("repo_id"))
    a_counts = _full_kind_counts(repo_a)
    b_counts = _full_kind_counts(repo_b)
    claims: list[StructuredComparativeClaim] = []

    for kind in kinds:
        a_count = a_counts.get(kind, 0)
        b_count = b_counts.get(kind, 0)
        a_ids = _evidence_ids_for_kind(repo_a, kind)
        b_ids = _evidence_ids_for_kind(repo_b, kind)
        a_sample, b_sample = _representative_evidence_pair(repo_a, repo_b, kind)
        a_location = _source_location(a_sample) if a_sample else "source unavailable"
        b_location = _source_location(b_sample) if b_sample else "source unavailable"
        a_surface = _path_surface_label(a_sample) if a_sample else "an unavailable source surface"
        b_surface = _path_surface_label(b_sample) if b_sample else "an unavailable source surface"
        if a_count > 0 and b_count == 0 and a_ids:
            implication_kind, implication = _unique_kind_implication(kind, repo_a_id, _path_surface_key(a_sample) if a_sample else "source")
            claims.append(
                StructuredComparativeClaim(
                    claim_type="unique_to_a",
                    statement=f"{repo_a_id} exposes {_kind_label(kind)} evidence at {a_location}, while {repo_b_id} has no {_kind_label(kind)} evidence in the extracted corpus.",
                    implication=implication,
                    implication_kind=implication_kind,
                    primary_section=primary_section,
                    repo_a_evidence_ids=a_ids[:3],
                )
            )
        elif b_count > 0 and a_count == 0 and b_ids:
            implication_kind, implication = _unique_kind_implication(kind, repo_b_id, _path_surface_key(b_sample) if b_sample else "source")
            claims.append(
                StructuredComparativeClaim(
                    claim_type="unique_to_b",
                    statement=f"{repo_b_id} exposes {_kind_label(kind)} evidence at {b_location}, while {repo_a_id} has no {_kind_label(kind)} evidence in the extracted corpus.",
                    implication=implication,
                    implication_kind=implication_kind,
                    primary_section=primary_section,
                    repo_b_evidence_ids=b_ids[:3],
                )
            )
        elif a_count > 0 and b_count > 0 and a_ids and b_ids:
            if a_surface != b_surface:
                implication_kind, implication = _surface_difference_implication(
                    kind,
                    repo_a_id,
                    repo_b_id,
                    _path_surface_key(a_sample) if a_sample else "source",
                    _path_surface_key(b_sample) if b_sample else "source",
                    a_surface,
                    b_surface,
                )
                claims.append(
                    StructuredComparativeClaim(
                        claim_type="shared_different",
                        statement=(
                            f"Both repositories expose {_kind_label(kind)} evidence, but {repo_a_id} anchors it at {a_location} "
                            f"through {a_surface} while {repo_b_id} anchors it at {b_location} through {b_surface}."
                        ),
                        implication=implication,
                        implication_kind=implication_kind,
                        primary_section=primary_section,
                        repo_a_evidence_ids=a_ids[:2],
                        repo_b_evidence_ids=b_ids[:2],
                    )
                )
            elif abs(a_count - b_count) >= 2:
                leader_id, leader_count, other_id, other_count = (
                    (repo_a_id, a_count, repo_b_id, b_count) if a_count > b_count else (repo_b_id, b_count, repo_a_id, a_count)
                )
                claims.append(
                    StructuredComparativeClaim(
                        claim_type="quantitative_diff",
                        statement=(
                            f"{leader_id} has more {_kind_label(kind)} evidence than {other_id} "
                            f"({leader_count} vs {other_count} records in the full extraction basis); representative sources are "
                            f"{repo_a_id}:{a_location} and {repo_b_id}:{b_location}."
                        ),
                        implication="Treat this as a coverage trade-off signal, not a design conclusion: the denser extraction basis can reveal more variants, but it also requires checking whether the extra records are unique behavior or repeated documentation.",
                        implication_kind="trade_off",
                        primary_section=primary_section,
                        repo_a_evidence_ids=a_ids[:2],
                        repo_b_evidence_ids=b_ids[:2],
                    )
                )
            else:
                claim_type: ComparisonClaimType = "shared_same" if a_location == b_location else "shared_different"
                claims.append(
                    StructuredComparativeClaim(
                        claim_type=claim_type,
                        statement=(
                            f"Both repositories expose {_kind_label(kind)} evidence at comparable source locations: "
                            f"{repo_a_id}:{a_location} and {repo_b_id}:{b_location}."
                        ),
                        implication="The comparable locations reduce navigation cost for analysts because the same harness area can be checked through similar source surfaces before deeper behavioral comparison.",
                        implication_kind="discoverability",
                        primary_section=primary_section,
                        repo_a_evidence_ids=a_ids[:2],
                        repo_b_evidence_ids=b_ids[:2],
                    )
                )
        if len(claims) >= limit:
            break
    return claims


def _evolution_comparative_claims(repos: list[dict[str, Any]], *, limit: int) -> list[StructuredComparativeClaim]:
    claims = _comparative_claims_for_kinds(
        repos,
        ("skill_added", "skill_modified", "command_added", "workflow_added", "hook_added", "plugin_surface_added", "docs_changed", "git_change"),
        primary_section="evolution",
        limit=limit,
    )
    if claims:
        return claims[:limit]
    repo_a, repo_b = repos[0], repos[1]
    a_artifacts = _artifact_ids_matching(repo_a, "evolution")
    b_artifacts = _artifact_ids_matching(repo_b, "evolution")
    if a_artifacts and b_artifacts:
        return [
            StructuredComparativeClaim(
                claim_type="shared_same",
                statement=f"Both {repo_a.get('repo_id')} and {repo_b.get('repo_id')} provide evolution artifacts for timeline comparison.",
                implication="The comparison can use stored timeline artifacts, but commit-level design differences still need source-backed interpretation.",
                implication_kind="discoverability",
                primary_section="evolution",
                artifact_ids=a_artifacts[:2] + b_artifacts[:2],
            )
        ]
    return []


def _render_comparative_claim_line(
    claim: StructuredComparativeClaim,
    valid_evidence_ids: set[str],
    valid_artifact_ids: set[str],
) -> str | None:
    evidence_ids = [
        evidence_id
        for evidence_id in claim.repo_a_evidence_ids + claim.repo_b_evidence_ids
        if evidence_id in valid_evidence_ids
    ]
    artifact_ids = [artifact_id for artifact_id in claim.artifact_ids if artifact_id in valid_artifact_ids]
    if not evidence_ids and not artifact_ids:
        return None
    markers = ", ".join([f"evidence:{evidence_id}" for evidence_id in evidence_ids[:6]] + [f"artifact:{artifact_id}" for artifact_id in artifact_ids[:4]])
    implication = f" Implication ({claim.implication_kind}): {claim.implication.rstrip('.')}"
    return f"- **{claim.claim_type}**: {claim.statement.rstrip('.')}.{implication}. ({markers})"


def _render_comparative_claim_reference(
    claim: StructuredComparativeClaim,
    current_heading: str,
    valid_evidence_ids: set[str],
    valid_artifact_ids: set[str],
) -> str | None:
    evidence_ids = [
        evidence_id
        for evidence_id in claim.repo_a_evidence_ids + claim.repo_b_evidence_ids
        if evidence_id in valid_evidence_ids
    ]
    artifact_ids = [artifact_id for artifact_id in claim.artifact_ids if artifact_id in valid_artifact_ids]
    if not evidence_ids and not artifact_ids:
        return None
    target = _section_heading_for_key(claim.primary_section)
    if target == current_heading:
        return None
    markers = ", ".join([f"evidence:{evidence_id}" for evidence_id in evidence_ids[:1]] + [f"artifact:{artifact_id}" for artifact_id in artifact_ids[:1]])
    return f"- See {target} for the primary claim about this comparison point. ({markers})"


def _normalize_claim_statement(statement: str) -> str:
    return " ".join(statement.lower().strip().rstrip(".").split())


def _section_heading_for_key(section: ComparisonSectionKey) -> str:
    return {
        "executive": "Executive Summary",
        "architecture": "Architecture Comparison",
        "workflow": "Workflow Comparison",
        "skill_command": "Skill/Command Comparison",
        "evolution": "Evolution Comparison",
    }[section]


def _first_comparative_claim_marker(
    claims: list[StructuredComparativeClaim],
    valid_evidence_ids: set[str],
    valid_artifact_ids: set[str],
) -> str | None:
    for claim in claims:
        for evidence_id in claim.repo_a_evidence_ids + claim.repo_b_evidence_ids:
            if evidence_id in valid_evidence_ids:
                return f"evidence:{evidence_id}"
        for artifact_id in claim.artifact_ids:
            if artifact_id in valid_artifact_ids:
                return f"artifact:{artifact_id}"
    return None


def _evidence_focus_lines(
    evidence_items: list[dict[str, Any]], preferred_kinds: set[str], fallback_marker: str, *, limit: int
) -> list[str]:
    selected = [item for item in evidence_items if _evidence_kind(item) in preferred_kinds][:limit]
    if not selected:
        return [
            f"- No extracted evidence in this section's preferred kinds was available; analysis remains bounded by the source appendix. ({fallback_marker})"
        ]
    return [
        f"- `{_repo_id(item)}` exposes `{_evidence_name(item)}` as `{_evidence_kind(item)}` at `{_source_location(item)}`. ({_evidence_marker(item)})"
        for item in selected
    ]


def _comparison_focus_lines(repos: list[dict[str, Any]], preferred_kinds: set[str], fallback_marker: str) -> list[str]:
    lines: list[str] = []
    for repo in repos:
        marker = _repo_marker(repo) or fallback_marker
        matching = [item for item in repo.get("evidence", []) if isinstance(item, dict) and _evidence_kind(item) in preferred_kinds]
        if matching:
            sample = matching[0]
            lines.append(
                f"- `{repo.get('repo_id')}` has {len(matching)} matching evidence records for this comparison area; representative source is `{_source_location(sample)}`. ({marker})"
            )
        else:
            lines.append(
                f"- `{repo.get('repo_id')}` has no matching evidence records for this comparison area in the current bundle. ({marker})"
            )
    return lines


def _evolution_lines(evidence_items: list[dict[str, Any]], artifact_items: list[dict[str, Any]], fallback_marker: str) -> list[str]:
    change_items = [item for item in evidence_items if _evidence_kind(item) in {"commit", "change_event", "git_change"}]
    if change_items:
        return [
            f"- `{_repo_id(item)}` change evidence `{_evidence_name(item)}` is anchored at `{_source_location(item)}`. ({_evidence_marker(item)})"
            for item in change_items[:6]
        ]
    evolution_artifact = next((item for item in artifact_items if "evolution" in str(item.get("kind", "")).lower()), None)
    if evolution_artifact:
        return [
            f"- Evolution analysis is bounded by artifact `{evolution_artifact.get('kind')}` for `{evolution_artifact.get('repo_id')}`. (artifact:{evolution_artifact.get('artifact_id')})"
        ]
    return [
        f"- No git-change evidence was available in the report bundle, so evolution claims are intentionally limited. ({fallback_marker})"
    ]


def _comparison_evolution_lines(repos: list[dict[str, Any]], artifact_items: list[dict[str, Any]], fallback_marker: str) -> list[str]:
    lines: list[str] = []
    for repo in repos:
        marker = _repo_marker(repo) or fallback_marker
        repo_id = str(repo.get("repo_id"))
        changes = [
            item
            for item in repo.get("evidence", [])
            if isinstance(item, dict) and _evidence_kind(item) in {"commit", "change_event", "git_change"}
        ]
        artifacts = [item for item in artifact_items if item.get("repo_id") == repo_id and "evolution" in str(item.get("kind", "")).lower()]
        if changes:
            lines.append(f"- `{repo_id}` includes {len(changes)} git/change evidence records for timeline comparison. ({marker})")
        elif artifacts:
            lines.append(
                f"- `{repo_id}` includes evolution artifact `{artifacts[0].get('kind')}` for timeline comparison. (artifact:{artifacts[0].get('artifact_id')})"
            )
        else:
            lines.append(f"- `{repo_id}` has no git/change evidence in the current comparison bundle. ({marker})")
    return lines


def _evidence_appendix_lines(repos: list[dict[str, Any]], fallback_marker: str) -> list[str]:
    lines: list[str] = []
    for repo in repos:
        marker = _repo_marker(repo) or fallback_marker
        lines.append(
            f"- `{repo.get('repo_id')}` evidence count: {len(repo.get('evidence', []))}; artifact count: {len(repo.get('artifacts', []))}. ({marker})"
        )
        for artifact in repo.get("artifacts", [])[:8]:
            if not isinstance(artifact, dict):
                continue
            artifact_id = artifact.get("artifact_id")
            if artifact_id:
                lines.append(
                    f"- artifact:{artifact_id} | repo:`{repo.get('repo_id')}` | kind:`{artifact.get('kind')}` | sha256:`{artifact.get('sha256')}` | run:`{artifact.get('run_id') or 'none'}`"
                )
    return lines or [f"- No evidence appendix entries were available. ({fallback_marker})"]


def _source_appendix_lines(repos: list[dict[str, Any]], fallback_marker: str) -> list[str]:
    lines: list[str] = []
    for repo in repos:
        for evidence in repo.get("evidence", []):
            if not isinstance(evidence, dict):
                continue
            evidence_id = evidence.get("evidence_id")
            if not evidence_id:
                continue
            commit = evidence.get("commit_hash")
            commit_text = f"commit:{commit}" if commit else "commit: not available"
            lines.append(
                f"- evidence:{evidence_id} | repo:`{repo.get('repo_id')}` | `{_source_location(evidence)}` | {commit_text} | kind:`{_evidence_kind(evidence)}`"
            )
    return lines or [f"- No source evidence records were available. ({fallback_marker})"]


def _bundle_repos(evidence_bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [repo for repo in evidence_bundle.get("repos", []) if isinstance(repo, dict)]


def _flatten_evidence(evidence_bundle: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for repo in _bundle_repos(evidence_bundle):
        repo_id = str(repo.get("repo_id", ""))
        for evidence in repo.get("evidence", []):
            if isinstance(evidence, dict):
                item = dict(evidence)
                item.setdefault("repo_id", repo_id)
                items.append(item)
    return items


def _flatten_artifacts(evidence_bundle: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for repo in _bundle_repos(evidence_bundle):
        repo_id = str(repo.get("repo_id", ""))
        for artifact in repo.get("artifacts", []):
            if isinstance(artifact, dict):
                item = dict(artifact)
                item.setdefault("repo_id", repo_id)
                items.append(item)
    return items


def _first_valid_marker(evidence_bundle: dict[str, Any]) -> str | None:
    return _first_evidence_marker(evidence_bundle) or _first_artifact_marker(evidence_bundle)


def _repo_marker(repo: dict[str, Any]) -> str | None:
    evidence = repo.get("evidence", [])
    if evidence and isinstance(evidence[0], dict) and evidence[0].get("evidence_id"):
        return f"evidence:{evidence[0]['evidence_id']}"
    artifacts = repo.get("artifacts", [])
    if artifacts and isinstance(artifacts[0], dict) and artifacts[0].get("artifact_id"):
        return f"artifact:{artifacts[0]['artifact_id']}"
    return None


def _kind_counts(evidence_items: Any) -> str:
    if not isinstance(evidence_items, list):
        return ""
    counts = Counter(_evidence_kind(item) for item in evidence_items if isinstance(item, dict))
    return ", ".join(f"{kind}:{count}" for kind, count in sorted(counts.items()))


def _full_kind_counts(repo: dict[str, Any]) -> dict[str, int]:
    sampling = repo.get("evidence_sampling")
    if isinstance(sampling, dict) and isinstance(sampling.get("counts_by_kind"), dict):
        return {str(kind): int(count) for kind, count in sampling["counts_by_kind"].items() if isinstance(count, int)}
    counts = Counter(_evidence_kind(item) for item in repo.get("evidence", []) if isinstance(item, dict))
    return dict(counts)


def _evidence_ids_for_kind(repo: dict[str, Any], kind: str) -> list[str]:
    ids: list[str] = []
    for evidence in repo.get("evidence", []):
        if isinstance(evidence, dict) and _evidence_kind(evidence) == kind and evidence.get("evidence_id"):
            ids.append(str(evidence["evidence_id"]))
    return ids


def _first_evidence_by_kind(repo: dict[str, Any], kind: str) -> dict[str, Any] | None:
    for evidence in repo.get("evidence", []):
        if isinstance(evidence, dict) and _evidence_kind(evidence) == kind:
            item = dict(evidence)
            item.setdefault("repo_id", repo.get("repo_id"))
            return item
    return None


def _evidence_by_kind(repo: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for evidence in repo.get("evidence", []):
        if isinstance(evidence, dict) and _evidence_kind(evidence) == kind:
            item = dict(evidence)
            item.setdefault("repo_id", repo.get("repo_id"))
            items.append(item)
    return items


def _representative_evidence_pair(
    repo_a: dict[str, Any], repo_b: dict[str, Any], kind: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    a_items = _evidence_by_kind(repo_a, kind)
    b_items = _evidence_by_kind(repo_b, kind)
    if not a_items or not b_items:
        return (a_items[0] if a_items else None, b_items[0] if b_items else None)
    for a_item in a_items:
        for b_item in b_items:
            if _path_surface_key(a_item) != _path_surface_key(b_item):
                return a_item, b_item
    return a_items[0], b_items[0]


def _artifact_ids_matching(repo: dict[str, Any], text: str) -> list[str]:
    artifact_ids: list[str] = []
    lowered_text = text.lower()
    for artifact in repo.get("artifacts", []):
        if not isinstance(artifact, dict):
            continue
        if lowered_text in str(artifact.get("kind", "")).lower() and artifact.get("artifact_id"):
            artifact_ids.append(str(artifact["artifact_id"]))
    return artifact_ids


def _kind_label(kind: str) -> str:
    return kind.replace("_", " ")


def _unique_kind_implication(
    kind: str,
    repo_id: str,
    surface_key: str,
) -> tuple[ComparisonImplicationKind, str]:
    if kind in {"hook", "workflow", "workflow_step"}:
        return (
            "behavioral_diff",
            f"The absence in the paired repository makes this a behavior-specific inspection path for {repo_id}; analysts should verify whether the linked source changes execution flow rather than treating it as general documentation.",
        )
    if kind in {"plugin_surface", "command", "skill", "agent_role"}:
        return (
            "audience_diff",
            f"The unique {_kind_label(kind)} evidence means {repo_id} exposes an analyst-facing or tool-facing surface that the paired repository does not expose in the extracted corpus.",
        )
    if surface_key in {".github", "agents.md", "claude.md", "gemini.md"}:
        return (
            "design_intent",
            f"The unique source surface points to a repo-level instruction strategy for {repo_id}; treat it as a design signal and confirm the behavior through linked evidence before generalizing.",
        )
    return (
        "discoverability",
        f"This makes {_kind_label(kind)} a distinguishing source-backed inspection area for {repo_id}.",
    )


def _surface_difference_implication(
    kind: str,
    repo_a_id: str,
    repo_b_id: str,
    a_key: str,
    b_key: str,
    a_surface: str,
    b_surface: str,
) -> tuple[ComparisonImplicationKind, str]:
    keys = {a_key, b_key}
    root_instruction_keys = {"agents.md", "claude.md", "gemini.md"}
    plugin_keys = {".claude-plugin", ".codex-plugin", ".cursor-plugin"}
    if ".github" in keys and keys & root_instruction_keys:
        return (
            "audience_diff",
            f"The source placement separates a host-scoped instruction surface from a repo-root agent instruction surface, so {repo_a_id} and {repo_b_id} likely optimize discovery for different tool entry points.",
        )
    if keys & plugin_keys:
        return (
            "behavioral_diff",
            "Plugin packaging surfaces affect how a harness capability is installed or activated, so analysts should compare the packaged surface against the paired repository's source surface before assuming equivalent runtime behavior.",
        )
    if {"skills", "commands"} & keys:
        return (
            "behavioral_diff",
            "Skill and command directory placement makes the capability look directly invocable in one repository and documented or routed elsewhere in the other.",
        )
    if "hooks" in keys or kind in {"hook", "workflow", "workflow_step"}:
        return (
            "behavioral_diff",
            "The linked sources place workflow evidence on different execution surfaces, which can change whether analysts should inspect runtime handlers or instruction documents first.",
        )
    if "agents" in keys or kind == "agent_role":
        return (
            "audience_diff",
            "Agent-role evidence on different source surfaces changes who the harness is optimized for first: reusable role libraries versus repository-level instructions.",
        )
    if a_surface != b_surface:
        return (
            "design_intent",
            f"The contrast between {a_surface} and {b_surface} is a source-backed design signal: the same harness area is anchored in different maintenance surfaces rather than merely repeated in the same kind of file.",
        )
    return (
        "discoverability",
        "The same harness area is discoverable through different source surfaces, so analysts can start from the linked sources without treating the placement as a behavioral claim.",
    )


def _path_surface_key(evidence: dict[str, Any]) -> str:
    path = str(evidence.get("source_path") or evidence.get("path") or "").lower()
    if path in {"agents.md", "claude.md", "gemini.md"}:
        return path
    if path.startswith(".github/"):
        return ".github"
    if path.startswith(".claude-plugin/"):
        return ".claude-plugin"
    if path.startswith(".codex-plugin/"):
        return ".codex-plugin"
    if path.startswith(".cursor-plugin/"):
        return ".cursor-plugin"
    if path.startswith("agents/"):
        return "agents"
    if path.startswith("skills/"):
        return "skills"
    if path.startswith("commands/"):
        return "commands"
    if path.startswith("hooks/") or "/hooks/" in path:
        return "hooks"
    if path.startswith("dist/hooks/"):
        return "hooks"
    if path.startswith("readme"):
        return "readme"
    if "/" in path:
        return path.split("/", 1)[0]
    return path or "source"


def _path_surface_label(evidence: dict[str, Any]) -> str:
    key = _path_surface_key(evidence)
    labels = {
        ".github": "the GitHub-scoped automation and instruction surface",
        ".claude-plugin": "the Claude plugin packaging surface",
        ".codex-plugin": "the Codex plugin packaging surface",
        ".cursor-plugin": "the Cursor plugin packaging surface",
        "agents.md": "the repo-root AGENTS.md instruction surface",
        "claude.md": "the repo-root CLAUDE.md instruction surface",
        "gemini.md": "the repo-root GEMINI.md instruction surface",
        "agents": "the agent role library",
        "skills": "the skill directory",
        "commands": "the command directory",
        "hooks": "the runtime hook implementation surface",
        "readme": "the README documentation surface",
    }
    return labels.get(key, f"the `{key}` source surface")


def _repo_id(evidence: dict[str, Any]) -> str:
    return str(evidence.get("repo_id", "unknown"))


def _evidence_kind(evidence: dict[str, Any]) -> str:
    return str(evidence.get("evidence_kind") or evidence.get("entity_type") or "source")


def _evidence_name(evidence: dict[str, Any]) -> str:
    metadata = evidence.get("metadata")
    if isinstance(metadata, dict):
        for key in ("name", "entity_name", "entity_id"):
            value = metadata.get(key)
            if value:
                return str(value)
    return str(evidence.get("source_path") or evidence.get("path") or "source")


def _evidence_marker(evidence: dict[str, Any]) -> str:
    return f"evidence:{evidence.get('evidence_id')}"


def _source_location(evidence: dict[str, Any]) -> str:
    path = str(evidence.get("source_path") or evidence.get("path") or "unknown")
    start = evidence.get("line_start") or evidence.get("start_line")
    end = evidence.get("line_end") or evidence.get("end_line") or start
    if start:
        return f"{path}:{start}-{end}"
    return path


def ensure_report_shape(markdown: str, request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    text = markdown.strip() or render_deterministic_report(request, evidence_bundle)
    if not text.startswith("#"):
        text = f"# {request.title or default_report_title(request)}\n\n{text}"
    if "## Unsupported Claims" not in text:
        text += "\n\n## Unsupported Claims\n\n- None."
    return text.rstrip() + "\n"


def ensure_comparison_repo_coverage(markdown: str, request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    if request.report_type != "comparison":
        return markdown

    text = _remove_false_no_evidence_claims(markdown, evidence_bundle)
    text = _ensure_comparison_evolution_section(text, evidence_bundle)
    return text.rstrip() + "\n"


def _ensure_comparison_evolution_section(markdown: str, evidence_bundle: dict[str, Any]) -> str:
    if "## Evolution Analysis" in markdown or "## Evolution Comparison" in markdown:
        return markdown
    first_marker = _first_valid_marker(evidence_bundle)
    if first_marker is None:
        return markdown
    section = "\n".join(
        [
            "## Evolution Comparison",
            "",
            *_comparison_evolution_lines(_bundle_repos(evidence_bundle), _flatten_artifacts(evidence_bundle), first_marker),
        ]
    )
    return _insert_before_first_available_heading(markdown, ("## Evidence Appendix", "## Unsupported Claims"), section)


def _remove_false_no_evidence_claims(markdown: str, evidence_bundle: dict[str, Any]) -> str:
    marker = "\n## Unsupported Claims"
    if marker not in markdown:
        return markdown

    before, after = markdown.split(marker, 1)
    repo_labels = _repos_with_evidence_labels(evidence_bundle)
    cleaned_lines: list[str] = []
    for line in after.splitlines():
        stripped = line.strip()
        if stripped.startswith("- ") and _is_false_no_evidence_claim(stripped, repo_labels):
            continue
        cleaned_lines.append(line)

    has_claim = any(line.strip().startswith("- ") and line.strip().lower() != "- none." for line in cleaned_lines)
    if not has_claim:
        return before.rstrip() + "\n\n## Unsupported Claims\n\n- None.\n"
    return before.rstrip() + "\n\n## Unsupported Claims" + "\n".join(cleaned_lines).rstrip() + "\n"


def _is_false_no_evidence_claim(claim: str, repo_labels: set[str]) -> bool:
    lowered = claim.lower()
    if not any(label and label in lowered for label in repo_labels):
        return False
    no_evidence_phrases = (
        "no corresponding evidence",
        "no evidence_id",
        "no evidence ids",
        "no evidence records",
        "no source evidence",
        "could not be validated",
        "cannot be validated",
        "no valid evidence",
    )
    return any(phrase in lowered for phrase in no_evidence_phrases)


def _repos_with_evidence_labels(evidence_bundle: dict[str, Any]) -> set[str]:
    labels: set[str] = set()
    for repo in _bundle_repos(evidence_bundle):
        if not _repo_evidence_ids(repo):
            continue
        for value in (repo.get("repo_id"), repo.get("display_name")):
            if value:
                labels.add(str(value).lower())
    return labels


def _repo_evidence_ids(repo: dict[str, Any]) -> list[str]:
    evidence_ids: list[str] = []
    for evidence in repo.get("evidence", []):
        if isinstance(evidence, dict) and evidence.get("evidence_id"):
            evidence_ids.append(str(evidence["evidence_id"]))
    return evidence_ids


def _first_repo_evidence(repo: dict[str, Any]) -> dict[str, Any] | None:
    for evidence in repo.get("evidence", []):
        if isinstance(evidence, dict) and evidence.get("evidence_id"):
            item = dict(evidence)
            item.setdefault("repo_id", repo.get("repo_id"))
            return item
    return None


def _text_has_any_repo_evidence_marker(text: str, evidence_ids: list[str]) -> bool:
    return any(f"evidence:{evidence_id}" in text for evidence_id in evidence_ids)


def _insert_before_unsupported_claims(markdown: str, section: str) -> str:
    marker = "\n## Unsupported Claims"
    if marker not in markdown:
        return markdown.rstrip() + "\n\n" + section.rstrip() + "\n"
    before, after = markdown.split(marker, 1)
    return before.rstrip() + "\n\n" + section.rstrip() + "\n\n## Unsupported Claims" + after.rstrip() + "\n"


def _insert_before_heading(markdown: str, heading: str, section: str) -> str:
    marker = f"\n{heading}"
    if marker not in markdown:
        return markdown.rstrip() + "\n\n" + section.rstrip() + "\n"
    before, after = markdown.split(marker, 1)
    return before.rstrip() + "\n\n" + section.rstrip() + f"\n\n{heading}" + after.rstrip() + "\n"


def _insert_before_first_available_heading(markdown: str, headings: tuple[str, ...], section: str) -> str:
    for heading in headings:
        if f"\n{heading}" in markdown:
            return _insert_before_heading(markdown, heading, section)
    return markdown.rstrip() + "\n\n" + section.rstrip() + "\n"


def evidence_markers(evidence_bundle: dict[str, Any]) -> set[str]:
    markers: set[str] = set()
    for repo in evidence_bundle.get("repos", []):
        for evidence in repo.get("evidence", []):
            evidence_id = evidence.get("evidence_id")
            if evidence_id:
                markers.add(f"evidence:{evidence_id}")
            source_path = evidence.get("source_path")
            if source_path:
                markers.add(f"source:{source_path}")
            commit_hash = evidence.get("commit_hash")
            if commit_hash:
                markers.add(f"commit:{commit_hash}")
        for artifact in repo.get("artifacts", []):
            artifact_id = artifact.get("artifact_id")
            if artifact_id:
                markers.add(f"artifact:{artifact_id}")
    return markers


def _valid_evidence_ids(evidence_bundle: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for repo in evidence_bundle.get("repos", []):
        if not isinstance(repo, dict):
            continue
        for evidence in repo.get("evidence", []):
            if isinstance(evidence, dict) and evidence.get("evidence_id"):
                values.add(str(evidence["evidence_id"]))
    return values


def _valid_artifact_ids(evidence_bundle: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for repo in evidence_bundle.get("repos", []):
        if not isinstance(repo, dict):
            continue
        for artifact in repo.get("artifacts", []):
            if isinstance(artifact, dict) and artifact.get("artifact_id"):
                values.add(str(artifact["artifact_id"]))
    return values


def _first_structured_claim_marker(
    claims: list[StructuredReportClaim],
    valid_evidence_ids: set[str],
    valid_artifact_ids: set[str],
) -> str | None:
    for claim in claims:
        for evidence_id in claim.evidence_ids:
            if evidence_id in valid_evidence_ids:
                return f"evidence:{evidence_id}"
        for artifact_id in claim.artifact_ids:
            if artifact_id in valid_artifact_ids:
                return f"artifact:{artifact_id}"
    return None


async def persist_report(
    context: ReportAgentContext,
    request: ReportGenerationRequest,
    markdown: str,
    evidence_check: dict[str, Any],
) -> ReportGenerationResult:
    primary_repo_id = request.repo_ids[0] if request.repo_ids else None
    report_artifact = context.artifact_store.write_markdown(f"deepagents-{request.report_type}", markdown, repo_id=primary_repo_id)
    check_artifact = context.artifact_store.write_json(
        f"deepagents-{request.report_type}-evidence-check", evidence_check, repo_id=primary_repo_id
    )
    report_id = uuid.uuid4().hex
    async with context.sessionmaker() as session:
        session.add(
            Artifact(
                artifact_id=report_artifact.artifact_id,
                kind=report_artifact.kind,
                media_type=report_artifact.media_type,
                relative_path=report_artifact.relative_path,
                sha256=report_artifact.sha256,
                size_bytes=report_artifact.size_bytes,
                repo_id=primary_repo_id,
                run_id=None,
            )
        )
        session.add(
            Artifact(
                artifact_id=check_artifact.artifact_id,
                kind=check_artifact.kind,
                media_type=check_artifact.media_type,
                relative_path=check_artifact.relative_path,
                sha256=check_artifact.sha256,
                size_bytes=check_artifact.size_bytes,
                repo_id=primary_repo_id,
                run_id=None,
            )
        )
        session.add(
            Report(
                report_id=report_id,
                title=request.title or default_report_title(request),
                status=str(evidence_check.get("status", "ready")),
                artifact_id=report_artifact.artifact_id,
                evidence_check_artifact_id=check_artifact.artifact_id,
                run_id=None,
            )
        )
        await session.commit()
    return ReportGenerationResult(
        report_id=report_id,
        report_type=request.report_type,
        status=str(evidence_check.get("status", "ready")),
        artifact_id=report_artifact.artifact_id,
        evidence_check_artifact_id=check_artifact.artifact_id,
        markdown=markdown,
        evidence_check=evidence_check,
    )


async def read_report(context: ReportAgentContext, report_id: str) -> ReportGenerationResult | None:
    async with context.sessionmaker() as session:
        report = await session.get(Report, report_id)
        if report is None or report.artifact_id is None or report.evidence_check_artifact_id is None:
            return None
        artifact = await session.get(Artifact, report.artifact_id)
        check_artifact = await session.get(Artifact, report.evidence_check_artifact_id)
        if artifact is None or check_artifact is None:
            return None
        markdown = context.artifact_store.read_text(artifact.relative_path)
        evidence_check = context.artifact_store.read_json(check_artifact.relative_path)
        report_type = artifact.kind.removeprefix("deepagents-")
        return ReportGenerationResult(
            report_id=report.report_id,
            report_type=report_type,
            status=report.status,
            artifact_id=artifact.artifact_id,
            evidence_check_artifact_id=check_artifact.artifact_id,
            markdown=markdown,
            evidence_check=evidence_check,
        )


def default_report_title(request: ReportGenerationRequest) -> str:
    label = request.report_type.replace("_", " ").title()
    return f"{label}: {', '.join(request.repo_ids)}"


def _render_agent_prompt(request: ReportGenerationRequest, evidence_bundle: dict[str, Any]) -> str:
    if request.report_type == "comparison":
        return (
            f"Generate a comparison report for repositories: {', '.join(request.repo_ids)}.\n"
            f"User prompt: {request.prompt or ''}\n"
            "Required sections: Executive Summary, Architecture Comparison, Workflow Comparison, "
            "Skill/Command Comparison, Evolution Comparison, Evidence Appendix, Source Appendix, Unsupported Claims.\n"
            "Executive Summary must be narrative only: do not count claims or say that a section contains N claim-level points.\n"
            "Architecture Comparison, Workflow Comparison, Skill/Command Comparison, and Evolution Comparison should each contain at least two direct comparative claims when evidence permits.\n"
        "Return comparative claims only. Each claim must choose one claim_type: unique_to_a, unique_to_b, "
        "shared_different, shared_same, or quantitative_diff.\n"
        "Each claim must include the exact JSON field implication_kind: design_intent, behavioral_diff, audience_diff, trade_off, or discoverability. "
        "Do not use discoverability when source paths and evidence kinds support a design, behavior, audience, or trade-off implication.\n"
        "Each claim must include the exact JSON field primary_section: executive, architecture, workflow, skill_command, or evolution. "
        "Render a factual claim fully in only its primary section; use cross-references instead of repeating the same statement.\n"
        "A valid comparison claim must say what differs or is shared between repo A and repo B; do not list each repo separately.\n"
        "Use repo_a_evidence_ids and repo_b_evidence_ids from the evidence bundle; never invent IDs.\n"
            "Only make an absence claim when the repo's full counts_by_kind has zero for that evidence kind.\n"
            "Keep raw counts, artifact hashes, and source inventory out of the narrative claims; those belong in appendices.\n"
            "Follow these example patterns for substantive implications; do not copy their repo names or evidence ids:\n"
            f"{_render_comparison_examples_for_prompt()}\n"
            "Evidence bundle summary:\n"
            f"{_render_evidence_bundle_for_prompt(evidence_bundle)}"
        )
    return (
        f"Generate a {request.report_type} report for repositories: {', '.join(request.repo_ids)}.\n"
        f"User prompt: {request.prompt or ''}\n"
        "Required sections: executive summary, architecture map, workflow map, skill/command map, "
        "evolution analysis, evidence appendix, source appendix, unsupported-claims.\n"
        "Source appendix rows must include evidence id, repo, path, line range, and commit sha when available.\n"
        "Use evidence or artifact markers for every factual claim and move uncited claims to Unsupported Claims.\n"
        "Evidence bundle summary:\n"
        f"{_render_evidence_bundle_for_prompt(evidence_bundle)}"
    )


def _render_comparison_examples_for_prompt() -> str:
    lines: list[str] = []
    for index, example in enumerate(COMPARATIVE_CLAIM_EXAMPLES, start=1):
        lines.extend(
            [
                f"Example {index}:",
                f"- claim_type: {example['claim_type']}",
                f"- implication_kind: {example['implication_kind']}",
                f"- statement: {example['statement']}",
                f"- implication: {example['implication']}",
            ]
        )
    return "\n".join(lines)


def _render_evidence_bundle_for_prompt(evidence_bundle: dict[str, Any]) -> str:
    lines = [
        f"schema_version: {evidence_bundle.get('schema_version', 1)}",
        f"requested_repo_ids: {', '.join(str(repo_id) for repo_id in evidence_bundle.get('repo_ids', []))}",
        "",
    ]
    for repo in _bundle_repos(evidence_bundle):
        evidence_items = [item for item in repo.get("evidence", []) if isinstance(item, dict)]
        artifact_items = [item for item in repo.get("artifacts", []) if isinstance(item, dict)]
        raw_sampling = repo.get("evidence_sampling")
        sampling: dict[str, Any] = raw_sampling if isinstance(raw_sampling, dict) else {}
        total_evidence = sampling.get("total_evidence_count", len(evidence_items))
        selected_evidence = sampling.get("selected_evidence_count", len(evidence_items))
        lines.append(
            "REPO "
            f"{repo.get('repo_id')} display_name={repo.get('display_name')} read_only={repo.get('read_only')} "
            f"evidence_count={total_evidence} selected_evidence_count={selected_evidence} artifact_count={len(artifact_items)} "
            f"evidence_kinds={_kind_counts(evidence_items) or 'none'}"
        )
        if sampling:
            lines.append(
                "Evidence sampling: "
                f"{selected_evidence} of {total_evidence} records selected by {sampling.get('selection_strategy', 'deterministic selection')}."
            )
        lines.append("Evidence records:")
        if evidence_items:
            for evidence in evidence_items:
                commit = evidence.get("commit_hash") or "not available"
                lines.append(
                    f"- {_evidence_marker(evidence)} | kind:{_evidence_kind(evidence)} | name:{_evidence_name(evidence)} | "
                    f"source:{_source_location(evidence)} | commit:{commit}"
                )
                snippet = evidence.get("snippet")
                if isinstance(snippet, str) and snippet.strip():
                    lines.append("  snippet:")
                    for snippet_line in snippet.splitlines()[:8]:
                        lines.append(f"    {snippet_line}")
        else:
            lines.append("- none")
        if artifact_items:
            lines.append("Artifact refs:")
            for artifact in artifact_items[:10]:
                lines.append(
                    f"- artifact:{artifact.get('artifact_id')} | kind:{artifact.get('kind')} | "
                    f"run:{artifact.get('run_id') or 'none'} | sha256:{artifact.get('sha256')}"
                )
        lines.append("")
    return "\n".join(lines).rstrip()


def _extract_agent_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        messages = result.get("messages")
        if isinstance(messages, list) and messages:
            last = messages[-1]
            content = getattr(last, "content", None)
            if content is None and isinstance(last, dict):
                content = last.get("content")
            if isinstance(content, str):
                return content
        output = result.get("output") or result.get("final")
        if isinstance(output, str):
            return output
    return str(result)


def _extract_structured_report(result: Any) -> StructuredHarnessReport | None:
    candidate: Any = None
    if isinstance(result, StructuredHarnessReport):
        return result
    if isinstance(result, dict):
        candidate = result.get("structured_response") or result.get("response")
    if isinstance(candidate, StructuredHarnessReport):
        return candidate
    if isinstance(candidate, dict):
        try:
            return StructuredHarnessReport.model_validate(candidate)
        except Exception:
            return None
    return None


def _extract_structured_comparison_report(result: Any) -> StructuredComparisonReport | None:
    candidate: Any = None
    if isinstance(result, StructuredComparisonReport):
        return result
    if isinstance(result, dict):
        candidate = result.get("structured_response") or result.get("response")
    if isinstance(candidate, StructuredComparisonReport):
        return candidate
    if isinstance(candidate, dict):
        try:
            return StructuredComparisonReport.model_validate(candidate)
        except Exception:
            return None
    return None


async def _validate_repos(context: ReportAgentContext, repo_ids: list[str]) -> None:
    async with context.sessionmaker() as session:
        for repo_id in repo_ids:
            repo = await session.get(Repo, repo_id)
            if repo is None:
                raise ValueError(f"Repository not found: {repo_id}")
            if not repo.read_only:
                raise ValueError(f"Repository is not read-only: {repo_id}")


def _first_evidence_marker(evidence_bundle: dict[str, Any]) -> str | None:
    for repo in evidence_bundle.get("repos", []):
        evidence = repo.get("evidence", [])
        if evidence:
            return f"evidence:{evidence[0]['evidence_id']}"
    return None


def _first_artifact_marker(evidence_bundle: dict[str, Any]) -> str | None:
    for repo in evidence_bundle.get("repos", []):
        artifacts = repo.get("artifacts", [])
        if artifacts:
            return f"artifact:{artifacts[0]['artifact_id']}"
    return None


def _empty_evidence_report(title: str, request: ReportGenerationRequest) -> str:
    repo_ids = ", ".join(request.repo_ids)
    return f"""# {title}

## Executive Summary

_No evidence-backed content generated._

## Architecture Map

_No evidence-backed content generated._

## Workflow Map

_No evidence-backed content generated._

## Skill/Command Map

_No evidence-backed content generated._

## Evolution Analysis

_No evidence-backed content generated._

## Evidence Appendix

- No evidence records or artifacts were available for {repo_ids}.

## Source Appendix

- No source evidence records were available for {repo_ids}.

## Unsupported Claims

- Requested {request.report_type.replace("_", " ")} report for {repo_ids}, but no evidence bundle was available.
"""


def json_dumps_bounded(value: Any, limit: int = 30_000) -> str:
    text = json_dumps(value)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated]"


def json_dumps(value: Any) -> str:
    import json

    return json.dumps(value, indent=2, sort_keys=True)
