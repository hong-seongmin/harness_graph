from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy import desc, select

from harnessgraph.db import AnalysisRun, AnalysisSnapshot, Artifact, Evidence, Repo, SearchQueryLog, utc_now
from harnessgraph.exact_search import ExactSearchHit, search_repo_exact
from harnessgraph.neo4j_graph import GraphData, Neo4jUnavailableError, get_repo_graph
from harnessgraph.qdrant_index import QdrantUnavailableError, search_semantic
from harnessgraph.retrieval_planner import (
    QUESTION_STOPWORDS,
    QUESTION_TYPES,
    RETRIEVER_NAMES,
    build_retrieval_plan,
    classify_query_rule,
    retrieval_query,
)
from harnessgraph.workflows.analysis_graph import (
    _emit_event,
    _load_json_artifact,
    _store_json_artifact,
    _store_markdown_artifact,
    persist_workflow_state,
    workflow_node,
)
from harnessgraph.workflows.context import RuntimeContext, workflow_checkpointer
from harnessgraph.workflows.state import WorkflowState, assert_artifact_ref_state, initial_workflow_state, normalize_workflow_state

QA_NODES = (
    "classify_question",
    "plan_retrieval",
    "exact_retrieve",
    "semantic_retrieve",
    "graph_retrieve",
    "merge_evidence",
    "synthesize_answer",
    "verify_claims",
    "finish",
)

QuestionType = str


def build_qa_graph(checkpointer: Any | None = None):
    graph = StateGraph(WorkflowState, context_schema=RuntimeContext)
    for node_name in QA_NODES:
        graph.add_node(node_name, cast(Any, workflow_node(node_name, globals()[node_name])))
    graph.add_edge(START, "classify_question")
    graph.add_edge("classify_question", "plan_retrieval")
    graph.add_edge("plan_retrieval", "exact_retrieve")
    graph.add_edge("exact_retrieve", "semantic_retrieve")
    graph.add_edge("semantic_retrieve", "graph_retrieve")
    graph.add_edge("graph_retrieve", "merge_evidence")
    graph.add_edge("merge_evidence", "synthesize_answer")
    graph.add_edge("synthesize_answer", "verify_claims")
    graph.add_edge("verify_claims", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer, name="harnessgraph_qa")


def qa_graph(checkpointer: Any | None = None):
    return build_qa_graph(checkpointer)


async def run_qa_workflow(*, run_id: str, context: RuntimeContext, database_url: str | None) -> WorkflowState:
    async with context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, run_id)
        if run is None:
            raise ValueError(f"Run not found: {run_id}")
        target_repo_ids = _target_repo_ids(context)
        state = initial_workflow_state(
            run_id=run_id,
            task_type="ask",
            target_repo_ids=target_repo_ids,
            current_repo_id=target_repo_ids[0] if len(target_repo_ids) == 1 else None,
        )
        run.status = "running"
        run.updated_at = utc_now()
        await session.commit()
    await _emit_event(context, run_id, "run_started", "Q&A workflow started.", {"repo_ids": target_repo_ids})

    try:
        async with workflow_checkpointer(database_url) as checkpointer:
            app = build_qa_graph(checkpointer)
            config = {"configurable": {"thread_id": f"qa:{run_id}"}}
            async for update in app.astream(state, context=context, config=config, stream_mode="updates"):
                snapshot = await app.aget_state(config)
                current_state = normalize_workflow_state(dict(snapshot.values))
                await persist_workflow_state(context, current_state)
                await _emit_event(
                    context,
                    run_id,
                    "workflow_node_update",
                    "LangGraph Q&A workflow node updated.",
                    {"nodes": sorted(update.keys())},
                )
            snapshot = await app.aget_state(config)
            final_state = normalize_workflow_state(dict(snapshot.values))
            await persist_workflow_state(context, final_state)
            return final_state
    except Exception as exc:
        await _mark_run_failed(context, run_id, f"Q&A workflow failed: {exc}")
        raise


async def classify_question(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question = _question(runtime.context)
    classification = await _classify_question(question, runtime.context)
    retrieval_plan = _build_retrieval_plan(classification["question_type"], classification["classifier"])
    artifact = await _store_json_artifact(
        runtime.context,
        "qa-question-context",
        {
            "schema_version": 1,
            "question": question,
            "question_type": classification["question_type"],
            "classifier": classification["classifier"],
            "classifier_confidence": classification["confidence"],
            "retrieval_plan": retrieval_plan,
        },
        state.get("current_repo_id"),
        state["run_id"],
    )
    event_id = await _qa_event(
        runtime.context,
        state,
        "classify_question",
        "Q&A question classified.",
        {
            "question_type": classification["question_type"],
            "classifier": classification["classifier"],
            "confidence": classification["confidence"],
            "artifact_id": artifact.artifact_id,
        },
    )
    return {
        "artifact_refs": {"qa_question_context": artifact.artifact_id},
        "event_refs": [event_id],
        "decision_log": [f"classified question as {classification['question_type']} via {classification['classifier']}"],
    }


async def plan_retrieval(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question_context = await _question_context(runtime.context, state)
    retrieval_plan = question_context["retrieval_plan"]
    artifact = await _store_json_artifact(
        runtime.context,
        "qa-retrieval-plan",
        {"schema_version": 1, "question": _question(runtime.context), **question_context},
        state.get("current_repo_id"),
        state["run_id"],
    )
    event_id = await _qa_event(
        runtime.context,
        state,
        "plan_retrieval",
        "Q&A retrieval planned.",
        {"question_type": question_context["question_type"], "retrieval_plan": retrieval_plan, "artifact_id": artifact.artifact_id},
    )
    return {
        "artifact_refs": {"qa_retrieval_plan": artifact.artifact_id},
        "retrieval_refs": [f"artifact:{artifact.artifact_id}"],
        "event_refs": [event_id],
        "decision_log": [f"planned retrieval for {question_context['question_type']}"],
    }


async def exact_retrieve(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question_context = await _question_context(runtime.context, state)
    if not _retriever_enabled(question_context, "exact"):
        artifact = await _empty_hits_artifact(runtime.context, state, "qa-exact-results", "exact")
        event_id = await _qa_event(
            runtime.context, state, "exact_retrieve", "Exact retrieval skipped.", {"artifact_id": artifact.artifact_id}
        )
        return {"artifact_refs": {"qa_exact_results": artifact.artifact_id}, "event_refs": [event_id]}

    question = _question(runtime.context)
    retrieval_query = _retrieval_query(question, state["target_repo_ids"])
    limit = _limit(runtime.context)
    hits: list[dict[str, Any]] = []
    errors: list[str] = []
    async with runtime.context["db_session_factory"]() as session:
        repos = await _selected_repos(session, state["target_repo_ids"])
        for repo in repos:
            try:
                raw_hits = search_repo_exact(repo.repo_id, Path(repo.local_path), retrieval_query, limit=limit)
                evidence_by_path = await _evidence_by_path(session, repo.repo_id)
                hits.extend(_exact_hit_dict(hit, evidence_by_path.get(hit.path)) for hit in raw_hits[:limit])
            except FileNotFoundError as exc:
                errors.append(str(exc))
    artifact = await _store_json_artifact(
        runtime.context, "qa-exact-results", {"schema_version": 1, "hits": hits}, state.get("current_repo_id"), state["run_id"]
    )
    event_id = await _qa_event(
        runtime.context,
        state,
        "exact_retrieve",
        "Exact retrieval completed.",
        {"hit_count": len(hits), "artifact_id": artifact.artifact_id, "retrieval_query": retrieval_query},
    )
    return {
        "artifact_refs": {"qa_exact_results": artifact.artifact_id},
        "retrieval_refs": [f"artifact:{artifact.artifact_id}"],
        "evidence_refs": _evidence_ids(hits),
        "event_refs": [event_id],
        "errors": errors,
    }


async def semantic_retrieve(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question_context = await _question_context(runtime.context, state)
    if not _retriever_enabled(question_context, "semantic"):
        artifact = await _empty_hits_artifact(runtime.context, state, "qa-semantic-results", "semantic")
        event_id = await _qa_event(
            runtime.context,
            state,
            "semantic_retrieve",
            "Semantic retrieval skipped by question plan.",
            {"artifact_id": artifact.artifact_id},
        )
        return {"artifact_refs": {"qa_semantic_results": artifact.artifact_id}, "event_refs": [event_id]}

    qdrant_service = runtime.context["qdrant_service"]
    if qdrant_service is None:
        event_id = await _qa_event(runtime.context, state, "semantic_retrieve", "Semantic retrieval skipped; Qdrant is not configured.")
        return {"event_refs": [event_id], "decision_log": ["semantic retrieval skipped because qdrant service is not configured"]}

    question = _retrieval_query(_question(runtime.context), state["target_repo_ids"])
    limit = min(5, _limit(runtime.context))
    hits: list[dict[str, Any]] = []
    errors: list[str] = []
    for repo_id in state["target_repo_ids"]:
        try:
            results = search_semantic(
                client=qdrant_service.client,
                embedding_provider=qdrant_service.embedding_provider,
                repo_id=repo_id,
                query=question,
                mode="hybrid",
                limit=limit,
                collection_prefix=qdrant_service.collection_prefix,
            )
            hits.extend(_semantic_hit_dict(repo_id, result) for result in results)
        except (QdrantUnavailableError, Exception) as exc:
            errors.append(f"{repo_id}: Qdrant semantic retrieval failed: {exc}")
    artifact = await _store_json_artifact(
        runtime.context, "qa-semantic-results", {"schema_version": 1, "hits": hits}, state.get("current_repo_id"), state["run_id"]
    )
    event_type = "semantic_retrieve"
    message = "Semantic retrieval completed." if not errors else "Semantic retrieval failed for one or more repos."
    event_id = await _qa_event(
        runtime.context, state, event_type, message, {"hit_count": len(hits), "errors": errors, "artifact_id": artifact.artifact_id}
    )
    return {
        "artifact_refs": {"qa_semantic_results": artifact.artifact_id},
        "retrieval_refs": [f"artifact:{artifact.artifact_id}"],
        "evidence_refs": _evidence_ids(hits),
        "event_refs": [event_id],
        "errors": errors,
    }


async def graph_retrieve(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question_context = await _question_context(runtime.context, state)
    if not _retriever_enabled(question_context, "graph") and not _retriever_enabled(question_context, "operation"):
        artifact = await _empty_hits_artifact(runtime.context, state, "qa-graph-results", "graph")
        event_id = await _qa_event(
            runtime.context, state, "graph_retrieve", "Graph retrieval skipped by question plan.", {"artifact_id": artifact.artifact_id}
        )
        return {"artifact_refs": {"qa_graph_results": artifact.artifact_id}, "event_refs": [event_id]}

    neo4j_service = runtime.context["neo4j_service"]
    if neo4j_service is None and not _retriever_enabled(question_context, "operation"):
        event_id = await _qa_event(runtime.context, state, "graph_retrieve", "Graph retrieval skipped; Neo4j is not configured.")
        return {"event_refs": [event_id], "decision_log": ["graph retrieval skipped because neo4j service is not configured"]}

    question = _retrieval_query(_question(runtime.context), state["target_repo_ids"])
    limit = min(5, _limit(runtime.context))
    hits: list[dict[str, Any]] = []
    errors: list[str] = []
    for repo_id in state["target_repo_ids"]:
        if _retriever_enabled(question_context, "operation"):
            try:
                hits.extend(await _operation_projection_hits(runtime.context, repo_id, question, limit))
            except Exception as exc:
                errors.append(f"{repo_id}: operation projection retrieval failed: {exc}")
        if neo4j_service is None:
            continue
        try:
            graph = get_repo_graph(neo4j_service.client, repo_id, view="overview")
            hits.extend(_graph_hit_dict(repo_id, hit) for hit in _graph_hits(graph, repo_id, question, limit))
        except (Neo4jUnavailableError, Exception) as exc:
            errors.append(f"{repo_id}: Neo4j graph retrieval failed: {exc}")
    artifact = await _store_json_artifact(
        runtime.context, "qa-graph-results", {"schema_version": 1, "hits": hits}, state.get("current_repo_id"), state["run_id"]
    )
    message = "Graph retrieval completed." if not errors else "Graph retrieval failed for one or more repos."
    event_id = await _qa_event(
        runtime.context, state, "graph_retrieve", message, {"hit_count": len(hits), "errors": errors, "artifact_id": artifact.artifact_id}
    )
    return {
        "artifact_refs": {"qa_graph_results": artifact.artifact_id},
        "retrieval_refs": [f"artifact:{artifact.artifact_id}"],
        "evidence_refs": _evidence_ids(hits),
        "event_refs": [event_id],
        "errors": errors,
    }


async def merge_evidence(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    question_context = await _question_context(runtime.context, state)
    all_hits: list[dict[str, Any]] = []
    for ref_name in ("qa_exact_results", "qa_semantic_results", "qa_graph_results"):
        artifact_id = state["artifact_refs"].get(ref_name)
        if not artifact_id:
            continue
        payload = await _load_json_artifact(runtime.context, artifact_id)
        if isinstance(payload, dict) and isinstance(payload.get("hits"), list):
            all_hits.extend(item for item in payload["hits"] if isinstance(item, dict))
    all_hits = _question_type_evidence_hits(all_hits, _limit(runtime.context), str(question_context.get("question_type") or "general"))
    artifact = await _store_json_artifact(
        runtime.context,
        "qa-evidence-bundle",
        {"schema_version": 1, "run_id": state["run_id"], "question": _question(runtime.context), "evidence": all_hits},
        state.get("current_repo_id"),
        state["run_id"],
    )
    event_id = await _qa_event(
        runtime.context,
        state,
        "merge_evidence",
        "Q&A evidence refs merged.",
        {"evidence_count": len(all_hits), "artifact_id": artifact.artifact_id},
    )
    return {
        "artifact_refs": {"qa_evidence_bundle": artifact.artifact_id},
        "evidence_refs": _evidence_ids(all_hits),
        "event_refs": [event_id],
    }


async def synthesize_answer(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    evidence_bundle = await _load_json_artifact(runtime.context, state["artifact_refs"]["qa_evidence_bundle"])
    evidence = evidence_bundle.get("evidence", []) if isinstance(evidence_bundle, dict) else []
    evidence_items = [item for item in evidence if isinstance(item, dict)]
    question_context = await _question_context(runtime.context, state)
    answer_payload = _deterministic_answer_payload(_question(runtime.context), evidence_items, state["errors"], question_context)
    response_evidence = answer_payload.pop("_response_evidence", evidence_items)
    response_payload = {
        "schema_version": 1,
        "question": _question(runtime.context),
        "repo_ids": state["target_repo_ids"],
        "run_id": state["run_id"],
        "question_type": question_context["question_type"],
        "retrieval_plan": question_context["retrieval_plan"],
        **answer_payload,
        "evidence": response_evidence,
        "retrieval_errors": state["errors"],
    }
    response_artifact = await _store_json_artifact(
        runtime.context, "qa-response", response_payload, state.get("current_repo_id"), state["run_id"]
    )
    markdown = f"# Answer\n\n{answer_payload['answer']}\n"
    answer_artifact = await _store_markdown_artifact(runtime.context, "qa-answer", markdown, state.get("current_repo_id"), state["run_id"])
    event_id = await _qa_event(
        runtime.context,
        state,
        "synthesize_answer",
        "Deterministic Q&A answer artifact written.",
        {"artifact_id": answer_artifact.artifact_id},
    )
    return {
        "artifact_refs": {"qa_response": response_artifact.artifact_id, "qa_answer": answer_artifact.artifact_id},
        "event_refs": [event_id],
        "final_report_ref": answer_artifact.artifact_id,
    }


async def verify_claims(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    response_payload = await _load_json_artifact(runtime.context, state["artifact_refs"]["qa_response"])
    if not isinstance(response_payload, dict):
        response_payload = {}
    claims = [item for item in response_payload.get("claims", []) if isinstance(item, dict)]
    evidence_items = [item for item in response_payload.get("evidence", []) if isinstance(item, dict)]
    checked_claims = _verify_claims(claims, evidence_items)
    supported_claims = [item for item in checked_claims if item.get("supported")]
    unsupported_claims = [str(item["text"]) for item in checked_claims if not item.get("supported")]
    response_payload["claims"] = supported_claims
    response_payload["unsupported_claims"] = unsupported_claims
    existing_gaps = [str(item) for item in response_payload.get("gaps", []) if isinstance(item, str)]
    response_payload["gaps"] = [*existing_gaps, *(f"Unsupported claim omitted: {claim}" for claim in unsupported_claims)]
    response_artifact = await _store_json_artifact(
        runtime.context,
        "qa-response",
        response_payload,
        state.get("current_repo_id"),
        state["run_id"],
    )
    artifact = await _store_json_artifact(
        runtime.context,
        "qa-claim-check",
        {
            "schema_version": 1,
            "run_id": state["run_id"],
            "claim_count": len(checked_claims),
            "unsupported_claims": unsupported_claims,
        },
        state.get("current_repo_id"),
        state["run_id"],
    )
    event_id = await _qa_event(
        runtime.context,
        state,
        "verify_claims",
        "Q&A claims verified deterministically.",
        {
            "artifact_id": artifact.artifact_id,
            "response_artifact_id": response_artifact.artifact_id,
            "unsupported_claim_count": len(unsupported_claims),
        },
    )
    return {
        "artifact_refs": {"qa_claim_check": artifact.artifact_id, "qa_response": response_artifact.artifact_id},
        "evidence_refs": [artifact.artifact_id],
        "event_refs": [event_id],
    }


async def finish(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    final_state = normalize_workflow_state(dict(state))
    assert_artifact_ref_state(final_state)
    qa_response_artifact_id = final_state["artifact_refs"].get("qa_response")
    response_payload: dict[str, Any] = {}
    if qa_response_artifact_id:
        loaded = await _load_json_artifact(runtime.context, qa_response_artifact_id)
        response_payload = loaded if isinstance(loaded, dict) else {}
    async with runtime.context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, state["run_id"])
        if run is None:
            raise ValueError(f"Run not found: {state['run_id']}")
        metadata = dict(run.metadata_json or {})
        metadata["workflow_state"] = dict(final_state)
        metadata["qa_response_artifact_id"] = qa_response_artifact_id
        metadata["errors"] = final_state["errors"]
        run.metadata_json = metadata
        run.status = "succeeded"
        run.updated_at = utc_now()
        if response_payload:
            session.add(_qa_search_query_log(response_payload, final_state))
        await session.commit()
    event_id = await _emit_event(
        runtime.context, state["run_id"], "qa_succeeded", "Q&A workflow finished.", {"final_report_ref": state.get("final_report_ref")}
    )
    return {"event_refs": [event_id], "decision_log": ["qa workflow finished"]}


async def _qa_event(context: RuntimeContext, state: WorkflowState, step: str, message: str, payload: dict[str, Any] | None = None) -> str:
    event_payload = {"step": step}
    event_payload.update(payload or {})
    return await _emit_event(context, state["run_id"], "workflow_node_update", message, event_payload)


def _qa_search_query_log(response_payload: dict[str, Any], state: WorkflowState) -> SearchQueryLog:
    evidence = [item for item in response_payload.get("evidence", []) if isinstance(item, dict)]
    retrieval_plan = response_payload.get("retrieval_plan") if isinstance(response_payload.get("retrieval_plan"), dict) else {}
    hit_counts = _source_counts(evidence)
    evidence_ids = _evidence_ids(evidence)
    return SearchQueryLog(
        query_id=uuid.uuid4().hex,
        query=str(response_payload.get("question") or ""),
        mode="answer",
        filters_json={
            "schema_version": 1,
            "repo_ids": state["target_repo_ids"],
            "query_type": str(response_payload.get("question_type") or "general"),
            "retrieval_query": retrieval_query(str(response_payload.get("question") or ""), state["target_repo_ids"]),
            "output_mode": "answer",
            "retrieval_plan": retrieval_plan,
            "selected_retrievers": [*retrieval_plan.get("primary", []), *retrieval_plan.get("fallback", [])]
            if isinstance(retrieval_plan, dict)
            else [],
            "skipped_retrievers": [
                item.get("retriever") for item in retrieval_plan.get("skipped", []) if isinstance(item, dict)
            ]
            if isinstance(retrieval_plan, dict)
            else [],
            "hit_counts": hit_counts,
            "dedup": {"before": len(evidence), "after": len(evidence_ids)},
            "semantic_graphrag_overlap": {"semantic_evidence": 0, "graphrag_evidence": 0, "overlap": 0, "new_from_graphrag": 0},
            "errors": [str(item) for item in response_payload.get("retrieval_errors", []) if isinstance(item, str)],
            "selected_evidence_ids": evidence_ids[:100],
            "run_id": state["run_id"],
        },
        result_count=len(evidence_ids),
    )


def _target_repo_ids(context: RuntimeContext) -> list[str]:
    repo_ids = context["model_settings"].get("repo_ids", [])
    return [str(repo_id) for repo_id in repo_ids] if isinstance(repo_ids, list) else []


def _question(context: RuntimeContext) -> str:
    return str(context["model_settings"].get("question", ""))


def _limit(context: RuntimeContext) -> int:
    value = context["model_settings"].get("limit", 8)
    return max(1, min(value if isinstance(value, int) else 8, 25))


async def _classify_question(question: str, context: RuntimeContext) -> dict[str, Any]:
    rule_result = _classify_question_rule(question)
    if rule_result["confidence"] >= 0.72:
        return rule_result
    if not _llm_classifier_enabled(context):
        return rule_result
    llm_result = await _classify_question_llm(question, context, rule_result)
    return llm_result or rule_result


def _classify_question_rule(question: str) -> dict[str, Any]:
    return classify_query_rule(question)


def _build_retrieval_plan(question_type: QuestionType, classifier: str) -> dict[str, Any]:
    return build_retrieval_plan(question_type, classifier, allow_graphrag=False)


async def _question_context(context: RuntimeContext, state: WorkflowState) -> dict[str, Any]:
    artifact_id = state["artifact_refs"].get("qa_question_context") or state["artifact_refs"].get("qa_retrieval_plan")
    if artifact_id:
        payload = await _load_json_artifact(context, artifact_id)
        if isinstance(payload, dict) and isinstance(payload.get("retrieval_plan"), dict):
            question_type = str(payload.get("question_type") or payload["retrieval_plan"].get("question_type") or "general")
            return {
                "question_type": question_type,
                "classifier": str(payload.get("classifier") or payload["retrieval_plan"].get("classifier") or "rule"),
                "retrieval_plan": payload["retrieval_plan"],
            }
    rule_result = _classify_question_rule(_question(context))
    return {
        "question_type": rule_result["question_type"],
        "classifier": rule_result["classifier"],
        "retrieval_plan": _build_retrieval_plan(rule_result["question_type"], rule_result["classifier"]),
    }


def _retriever_enabled(question_context: dict[str, Any], retriever: str) -> bool:
    plan = question_context.get("retrieval_plan")
    if not isinstance(plan, dict):
        return True
    primary = plan.get("primary")
    fallback = plan.get("fallback")
    enabled = [*primary, *fallback] if isinstance(primary, list) and isinstance(fallback, list) else list(RETRIEVER_NAMES)
    return retriever in {str(item) for item in enabled}


async def _empty_hits_artifact(context: RuntimeContext, state: WorkflowState, kind: str, retriever: str) -> Artifact:
    return await _store_json_artifact(
        context,
        kind,
        {"schema_version": 1, "retriever": retriever, "hits": [], "skipped": True},
        state.get("current_repo_id"),
        state["run_id"],
    )


def _llm_classifier_enabled(context: RuntimeContext) -> bool:
    settings = context["model_settings"]
    return (
        bool(settings.get("llm_classifier_enabled"))
        and str(settings.get("llm_provider") or "disabled") == "openai"
        and bool(os.environ.get("OPENAI_API_KEY"))
    )


async def _classify_question_llm(question: str, context: RuntimeContext, rule_result: dict[str, Any]) -> dict[str, Any] | None:
    timeout = max(0.5, float(context["model_settings"].get("llm_timeout_ms") or 3000) / 1000)
    try:
        return await asyncio.wait_for(asyncio.to_thread(_classify_question_llm_sync, question, context, rule_result), timeout=timeout)
    except Exception:
        return None


def _classify_question_llm_sync(question: str, context: RuntimeContext, rule_result: dict[str, Any]) -> dict[str, Any] | None:
    from langchain_openai import ChatOpenAI

    model = str(context["model_settings"].get("llm_model") or "gpt-5-nano")
    temperature = float(context["model_settings"].get("llm_temperature") or 0.0)
    llm = ChatOpenAI(
        model=model, temperature=temperature, timeout=max(1, int(context["model_settings"].get("llm_timeout_ms") or 3000) / 1000)
    )
    prompt = (
        "Classify the harnessGraph analyst question into exactly one JSON object with keys question_type and confidence.\n"
        "Allowed question_type values: operation_flow, definition, comparison, evolution, source_file, general.\n"
        "Do not answer the question. Do not add evidence. Return JSON only.\n\n"
        f"Rule fallback: {json.dumps(rule_result, sort_keys=True)}\n"
        f"Question: {question}"
    )
    message = llm.invoke(prompt)
    content = str(getattr(message, "content", ""))
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return None
    question_type = str(parsed.get("question_type") or "")
    if question_type not in QUESTION_TYPES:
        return None
    confidence = _float_score(parsed.get("confidence")) or 0.7
    return {"question_type": question_type, "classifier": f"llm:{model}", "confidence": min(1.0, max(0.0, confidence))}


_QUESTION_STOPWORDS = QUESTION_STOPWORDS


def _retrieval_query(question: str, repo_ids: list[str]) -> str:
    return retrieval_query(question, repo_ids)


async def _selected_repos(session: Any, repo_ids: list[str]) -> list[Repo]:
    if repo_ids:
        repos = []
        for repo_id in repo_ids:
            repo = await session.get(Repo, repo_id)
            if repo is not None:
                repos.append(repo)
        return repos
    result = await session.scalars(select(Repo).order_by(Repo.repo_id))
    return list(result)


async def _evidence_by_path(session: Any, repo_id: str) -> dict[str, list[Evidence]]:
    result = await session.scalars(select(Evidence).where(Evidence.repo_id == repo_id))
    evidence_by_path: dict[str, list[Evidence]] = {}
    for evidence in result:
        evidence_by_path.setdefault(evidence.source_path, []).append(evidence)
    return evidence_by_path


def _exact_hit_dict(hit: ExactSearchHit, evidence_records: list[Evidence] | None) -> dict[str, Any]:
    evidence_id = None
    for evidence in evidence_records or []:
        if evidence.start_line is None:
            continue
        end_line = evidence.end_line or evidence.start_line
        if evidence.start_line <= hit.line_start <= end_line:
            evidence_id = evidence.evidence_id
            break
    return {
        "source": "exact",
        "repo_id": hit.repo_id,
        "label": f"{hit.path}:{hit.line_start}",
        "path": hit.path,
        "line_start": hit.line_start,
        "line_end": hit.line_end,
        "preview": hit.text,
        "score": hit.score,
        "evidence_id": evidence_id,
        "metadata": {},
    }


def _semantic_hit_dict(repo_id: str, result: Any) -> dict[str, Any]:
    payload = result.payload
    return {
        "source": "semantic",
        "repo_id": repo_id,
        "label": str(payload.get("path") or "semantic chunk"),
        "path": _string_value(payload.get("path")),
        "line_start": _int_value(payload.get("line_start")),
        "line_end": _int_value(payload.get("line_end")),
        "preview": _string_value(payload.get("text_preview")),
        "score": float(result.score),
        "evidence_id": _string_value(payload.get("evidence_id")),
        "metadata": {
            "entity_type": _string_value(payload.get("entity_type")),
            "entity_id": _string_value(payload.get("entity_id")),
            "chunk_type": _string_value(payload.get("chunk_type")),
            "heading_path": payload.get("heading_path") if isinstance(payload.get("heading_path"), list) else [],
        },
    }


def _graph_hit_dict(repo_id: str, hit: dict[str, Any]) -> dict[str, Any]:
    return {"source": "graph", "repo_id": repo_id, **hit}


def _graph_hits(graph: GraphData, repo_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    del repo_id
    terms = _terms(query)
    phrase = query.strip().lower()
    hits: list[dict[str, Any]] = []
    for node in graph.nodes:
        haystack = f"{node.type} {node.label} {json.dumps(node.data, sort_keys=True, default=str)}".lower()
        score = _match_score(haystack, terms, phrase)
        if score <= 0:
            continue
        hits.append(
            {
                "label": f"{node.type}: {node.label}",
                "path": _string_value(node.data.get("path")),
                "line_start": _int_value(node.data.get("line_start")),
                "line_end": _int_value(node.data.get("line_end")),
                "preview": node.label,
                "score": score,
                "evidence_id": _string_value(node.data.get("evidence_id")),
                "data": dict(node.data),
                "metadata": dict(node.data),
            }
        )
    return sorted(hits, key=lambda item: (-float(item["score"]), _display_rank(item), str(item["label"])))[:limit]


async def _operation_projection_hits(context: RuntimeContext, repo_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    projection = await _load_latest_operation_projection(context, repo_id)
    if not projection:
        return []
    terms = _terms(query)
    phrase = query.strip().lower()
    hits: list[dict[str, Any]] = []
    operations = projection.get("operations")
    if not isinstance(operations, list):
        return hits
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        operation_text = " ".join(
            [
                str(operation.get("label") or ""),
                str(operation.get("summary") or ""),
                " ".join(str(node.get("label") or "") for node in operation.get("nodes", []) if isinstance(node, dict)),
                " ".join(str(edge.get("label") or edge.get("type") or "") for edge in operation.get("edges", []) if isinstance(edge, dict)),
            ]
        ).lower()
        score = _match_score(operation_text, terms, phrase)
        if score <= 0 and not _operation_label_in_query(operation, terms):
            continue
        evidence_ids = [str(item) for item in operation.get("evidence_ids", []) if isinstance(item, str)]
        primary_node = _first_evidence_node(operation)
        path = _string_value(primary_node.get("path")) if primary_node else None
        line_start = _int_value(primary_node.get("line_start")) if primary_node else None
        line_end = _int_value(primary_node.get("line_end")) if primary_node else None
        hits.append(
            {
                "source": "operation",
                "repo_id": repo_id,
                "label": str(operation.get("label") or operation.get("id") or "operation"),
                "path": path,
                "line_start": line_start,
                "line_end": line_end,
                "preview": str(operation.get("summary") or "operation projection path"),
                "score": max(score, float(operation.get("confidence") or 0.0)),
                "evidence_id": evidence_ids[0] if evidence_ids else None,
                "metadata": {
                    "operation_id": operation.get("id"),
                    "stage_counts": operation.get("stage_counts") if isinstance(operation.get("stage_counts"), dict) else {},
                    "node_count": len(operation.get("nodes", [])) if isinstance(operation.get("nodes"), list) else 0,
                    "edge_count": len(operation.get("edges", [])) if isinstance(operation.get("edges"), list) else 0,
                    "evidence_ids": evidence_ids[:20],
                    "nodes": _bounded_operation_items(operation.get("nodes")),
                    "edges": _bounded_operation_items(operation.get("edges")),
                    "groups": _bounded_operation_items(operation.get("groups")),
                },
            }
        )
    label_matched = [hit for hit in hits if _hit_label_in_query(hit, terms)]
    focused_hits = label_matched if label_matched else hits
    return sorted(focused_hits, key=lambda item: (-float(item["score"]), str(item["label"])))[:limit]


async def _load_latest_operation_projection(context: RuntimeContext, repo_id: str) -> dict[str, Any] | None:
    async with context["db_session_factory"]() as session:
        snapshot_result = await session.scalars(
            select(AnalysisSnapshot)
            .where(AnalysisSnapshot.repo_id == repo_id, AnalysisSnapshot.operation_projection_artifact_id.is_not(None))
            .order_by(desc(AnalysisSnapshot.created_at))
            .limit(1)
        )
        snapshot = snapshot_result.first()
        artifact_id = snapshot.operation_projection_artifact_id if snapshot is not None else None
        if artifact_id is None:
            run_result = await session.scalars(
                select(AnalysisRun)
                .where(AnalysisRun.repo_id == repo_id, AnalysisRun.kind == "analysis", AnalysisRun.status == "succeeded")
                .order_by(desc(AnalysisRun.updated_at))
                .limit(1)
            )
            run = run_result.first()
            metadata = dict(run.metadata_json or {}) if run is not None else {}
            artifact_ids = metadata.get("artifact_ids")
            artifact_id = artifact_ids.get("operation_projection") if isinstance(artifact_ids, dict) else None
        if not artifact_id:
            return None
        artifact = await session.get(Artifact, str(artifact_id))
        if artifact is None:
            return None
        payload = context["artifact_store"].read_json(artifact.relative_path)
        return payload if isinstance(payload, dict) else None


def _first_evidence_node(operation: dict[str, Any]) -> dict[str, Any] | None:
    for collection_name in ("nodes", "edges", "groups"):
        collection = operation.get(collection_name)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if isinstance(item, dict) and item.get("path"):
                return item
    return None


def _operation_label_in_query(operation: dict[str, Any], terms: list[str]) -> bool:
    label_terms = set(_terms(str(operation.get("label") or "")))
    return bool(label_terms & set(terms))


def _hit_label_in_query(hit: dict[str, Any], terms: list[str]) -> bool:
    label_terms = set(_terms(str(hit.get("label") or "")))
    generic = {"operation", "runtime", "workflow", "skill", "command"}
    return bool((label_terms - generic) & set(terms))


def _bounded_operation_items(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    items: list[dict[str, Any]] = []
    for item in value[:12]:
        if not isinstance(item, dict):
            continue
        items.append(
            {
                key: item.get(key)
                for key in (
                    "id",
                    "type",
                    "label",
                    "source_label",
                    "target_label",
                    "source_stage",
                    "target_stage",
                    "path",
                    "line_start",
                    "line_end",
                    "evidence_ids",
                    "evidence_id",
                    "confidence",
                )
                if key in item
            }
        )
    return items


def _deterministic_answer(question: str, evidence: list[dict[str, Any]], retrieval_errors: list[str]) -> str:
    question_context = {"question_type": "general", "retrieval_plan": _build_retrieval_plan("general", "rule")}
    return str(_deterministic_answer_payload(question, evidence, retrieval_errors, question_context)["answer"])


def _deterministic_answer_payload(
    question: str,
    evidence: list[dict[str, Any]],
    retrieval_errors: list[str],
    question_context: dict[str, Any],
) -> dict[str, Any]:
    question_type = str(question_context.get("question_type") or "general")
    if not evidence:
        answer = (
            f"No evidence-backed answer was produced for: {question}\n\n"
            "Retrieval failed or returned no matches. Check dependency health and indexing status."
            if retrieval_errors
            else f"No evidence-backed matches were found for: {question}"
        )
        return {
            "answer": answer,
            "answer_blocks": [],
            "claims": [],
            "key_findings": [],
            "graph_paths": [],
            "confidence": "low",
            "gaps": ["No supporting evidence was retrieved."],
            "unsupported_claims": [],
        }

    focused_evidence = _focused_answer_evidence(question_type, evidence)
    source_counts = _source_counts(focused_evidence)
    repo_counts = _repo_counts(focused_evidence)
    top_items = focused_evidence[:5]
    findings = [_finding_for_item(item) for item in top_items]
    answer_blocks = _answer_blocks(question, question_type, focused_evidence, findings, retrieval_errors)
    claims = _claims_for_blocks(answer_blocks)
    gaps = _gaps(source_counts, retrieval_errors)
    lines = _direct_answer_lines(
        question=question,
        question_type=question_type,
        evidence=top_items,
        findings=findings,
        source_counts=source_counts,
        repo_counts=repo_counts,
        gaps=gaps,
    )
    if retrieval_errors:
        lines.extend(["", "Diagnostics:"])
        lines.extend(f"- {error}" for error in retrieval_errors[:5])
    return {
        "answer": "\n".join(lines),
        "answer_blocks": answer_blocks,
        "claims": claims,
        "key_findings": findings,
        "graph_paths": _graph_paths(evidence),
        "confidence": _confidence(source_counts, retrieval_errors),
        "gaps": gaps,
        "unsupported_claims": [],
        "_response_evidence": focused_evidence,
    }


def _focused_answer_evidence(question_type: str, evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if question_type != "operation_flow":
        return evidence
    operation_hits = [item for item in evidence if item.get("source") in {"operation", "graphrag"}]
    if not operation_hits:
        return evidence
    primary = operation_hits[0]
    metadata = primary.get("metadata")
    operation_paths: set[str] = set()
    operation_evidence_ids: set[str] = set()
    if primary.get("evidence_id"):
        operation_evidence_ids.add(str(primary["evidence_id"]))
    if isinstance(metadata, dict):
        for evidence_id in metadata.get("evidence_ids", []):
            if isinstance(evidence_id, str):
                operation_evidence_ids.add(evidence_id)
        for key in ("nodes", "edges", "groups"):
            for item in metadata.get(key, []) if isinstance(metadata.get(key), list) else []:
                if isinstance(item, dict) and isinstance(item.get("path"), str):
                    operation_paths.add(item["path"])

    selected: list[dict[str, Any]] = []
    for item in evidence:
        path = str(item.get("path") or "")
        evidence_id = str(item.get("evidence_id") or "")
        same_operation = item is primary or (item.get("source") in {"operation", "graphrag"} and item.get("label") == primary.get("label"))
        if same_operation or evidence_id in operation_evidence_ids or path in operation_paths:
            selected.append(item)
    return _dedupe_hits(selected) or [primary]


def _dedupe_hits(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in items:
        key = _hit_key(item)
        if key in seen:
            continue
        seen.add(key)
        selected.append(item)
    return selected


def _answer_opening(question_type: str, question: str) -> str:
    if question_type == "operation_flow":
        return f"evidence-backed operation-flow answer for: {question}"
    if question_type == "definition":
        return f"evidence-backed definition answer for: {question}"
    if question_type == "comparison":
        return f"evidence-backed comparison answer for: {question}"
    if question_type == "evolution":
        return f"evidence-backed evolution answer for: {question}"
    if question_type == "source_file":
        return f"evidence-backed source/file answer for: {question}"
    return f"Could not confidently classify the question, so generic evidence-backed retrieval was used for: {question}"


def _direct_answer_lines(
    *,
    question: str,
    question_type: str,
    evidence: list[dict[str, Any]],
    findings: list[str],
    source_counts: dict[str, int],
    repo_counts: dict[str, int],
    gaps: list[str],
) -> list[str]:
    primary = evidence[0] if evidence else {}
    primary_location = _location_for_answer(primary)
    primary_preview = _preview_for_answer(primary)
    scope = _format_counts(repo_counts)
    source_summary = _format_counts(source_counts)

    if question_type == "operation_flow":
        route_label = "graph path" if primary.get("source") == "graphrag" else "operation evidence"
        lead = (
            f"The evidence-backed {route_label} for `{question}` is `{primary_location}`. "
            f"It describes {primary_preview}."
        )
        interpretation = (
            "Read this as a source-grounded execution lead: operation and graph evidence identify the likely route, "
            "while the linked files remain the source of truth."
        )
    elif question_type == "definition":
        lead = (
            f"The evidence-backed definition for `{question}` centers on `{primary_location}`. "
            f"It describes {primary_preview}."
        )
        interpretation = (
            "Use the linked evidence as the definition boundary; related graph or exact hits are supporting context, "
            "not independent claims."
        )
    elif question_type == "comparison":
        lead = (
            f"Evidence-backed comparison answer for: {question}. "
            f"The retrieved bundle spans {scope}, with the strongest signal at `{primary_location}`."
        )
        interpretation = "The comparison should be treated as evidence coverage until a report turns those leads into explicit comparative claims."
    elif question_type == "evolution":
        lead = (
            f"Evidence-backed evolution answer for: {question}. "
            f"The strongest retrieved source is `{primary_location}`, which describes {primary_preview}."
        )
        interpretation = "This answer does not infer chronology beyond retrieved source or timeline evidence."
    elif question_type == "source_file":
        lead = (
            f"Evidence-backed source/file answer for: {question}. "
            f"The best file lead is `{primary_location}`, backed by {source_summary}."
        )
        interpretation = "Open the linked source range before treating the file match as a final implementation location."
    else:
        lead = (
            f"Generic evidence-backed answer for: {question}. "
            f"The strongest retrieved source is `{primary_location}`, which describes {primary_preview}."
        )
        interpretation = "The query was broad, so the result is an evidence lead rather than a specialized conclusion."

    lines = [lead, "", interpretation]
    if gaps:
        lines.append("")
        lines.append("Evidence limits:")
        lines.extend(f"- {gap}" for gap in gaps[:3])
    return lines


def _location_for_answer(item: dict[str, Any]) -> str:
    location = item.get("path") or item.get("label") or "retrieved evidence"
    line_start = item.get("line_start")
    if line_start is None:
        return str(location)
    return f"{location}:{line_start}-{item.get('line_end') or line_start}"


def _preview_for_answer(item: dict[str, Any]) -> str:
    preview = str(item.get("preview") or item.get("label") or "the matched harness evidence").strip()
    compact = " ".join(preview.split())
    if not compact:
        return "the matched harness evidence"
    return compact[:240] + ("..." if len(compact) > 240 else "")


def _answer_blocks(
    question: str,
    question_type: str,
    evidence: list[dict[str, Any]],
    findings: list[str],
    retrieval_errors: list[str],
) -> list[dict[str, Any]]:
    if question_type == "operation_flow":
        return _operation_flow_blocks(evidence, findings, retrieval_errors)
    if question_type == "definition":
        return _definition_blocks(evidence, findings)
    if question_type == "comparison":
        return _comparison_blocks(evidence, findings)
    if question_type == "evolution":
        return _evolution_blocks(evidence, findings, retrieval_errors)
    if question_type == "source_file":
        return _source_file_blocks(evidence, findings)
    return [
        {
            "kind": "warning",
            "title": "Generic retrieval used",
            "text": f"The question was not specific enough to choose a specialized answer shape: {question}",
            "items": [],
            "metadata": {"severity": "warning"},
        },
        {"kind": "evidence_list", "title": "Evidence signals", "items": _evidence_block_items(evidence[:8])},
    ]


def _operation_flow_blocks(evidence: list[dict[str, Any]], findings: list[str], retrieval_errors: list[str]) -> list[dict[str, Any]]:
    operation_hits = [item for item in evidence if item.get("source") in {"operation", "graphrag"}]
    primary = operation_hits[0] if operation_hits else evidence[0]
    raw_metadata = primary.get("metadata")
    metadata: dict[str, Any] = raw_metadata if isinstance(raw_metadata, dict) else {}
    nodes = metadata.get("nodes") if isinstance(metadata.get("nodes"), list) else []
    edges = metadata.get("edges") if isinstance(metadata.get("edges"), list) else []
    groups = metadata.get("groups") if isinstance(metadata.get("groups"), list) else []
    return [
        {
            "kind": "summary",
            "title": "Execution summary",
            "text": str(primary.get("preview") or "The operation path is backed by the evidence bundle."),
            "items": [{"label": item} for item in findings[:4]],
            "metadata": {"evidence_ids": _evidence_ids(evidence), "retrieval_errors": retrieval_errors},
        },
        {
            "kind": "lane_graph",
            "title": "Mini lane graph",
            "items": [
                {"lane": "nodes", "items": nodes},
                {"lane": "edges", "items": edges},
                {"lane": "grouped_relations", "items": groups},
            ],
            "metadata": {"operation_id": metadata.get("operation_id"), "stage_counts": metadata.get("stage_counts", {})},
        },
        {"kind": "evidence_list", "title": "Source evidence", "items": _evidence_block_items(evidence[:8])},
    ]


def _definition_blocks(evidence: list[dict[str, Any]], findings: list[str]) -> list[dict[str, Any]]:
    primary = evidence[0]
    return [
        {
            "kind": "entity_card",
            "title": str(primary.get("label") or "Matched entity"),
            "text": str(primary.get("preview") or "The matched entity is defined by the linked source evidence."),
            "items": [{"label": item} for item in findings[:3]],
            "metadata": {"repo_id": primary.get("repo_id"), "path": primary.get("path")},
        },
        {"kind": "evidence_list", "title": "Definition evidence", "items": _evidence_block_items(evidence[:8])},
    ]


def _comparison_blocks(evidence: list[dict[str, Any]], findings: list[str]) -> list[dict[str, Any]]:
    repos = sorted(_repo_counts(evidence))
    rows = []
    for repo_id in repos:
        repo_items = [item for item in evidence if item.get("repo_id") == repo_id]
        rows.append(
            {"repo": repo_id, "evidence": len(repo_items), "top_signal": _finding_for_item(repo_items[0]) if repo_items else "No evidence"}
        )
    return [
        {"kind": "comparison_table", "title": "Side-by-side evidence", "columns": ["repo", "evidence", "top_signal"], "rows": rows},
        {"kind": "evidence_list", "title": "Comparison evidence", "items": _evidence_block_items(evidence[:10])},
        {"kind": "summary", "title": "Comparison notes", "items": [{"label": item} for item in findings[:4]]},
    ]


def _evolution_blocks(evidence: list[dict[str, Any]], findings: list[str], retrieval_errors: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "kind": "timeline_excerpt",
            "title": "Timeline evidence",
            "text": "Evolution answers use commit/source evidence. Full operation graph reconstruction is intentionally not inferred here.",
            "items": _evidence_block_items(evidence[:10]),
            "metadata": {"retrieval_errors": retrieval_errors},
        },
        {"kind": "summary", "title": "Change signals", "items": [{"label": item} for item in findings[:5]]},
    ]


def _source_file_blocks(evidence: list[dict[str, Any]], findings: list[str]) -> list[dict[str, Any]]:
    return [
        {"kind": "file_list", "title": "Source files", "items": _evidence_block_items(evidence[:12])},
        {"kind": "summary", "title": "Why these files", "items": [{"label": item} for item in findings[:4]]},
    ]


def _evidence_block_items(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in evidence:
        items.append(
            {
                "source": item.get("source"),
                "repo_id": item.get("repo_id"),
                "label": item.get("label"),
                "path": item.get("path"),
                "line_start": item.get("line_start"),
                "line_end": item.get("line_end"),
                "evidence_id": item.get("evidence_id"),
                "preview": item.get("preview"),
                "score": item.get("score"),
            }
        )
    return items


def _claims_for_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in blocks:
        evidence_ids = _block_evidence_ids(block)
        text = str(block.get("text") or block.get("title") or "").strip()
        if text and evidence_ids and text not in seen:
            claims.append({"text": text, "evidence_ids": evidence_ids, "supported": bool(evidence_ids)})
            seen.add(text)
        for item in block.get("items", []) if isinstance(block.get("items"), list) else []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or item.get("preview") or "").strip()
            item_evidence_ids = [str(item.get("evidence_id"))] if item.get("evidence_id") else []
            if label and item_evidence_ids and label not in seen:
                claims.append({"text": label, "evidence_ids": item_evidence_ids, "supported": bool(item_evidence_ids)})
                seen.add(label)
    return claims[:24]


def _block_evidence_ids(block: dict[str, Any]) -> list[str]:
    values: list[str] = []
    metadata = block.get("metadata")
    if isinstance(metadata, dict) and isinstance(metadata.get("evidence_ids"), list):
        values.extend(str(item) for item in metadata["evidence_ids"] if isinstance(item, str))
    for item in block.get("items", []) if isinstance(block.get("items"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("evidence_id"), str):
            values.append(item["evidence_id"])
    return list(dict.fromkeys(values))[:12]


def _verify_claims(claims: list[dict[str, Any]], evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    evidence_by_id = {str(item.get("evidence_id")): item for item in evidence if item.get("evidence_id")}
    checked: list[dict[str, Any]] = []
    for claim in claims:
        text = str(claim.get("text") or "")
        evidence_ids = [str(item) for item in claim.get("evidence_ids", []) if isinstance(item, str)]
        support_score = sum(_claim_support_score(text, evidence_by_id.get(evidence_id, {})) for evidence_id in evidence_ids)
        threshold = 1 if len(_claim_terms(text)) <= 2 else 3
        supported = bool(evidence_ids) and support_score >= threshold
        checked.append(
            {
                "text": text,
                "evidence_ids": evidence_ids,
                "supported": supported,
                "unsupported_reason": None
                if supported
                else "Linked evidence did not contain enough matching entity, path, or operation terms.",
            }
        )
    return checked


def _claim_support_score(claim_text: str, evidence: dict[str, Any]) -> int:
    support_text = " ".join(str(evidence.get(field) or "") for field in ("preview", "label", "path", "repo_id", "source")).lower()
    metadata = evidence.get("metadata")
    if isinstance(metadata, dict):
        support_text += " " + json.dumps(metadata, sort_keys=True, default=str).lower()
    claim_terms = _claim_terms(claim_text)
    score = 0
    for term in claim_terms[:12]:
        if term in support_text:
            score += 1
    for path in _claim_paths(claim_text):
        if path.lower() in support_text:
            score += 4
    operation_id = _operation_id(evidence)
    if operation_id and operation_id.lower() in claim_text.lower():
        score += 5
    return score


def _claim_paths(text: str) -> list[str]:
    return [
        token.strip("`'\"()[]")
        for token in text.split()
        if "/" in token or token.endswith((".md", ".py", ".ts", ".tsx", ".json", ".yaml", ".yml"))
    ]


def _claim_terms(text: str) -> list[str]:
    short_evidence_terms = {"api", "cli", "hud", "mcp", "omc", "omx", "qa"}
    return [
        term
        for term in _terms(text)
        if term not in _QUESTION_STOPWORDS and (len(term) >= 4 or term in short_evidence_terms)
    ]


def _operation_id(evidence: dict[str, Any]) -> str | None:
    metadata = evidence.get("metadata")
    if isinstance(metadata, dict):
        value = metadata.get("operation_id")
        if isinstance(value, str) and value:
            return value
    return None


def _evidence_ids(hits: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    values: list[str] = []
    for hit in hits:
        evidence_id = hit.get("evidence_id")
        if isinstance(evidence_id, str) and evidence_id and evidence_id not in seen:
            seen.add(evidence_id)
            values.append(evidence_id)
    return values


def _source_counts(evidence: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in evidence:
        source = str(item.get("source") or "unknown")
        counts[source] = counts.get(source, 0) + 1
    return counts


def _repo_counts(evidence: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in evidence:
        repo_id = str(item.get("repo_id") or "unknown")
        counts[repo_id] = counts.get(repo_id, 0) + 1
    return counts


def _format_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "none"


def _finding_for_item(item: dict[str, Any]) -> str:
    location = item.get("path") or item.get("label") or "unknown source"
    line_start = item.get("line_start")
    line_range = f":{line_start}-{item.get('line_end') or line_start}" if line_start is not None else ""
    evidence_id = item.get("evidence_id")
    evidence_suffix = f" (evidence:{evidence_id})" if evidence_id else ""
    return f"[{item.get('source')}] `{item.get('repo_id')}` points to `{location}{line_range}`{evidence_suffix}"


def _graph_paths(evidence: list[dict[str, Any]]) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for item in evidence:
        if item.get("source") not in {"graph", "graphrag"}:
            continue
        label = str(item.get("label") or "")
        if label and label not in seen:
            seen.add(label)
            paths.append(label)
    return paths[:10]


def _confidence(source_counts: dict[str, int], retrieval_errors: list[str]) -> str:
    if retrieval_errors and not source_counts:
        return "low"
    if "graphrag" in source_counts:
        return "high" if len(source_counts) >= 2 else "medium"
    if {"exact", "semantic", "graph"} <= set(source_counts):
        return "high"
    if len(source_counts) >= 2:
        return "medium"
    return "low"


def _gaps(source_counts: dict[str, int], retrieval_errors: list[str]) -> list[str]:
    gaps = []
    present_sources = set(source_counts)
    if "graphrag" in present_sources:
        present_sources.update({"operation", "graph"})
    for source in ("operation", "exact", "semantic", "graph", "evolution"):
        if source not in present_sources:
            gaps.append(f"{source} retrieval did not contribute evidence.")
    gaps.extend(retrieval_errors[:5])
    return gaps


def _terms(query: str) -> list[str]:
    return [term.strip("-_./:#") for term in query.lower().split() if len(term.strip("-_./:#")) >= 2]


def _match_score(haystack: str, terms: list[str], phrase: str) -> float:
    score = 0.0
    if phrase and phrase in haystack:
        score += 2.0
    for term in terms:
        if term and term in haystack:
            score += 1.0
    return score


def _balanced_evidence_hits(hits: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    ranked = sorted(hits, key=lambda item: (-_qa_rank(item), _display_rank(item), str(item.get("label"))))
    selected: list[dict[str, Any]] = []
    selected_keys: set[tuple[str, str, str]] = set()
    for source in ("operation", "exact", "semantic", "graph"):
        for hit in ranked:
            if hit.get("source") != source:
                continue
            key = _hit_key(hit)
            if key not in selected_keys:
                selected.append(hit)
                selected_keys.add(key)
                break
        if len(selected) >= limit:
            return selected
    for hit in ranked:
        key = _hit_key(hit)
        if key in selected_keys:
            continue
        selected.append(hit)
        selected_keys.add(key)
        if len(selected) >= limit:
            break
    return selected


def _question_type_evidence_hits(hits: list[dict[str, Any]], limit: int, question_type: str) -> list[dict[str, Any]]:
    quotas = {
        "operation_flow": {"operation": 5, "graph": 3, "semantic": 3, "exact": 2},
        "definition": {"semantic": 5, "exact": 2, "operation": 1, "graph": 1},
        "source_file": {"exact": 5, "semantic": 2, "operation": 0, "graph": 0},
        "evolution": {"graph": 3, "exact": 3, "semantic": 2, "operation": 1},
        "comparison": {"operation": 3, "graph": 4, "semantic": 4, "exact": 2},
        "general": {"semantic": 4, "exact": 3, "graph": 1, "operation": 1},
    }
    quota = quotas.get(question_type, quotas["general"])
    ranked = sorted(hits, key=lambda item: (-_qa_rank(item), _display_rank(item), str(item.get("label"))))
    selected: list[dict[str, Any]] = []
    selected_keys: set[tuple[str, str, str]] = set()
    for source, count in quota.items():
        if count <= 0:
            continue
        source_hits = [hit for hit in ranked if hit.get("source") == source]
        for hit in source_hits[:count]:
            key = _hit_key(hit)
            if key in selected_keys:
                continue
            selected.append(hit)
            selected_keys.add(key)
            if len(selected) >= limit:
                return selected
    for hit in ranked:
        key = _hit_key(hit)
        if key in selected_keys:
            continue
        selected.append(hit)
        selected_keys.add(key)
        if len(selected) >= limit:
            break
    return selected


def _hit_key(hit: dict[str, Any]) -> tuple[str, str, str]:
    return (str(hit.get("source") or ""), str(hit.get("repo_id") or ""), str(hit.get("label") or hit.get("path") or ""))


def _qa_rank(item: dict[str, Any]) -> float:
    source = str(item.get("source") or "")
    source_boost = 1.5 if source == "operation" else 1.15 if source == "semantic" else 0.9 if source == "graph" else 0.0
    evidence_boost = 0.25 if item.get("evidence_id") else 0.0
    path = str(item.get("path") or "").lower()
    test_penalty = 1.75 if _looks_like_test_path(path) else 0.0
    return _float_score(item.get("score")) + source_boost + evidence_boost - test_penalty


def _float_score(value: object) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


def _looks_like_test_path(path: str) -> bool:
    return "__tests__" in path or "/tests/" in path or path.startswith("tests/") or ".test." in path or ".spec." in path


def _string_value(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int_value(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _display_rank(item: dict[str, Any]) -> int:
    data = item.get("data")
    value = data.get("display_rank") if isinstance(data, dict) else None
    if isinstance(value, bool):
        return 100000
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return 100000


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
    await _emit_event(context, run_id, "run_failed", "Q&A workflow failed.", {"error": error})
