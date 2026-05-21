from __future__ import annotations

import asyncio
import time
from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from harnessgraph.agents.report_agent import (
    DeterministicReportRunner,
    ReportAgentContext,
    ReportAgentRunner,
    ReportAgentUnavailableError,
    ReportGenerationRequest,
    build_report_runner,
    collect_evidence_bundle,
)
from harnessgraph.agents.report_agent import (
    generate_report as generate_agent_report,
)
from harnessgraph.db import AnalysisRun, Artifact, Report, utc_now
from harnessgraph.workflows.analysis_graph import (
    _emit_event,
    _store_json_artifact,
    persist_workflow_state,
    workflow_node,
)
from harnessgraph.workflows.context import RuntimeContext, workflow_checkpointer
from harnessgraph.workflows.state import WorkflowState, assert_artifact_ref_state, initial_workflow_state, normalize_workflow_state

REPORT_NODES = (
    "plan_report",
    "collect_evidence",
    "write_report",
    "verify_evidence",
    "finish",
)


def build_report_graph(checkpointer: Any | None = None):
    graph = StateGraph(WorkflowState, context_schema=RuntimeContext)
    for node_name in REPORT_NODES:
        graph.add_node(node_name, cast(Any, workflow_node(node_name, globals()[node_name])))
    graph.add_edge(START, "plan_report")
    graph.add_edge("plan_report", "collect_evidence")
    graph.add_edge("collect_evidence", "write_report")
    graph.add_edge("write_report", "verify_evidence")
    graph.add_edge("verify_evidence", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer, name="harnessgraph_report")


def comparison_report_graph(checkpointer: Any | None = None):
    return build_report_graph(checkpointer)


async def run_report_workflow(*, run_id: str, context: RuntimeContext, database_url: str | None) -> WorkflowState:
    async with context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, run_id)
        if run is None:
            raise ValueError(f"Run not found: {run_id}")
        repo_ids = _request(context).repo_ids
        state = initial_workflow_state(
            run_id=run_id,
            task_type="comparison_report" if _request(context).report_type == "comparison" else "report",
            target_repo_ids=repo_ids,
            current_repo_id=repo_ids[0] if len(repo_ids) == 1 else None,
        )
        run.status = "running"
        run.updated_at = utc_now()
        await session.commit()
    await _emit_event(context, run_id, "run_started", "Report workflow started.", {"repo_ids": _request(context).repo_ids})

    try:
        async with workflow_checkpointer(database_url) as checkpointer:
            app = build_report_graph(checkpointer)
            config = {"configurable": {"thread_id": f"report:{run_id}"}}
            async for update in app.astream(state, context=context, config=config, stream_mode="updates"):
                snapshot = await app.aget_state(config)
                current_state = normalize_workflow_state(dict(snapshot.values))
                await persist_workflow_state(context, current_state)
                await _emit_event(
                    context,
                    run_id,
                    "workflow_node_update",
                    "LangGraph report workflow node updated.",
                    {"nodes": sorted(update.keys())},
                )
            snapshot = await app.aget_state(config)
            final_state = normalize_workflow_state(dict(snapshot.values))
            await persist_workflow_state(context, final_state)
            return final_state
    except ReportAgentUnavailableError as exc:
        await _mark_run_failed(context, run_id, str(exc))
        raise
    except Exception as exc:
        await _mark_run_failed(context, run_id, f"Report workflow failed: {exc}")
        raise


async def plan_report(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    request = _request(runtime.context)
    event_id = await _report_event(
        runtime.context,
        state,
        "plan_report",
        "Report workflow planned.",
        {"report_type": request.report_type, "repo_ids": request.repo_ids},
    )
    return {"event_refs": [event_id], "decision_log": [f"planned {request.report_type} report workflow"]}


async def collect_evidence(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    bundle = await collect_evidence_bundle(_report_context(runtime.context), _request(runtime.context).repo_ids)
    artifact = await _store_json_artifact(runtime.context, "report-evidence-bundle", bundle, state.get("current_repo_id"), state["run_id"])
    event_id = await _report_event(
        runtime.context,
        state,
        "collect_evidence",
        "Report evidence refs collected.",
        {"artifact_id": artifact.artifact_id},
    )
    return {"artifact_refs": {"report_evidence_bundle": artifact.artifact_id}, "evidence_refs": _bundle_evidence_ids(bundle), "event_refs": [event_id]}


async def write_report(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    timeout_seconds = _report_node_timeout_seconds(runtime.context)
    evidence_bundle = await _load_result(runtime.context, state["artifact_refs"]["report_evidence_bundle"])
    report_context = _report_context(runtime.context)
    request = _request(runtime.context)
    runner = _runner(runtime.context) or build_report_runner(report_context)
    write_started_at = time.perf_counter()
    timing_base = {
        "node": "write_report",
        "timeout_seconds": timeout_seconds,
        "runner": _runner_name(runner),
        "report_type": request.report_type,
        "repo_ids": request.repo_ids,
        "evidence_bundle": _evidence_bundle_summary(evidence_bundle),
        "model_routing": _report_model_routing(report_context),
    }
    await _emit_event(
        runtime.context,
        state["run_id"],
        "report_generation_timing",
        "Report generation started.",
        {**timing_base, "result": "started"},
    )
    try:
        result = await asyncio.wait_for(
            generate_agent_report(
                context=report_context,
                request=request,
                runner=runner,
                evidence_bundle=evidence_bundle,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        elapsed_ms = _elapsed_ms(write_started_at)
        await _emit_event(
            runtime.context,
            state["run_id"],
            "report_generation_timing",
            "Report generation timed out.",
            {
                **timing_base,
                "result": "deepagents_timeout",
                "elapsed_ms": elapsed_ms,
                "runner_timing": _runner_timing(runner),
            },
        )
        await _emit_event(
            runtime.context,
            state["run_id"],
            "failed",
            "DeepAgents report generation timed out; writing deterministic evidence-backed fallback.",
            {"node": "write_report", "error": f"Report generation exceeded {int(timeout_seconds)}s timeout."},
        )
        fallback_runner = DeterministicReportRunner()
        fallback_started_at = time.perf_counter()
        result = await generate_agent_report(
            context=report_context,
            request=request,
            runner=fallback_runner,
            evidence_bundle=evidence_bundle,
            generator_fallback_reason=(
                f"DeepAgents exceeded {int(timeout_seconds)}s timeout; "
                "generated deterministic evidence-backed comparison scaffold."
            ),
        )
        await _emit_event(
            runtime.context,
            state["run_id"],
            "report_generation_timing",
            "Deterministic fallback report generation completed.",
            {
                **timing_base,
                "result": "fallback_success",
                "elapsed_ms": _elapsed_ms(fallback_started_at),
                "total_elapsed_ms": _elapsed_ms(write_started_at),
                "runner": _runner_name(fallback_runner),
                "runner_timing": _runner_timing(fallback_runner),
            },
        )
    else:
        result_kind = _generation_result_kind(runner, result.evidence_check)
        await _emit_event(
            runtime.context,
            state["run_id"],
            "report_generation_timing",
            "Report generation completed.",
            {
                **timing_base,
                "result": result_kind,
                "elapsed_ms": _elapsed_ms(write_started_at),
                "runner_timing": _runner_timing(runner),
            },
        )
    await _link_report_to_run(runtime.context, state["run_id"], result.report_id, result.artifact_id, result.evidence_check_artifact_id)
    quality_decisions = result.evidence_check.get("quality_decisions")
    if isinstance(quality_decisions, list) and quality_decisions:
        await _emit_event(
            runtime.context,
            state["run_id"],
            "report_quality_decision",
            "Report quality decisions recorded.",
            {"decisions": quality_decisions},
        )
    claim_flow = result.evidence_check.get("claim_flow")
    if isinstance(claim_flow, dict) and claim_flow:
        await _emit_event(
            runtime.context,
            state["run_id"],
            "report_claim_flow",
            "Report claim flow recorded.",
            claim_flow,
        )
    result_artifact = await _store_json_artifact(
        runtime.context,
        "report-result",
        {
            "schema_version": 1,
            "report_id": result.report_id,
            "report_type": result.report_type,
            "status": result.status,
            "artifact_id": result.artifact_id,
            "evidence_check_artifact_id": result.evidence_check_artifact_id,
        },
        state.get("current_repo_id"),
        state["run_id"],
    )
    await _emit_event(runtime.context, state["run_id"], "artifact_created", "Report artifact linked.", {"artifact_id": result.artifact_id, "kind": "report"})
    await _emit_event(
        runtime.context,
        state["run_id"],
        "artifact_created",
        "Report evidence-check artifact linked.",
        {"artifact_id": result.evidence_check_artifact_id, "kind": "report-evidence-check"},
    )
    event_id = await _report_event(
        runtime.context,
        state,
        "write_report",
        "Report artifact written.",
        {"report_id": result.report_id, "artifact_id": result.artifact_id},
    )
    return {
        "artifact_refs": {
            "report_result": result_artifact.artifact_id,
            "report_markdown": result.artifact_id,
            "report_evidence_check": result.evidence_check_artifact_id,
        },
        "event_refs": [event_id],
        "final_report_ref": result.artifact_id,
    }


async def verify_evidence(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    result_ref = state["artifact_refs"]["report_result"]
    result = await _load_result(runtime.context, result_ref)
    event_id = await _report_event(
        runtime.context,
        state,
        "verify_evidence",
        "Report evidence check artifact written.",
        {"evidence_check_artifact_id": result.get("evidence_check_artifact_id")},
    )
    return {"evidence_refs": [str(result.get("evidence_check_artifact_id"))], "event_refs": [event_id]}


async def finish(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    final_state = normalize_workflow_state(dict(state))
    assert_artifact_ref_state(final_state)
    result_ref = final_state["artifact_refs"].get("report_result")
    result = await _load_result(runtime.context, result_ref) if result_ref else {}
    async with runtime.context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, state["run_id"])
        if run is None:
            raise ValueError(f"Run not found: {state['run_id']}")
        metadata = dict(run.metadata_json or {})
        metadata["workflow_state"] = dict(final_state)
        metadata["report_id"] = result.get("report_id")
        metadata["artifact_ids"] = dict(final_state["artifact_refs"])
        run.metadata_json = metadata
        run.status = "succeeded"
        run.updated_at = utc_now()
        await session.commit()
    event_id = await _emit_event(runtime.context, state["run_id"], "report_succeeded", "Report workflow finished.", {"final_report_ref": state.get("final_report_ref")})
    return {"event_refs": [event_id], "decision_log": ["report workflow finished"]}


async def _report_event(context: RuntimeContext, state: WorkflowState, step: str, message: str, payload: dict[str, Any] | None = None) -> str:
    event_payload = {"step": step}
    event_payload.update(payload or {})
    return await _emit_event(context, state["run_id"], "workflow_node_update", message, event_payload)


def _request(context: RuntimeContext) -> ReportGenerationRequest:
    value = context["model_settings"].get("report_request")
    if not isinstance(value, ReportGenerationRequest):
        raise ValueError("Report workflow requires report_request in runtime context.")
    return value


def _report_context(context: RuntimeContext) -> ReportAgentContext:
    value = context["model_settings"].get("report_context")
    if not isinstance(value, ReportAgentContext):
        raise ValueError("Report workflow requires report_context in runtime context.")
    return value


def _runner(context: RuntimeContext) -> ReportAgentRunner | None:
    value = context["model_settings"].get("report_runner")
    return value if value is not None else None


def _report_node_timeout_seconds(context: RuntimeContext) -> float:
    value = context["model_settings"].get("report_node_timeout_seconds")
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return 180.0


def _elapsed_ms(started_at: float) -> int:
    return int(round((time.perf_counter() - started_at) * 1000))


def _runner_name(runner: ReportAgentRunner) -> str:
    return runner.__class__.__name__


def _runner_timing(runner: ReportAgentRunner) -> dict[str, Any]:
    timing = getattr(runner, "last_timing", None)
    return dict(timing) if isinstance(timing, dict) else {}


def _generation_result_kind(runner: ReportAgentRunner, evidence_check: dict[str, Any]) -> str:
    if evidence_check.get("generator_fallback"):
        return "fallback_success"
    if _runner_name(runner) == "DeterministicReportRunner":
        return "deterministic_success"
    return "deepagents_success"


def _report_model_routing(context: ReportAgentContext) -> dict[str, str]:
    base_model = context.model_name or "unset"
    return {
        "orchestrator": base_model,
        "surface_diff_analyst": context.surface_model_name or base_model,
        "behavioral_diff_analyst": context.behavior_model_name or base_model,
        "design_implication_analyst": context.implication_model_name or base_model,
        "comparison_evidence_checker": context.checker_model_name or base_model,
        "comparison_report_writer": context.writer_model_name or base_model,
        "critic": context.critic_model_name or base_model,
    }


def _evidence_bundle_summary(bundle: dict[str, Any]) -> dict[str, Any]:
    repo_count = 0
    evidence_count = 0
    artifact_count = 0
    snippet_chars = 0
    kinds: dict[str, int] = {}
    for repo in bundle.get("repos", []):
        if not isinstance(repo, dict):
            continue
        repo_count += 1
        evidence_items = repo.get("evidence", [])
        if isinstance(evidence_items, list):
            evidence_count += len(evidence_items)
            for evidence in evidence_items:
                if not isinstance(evidence, dict):
                    continue
                kind = str(evidence.get("kind") or evidence.get("evidence_kind") or "unknown")
                kinds[kind] = kinds.get(kind, 0) + 1
                snippet = evidence.get("snippet")
                if isinstance(snippet, str):
                    snippet_chars += len(snippet)
        artifacts = repo.get("artifacts", [])
        if isinstance(artifacts, list):
            artifact_count += len(artifacts)
    return {
        "repo_count": repo_count,
        "evidence_count": evidence_count,
        "artifact_count": artifact_count,
        "snippet_chars": snippet_chars,
        "kinds": kinds,
    }


def _bundle_evidence_ids(bundle: dict[str, Any]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for repo in bundle.get("repos", []):
        if not isinstance(repo, dict):
            continue
        for evidence in repo.get("evidence", []):
            if not isinstance(evidence, dict):
                continue
            evidence_id = evidence.get("evidence_id")
            if isinstance(evidence_id, str) and evidence_id not in seen:
                seen.add(evidence_id)
                values.append(evidence_id)
    return values


async def _link_report_to_run(context: RuntimeContext, run_id: str, report_id: str, artifact_id: str, check_artifact_id: str) -> None:
    async with context["db_session_factory"]() as session:
        for artifact_ref in (artifact_id, check_artifact_id):
            artifact = await session.get(Artifact, artifact_ref)
            if artifact is not None:
                artifact.run_id = run_id
        report = await session.get(Report, report_id)
        if report is not None:
            report.run_id = run_id
        await session.commit()


async def _load_result(context: RuntimeContext, artifact_id: str) -> dict[str, Any]:
    async with context["db_session_factory"]() as session:
        artifact = await session.get(Artifact, artifact_id)
        if artifact is None:
            raise ValueError(f"Report result artifact not found: {artifact_id}")
        payload = context["artifact_store"].read_json(artifact.relative_path)
    return payload if isinstance(payload, dict) else {}


async def _mark_run_failed(context: RuntimeContext, run_id: str, error: str) -> None:
    async with context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, run_id)
        if run is not None:
            metadata = dict(run.metadata_json or {})
            metadata["error"] = error
            run.metadata_json = metadata
            run.status = "failed"
            run.updated_at = utc_now()
            await session.commit()
    await _emit_event(context, run_id, "run_failed", "Report workflow failed.", {"error": error})
