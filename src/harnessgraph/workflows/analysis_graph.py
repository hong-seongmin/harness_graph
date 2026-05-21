from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from harnessgraph.canonical import build_canonical_indexes
from harnessgraph.chunks import build_chunks
from harnessgraph.db import (
    AnalysisRun,
    AnalysisSnapshot,
    Artifact,
    CanonicalEntity,
    CanonicalRelation,
    Evidence,
    EvidenceLink,
    Repo,
    Report,
    utc_now,
)
from harnessgraph.entities import extract_entities as extract_entity_index
from harnessgraph.entities import render_entity_map, render_workflow_map
from harnessgraph.evolution import mine_git_history, render_evolution_timeline
from harnessgraph.file_index import build_file_index, render_file_map, validate_repo_id
from harnessgraph.neo4j_graph import Neo4jUnavailableError, import_repo_graph, init_graph_schema
from harnessgraph.operation_index import build_operation_index
from harnessgraph.operation_projection import build_operation_projection
from harnessgraph.qdrant_index import QdrantUnavailableError, index_repo_chunks
from harnessgraph.workflows.context import RuntimeContext, workflow_checkpointer
from harnessgraph.workflows.state import (
    WorkflowState,
    assert_artifact_ref_state,
    initial_workflow_state,
    migrate_state_if_needed,
    normalize_workflow_state,
)

ANALYSIS_NODES = (
    "validate_targets",
    "scan_files",
    "extract_entities",
    "mine_evolution",
    "chunk_documents",
    "index_qdrant",
    "upsert_neo4j",
    "generate_deterministic_reports",
    "verify_evidence",
    "finish",
)


def build_analysis_graph(checkpointer: Any | None = None):
    graph = StateGraph(WorkflowState, context_schema=RuntimeContext)
    for node_name in ANALYSIS_NODES:
        graph.add_node(node_name, cast(Any, workflow_node(node_name, globals()[node_name])))
    graph.add_edge(START, "validate_targets")
    graph.add_edge("validate_targets", "scan_files")
    graph.add_edge("scan_files", "extract_entities")
    graph.add_edge("extract_entities", "mine_evolution")
    graph.add_edge("mine_evolution", "chunk_documents")
    graph.add_edge("chunk_documents", "index_qdrant")
    graph.add_edge("index_qdrant", "upsert_neo4j")
    graph.add_edge("upsert_neo4j", "generate_deterministic_reports")
    graph.add_edge("generate_deterministic_reports", "verify_evidence")
    graph.add_edge("verify_evidence", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer, name="harnessgraph_analysis")


async def run_analysis_workflow(
    *,
    run_id: str,
    context: RuntimeContext,
    database_url: str | None,
) -> WorkflowState:
    async with context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, run_id)
        if run is None:
            raise ValueError(f"Run not found: {run_id}")
        repo_ids = [run.repo_id] if run.repo_id else []
        existing_state = (run.metadata_json or {}).get("workflow_state")
        if isinstance(existing_state, dict):
            state = migrate_state_if_needed(existing_state)
            event = await _emit_event(context, run_id, "run_resumed", "LangGraph analysis workflow resumed.", {"run_id": run_id})
        else:
            state = initial_workflow_state(run_id=run_id, task_type="analysis", target_repo_ids=[repo_id for repo_id in repo_ids if repo_id])
            event = await _emit_event(context, run_id, "run_started", "Analysis run started.", {"repo_id": run.repo_id})
        state["event_refs"] = [*state["event_refs"], event]
        run.status = "running"
        run.updated_at = utc_now()
        await session.commit()

    async with workflow_checkpointer(database_url) as checkpointer:
        app = build_analysis_graph(checkpointer)
        config = {"configurable": {"thread_id": f"analysis:{run_id}"}}
        async for update in app.astream(state, context=context, config=config, stream_mode="updates"):
            snapshot = await app.aget_state(config)
            current_state = normalize_workflow_state(dict(snapshot.values))
            await persist_workflow_state(context, current_state)
            await _emit_event(
                context,
                run_id,
                "workflow_node_update",
                "LangGraph workflow node updated.",
                {"nodes": sorted(update.keys())},
            )
        snapshot = await app.aget_state(config)
        final_state = normalize_workflow_state(dict(snapshot.values))
        await persist_workflow_state(context, final_state)
        return final_state


def repo_analysis_graph(checkpointer: Any | None = None):
    return build_analysis_graph(checkpointer)


def workflow_node(
    node_name: str,
    node_func: Callable[[WorkflowState, Runtime[RuntimeContext]], Awaitable[dict[str, Any]]],
) -> Callable[[WorkflowState, Runtime[RuntimeContext]], Awaitable[dict[str, Any]]]:
    async def wrapped(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
        started = await _emit_event(runtime.context, state["run_id"], "started", f"{node_name} started.", {"node": node_name})
        try:
            update = await node_func(state, runtime)
        except Exception as exc:
            await _emit_event(
                runtime.context,
                state["run_id"],
                "failed",
                f"{node_name} failed.",
                {"node": node_name, "error": str(exc)},
            )
            raise
        completed = await _emit_event(
            runtime.context,
            state["run_id"],
            "completed",
            f"{node_name} completed.",
            {"node": node_name},
        )
        event_refs = [started, *[str(event_id) for event_id in update.get("event_refs", [])], completed]
        return {**update, "event_refs": event_refs}

    return wrapped


async def validate_targets(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Validating read-only repository target.", "validate_targets")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Repository target validated.",
            "validate_targets",
            {"path": str(repo_path)},
        )
    )
    return {
        "current_repo_id": repo.repo_id,
        "event_refs": event_refs,
        "decision_log": [f"validated read-only target for {repo.repo_id}"],
    }


async def scan_files(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Scanning file tree.", "scan_files")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    file_index = build_file_index(repo.repo_id, repo_path)
    file_artifact = await _store_json_artifact(runtime.context, "file-index", file_index, repo.repo_id, state["run_id"])
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "File tree scanned and files classified.",
            "scan_files",
            {"file_count": file_index["file_count"], "artifact_id": file_artifact.artifact_id},
        )
    )
    return {
        "artifact_refs": {"file_index": file_artifact.artifact_id},
        "event_refs": event_refs,
        "decision_log": [f"stored file-index artifact {file_artifact.artifact_id}"],
    }


async def extract_entities(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Extracting harness entities.", "extract_entities")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    file_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["file_index"])
    entity_index = extract_entities_from_index(repo_path, file_index)
    evidence_ids = await _emit_entity_evidence(runtime.context, repo.repo_id, entity_index, state["run_id"])
    entity_artifact = await _store_json_artifact(runtime.context, "entity-index", entity_index, repo.repo_id, state["run_id"])
    evidence_manifest = await _store_json_artifact(
        runtime.context,
        "entity-evidence-manifest",
        {
            "schema_version": 1,
            "repo_id": repo.repo_id,
            "run_id": state["run_id"],
            "evidence_count": len(evidence_ids),
            "evidence_ids": evidence_ids,
        },
        repo.repo_id,
        state["run_id"],
    )
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Harness entities extracted.",
            "extract_entities",
            {"entity_count": entity_index["entity_count"], "artifact_id": entity_artifact.artifact_id},
        )
    )
    return {
        "artifact_refs": {"entity_index": entity_artifact.artifact_id, "entity_evidence_manifest": evidence_manifest.artifact_id},
        "event_refs": event_refs,
        "decision_log": [f"stored entity-index artifact {entity_artifact.artifact_id}"],
    }


async def mine_evolution(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Mining git evolution history.", "mine_evolution")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    entity_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["entity_index"])
    evolution_index = mine_git_history(repo_path)
    evidence_ids = await _emit_evolution_evidence(runtime.context, repo.repo_id, evolution_index, state["run_id"])
    evolution_artifact = await _store_json_artifact(runtime.context, "evolution-index", evolution_index, repo.repo_id, state["run_id"])
    canonical_indexes = build_canonical_indexes(repo_id=repo.repo_id, entity_index=entity_index, evolution_index=evolution_index)
    canonical_entity_artifact = await _store_json_artifact(
        runtime.context,
        "canonical-entity-index",
        canonical_indexes["canonical_entity_index"],
        repo.repo_id,
        state["run_id"],
    )
    canonical_relation_artifact = await _store_json_artifact(
        runtime.context,
        "canonical-relation-index",
        canonical_indexes["canonical_relation_index"],
        repo.repo_id,
        state["run_id"],
    )
    operation_index = build_operation_index(
        repo.repo_id,
        repo_path,
        entity_index=entity_index,
        run_id=state["run_id"],
    )
    operation_evidence_ids = await _emit_operation_evidence(runtime.context, repo.repo_id, operation_index, state["run_id"])
    operation_artifact = await _store_json_artifact(
        runtime.context,
        "operation-index",
        operation_index,
        repo.repo_id,
        state["run_id"],
    )
    operation_projection = build_operation_projection(operation_index, source="analysis")
    operation_projection_artifact = await _store_json_artifact(
        runtime.context,
        "operation-projection",
        operation_projection,
        repo.repo_id,
        state["run_id"],
    )
    graph_projection_artifact = await _store_json_artifact(
        runtime.context,
        "graph-projection-index",
        canonical_indexes["graph_projection_index"],
        repo.repo_id,
        state["run_id"],
    )
    await _persist_canonical_indexes(
        runtime.context,
        repo_id=repo.repo_id,
        run_id=state["run_id"],
        artifact_refs={
            "file_index": state["artifact_refs"].get("file_index"),
            "entity_index": state["artifact_refs"].get("entity_index"),
            "canonical_entity_index": canonical_entity_artifact.artifact_id,
            "canonical_relation_index": canonical_relation_artifact.artifact_id,
            "graph_projection_index": graph_projection_artifact.artifact_id,
            "evolution_index": evolution_artifact.artifact_id,
            "operation_index": operation_artifact.artifact_id,
            "operation_projection": operation_projection_artifact.artifact_id,
        },
        canonical_indexes=canonical_indexes,
    )
    evidence_manifest = await _store_json_artifact(
        runtime.context,
        "evolution-evidence-manifest",
        {
            "schema_version": 1,
            "repo_id": repo.repo_id,
            "run_id": state["run_id"],
            "evidence_count": len(evidence_ids) + len(operation_evidence_ids),
            "evidence_ids": [*evidence_ids, *operation_evidence_ids],
            "operation_evidence_count": len(operation_evidence_ids),
        },
        repo.repo_id,
        state["run_id"],
    )
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Git evolution history mined.",
            "mine_evolution",
            {
                "event_count": len(evolution_index.get("events", [])),
                "canonical_entity_count": canonical_indexes["canonical_entity_index"]["entity_count"],
                "operation_edge_count": operation_index["summary"]["edge_count"],
                "warnings": evolution_index.get("warnings", []),
                "artifact_id": evolution_artifact.artifact_id,
                "projection_artifact_id": graph_projection_artifact.artifact_id,
                "operation_artifact_id": operation_artifact.artifact_id,
                "operation_projection_artifact_id": operation_projection_artifact.artifact_id,
            },
        )
    )
    return {
        "artifact_refs": {
            "evolution_index": evolution_artifact.artifact_id,
            "evolution_evidence_manifest": evidence_manifest.artifact_id,
            "canonical_entity_index": canonical_entity_artifact.artifact_id,
            "canonical_relation_index": canonical_relation_artifact.artifact_id,
            "graph_projection_index": graph_projection_artifact.artifact_id,
            "operation_index": operation_artifact.artifact_id,
            "operation_projection": operation_projection_artifact.artifact_id,
        },
        "event_refs": event_refs,
        "decision_log": [
            f"stored evolution-index artifact {evolution_artifact.artifact_id}",
            f"stored graph-projection-index artifact {graph_projection_artifact.artifact_id}",
            f"stored operation-index artifact {operation_artifact.artifact_id}",
            f"stored operation-projection artifact {operation_projection_artifact.artifact_id}",
        ],
    }


async def chunk_documents(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Chunking source-backed documents.", "chunk_documents")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    file_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["file_index"])
    chunks = build_chunks(repo.repo_id, repo_path, file_index, run_id=state["run_id"])
    evidence_ids = await _emit_chunk_evidence(runtime.context, repo.repo_id, chunks)
    payload = {
        "schema_version": 1,
        "repo_id": repo.repo_id,
        "run_id": state["run_id"],
        "chunk_count": len(chunks),
        "chunks": [{"text": chunk.text, "payload": chunk.payload} for chunk in chunks],
    }
    chunk_artifact = await _store_json_artifact(runtime.context, "document-chunks", payload, repo.repo_id, state["run_id"])
    evidence_manifest = await _store_json_artifact(
        runtime.context,
        "chunk-evidence-manifest",
        {
            "schema_version": 1,
            "repo_id": repo.repo_id,
            "run_id": state["run_id"],
            "evidence_count": len(evidence_ids),
            "evidence_ids": evidence_ids,
        },
        repo.repo_id,
        state["run_id"],
    )
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Source-backed documents chunked.",
            "chunk_documents",
            {"chunk_count": len(chunks), "artifact_id": chunk_artifact.artifact_id},
        )
    )
    return {
        "artifact_refs": {"document_chunks": chunk_artifact.artifact_id, "chunk_evidence_manifest": evidence_manifest.artifact_id},
        "event_refs": event_refs,
        "decision_log": [f"stored document-chunks artifact {chunk_artifact.artifact_id}"],
    }


async def index_qdrant(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    qdrant_service = runtime.context["qdrant_service"]
    if qdrant_service is None:
        event_id = await _emit_step(runtime.context, state, "step_skipped", "Qdrant indexing skipped; service is not configured.", "index_qdrant")
        return {"event_refs": [event_id], "decision_log": ["skipped qdrant indexing because no qdrant service was supplied"]}

    event_refs = [await _emit_step(runtime.context, state, "step_started", "Indexing chunks in Qdrant.", "index_qdrant")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    try:
        result = index_repo_chunks(
            client=qdrant_service.client,
            embedding_provider=qdrant_service.embedding_provider,
            repo_id=repo.repo_id,
            repo_path=repo_path,
            run_id=state["run_id"],
            collection_prefix=qdrant_service.collection_prefix,
        )
    except QdrantUnavailableError as exc:
        event_refs.append(
            await _emit_step(runtime.context, state, "step_failed", "Qdrant indexing unavailable.", "index_qdrant", {"error": str(exc)})
        )
        event_refs.append(
            await _emit_event(runtime.context, state["run_id"], "failed", "index_qdrant failed.", {"node": "index_qdrant", "error": str(exc)})
        )
        return {"event_refs": event_refs, "errors": [f"Qdrant indexing failed: {exc}"]}
    except Exception as exc:
        event_refs.append(
            await _emit_step(runtime.context, state, "step_failed", "Qdrant indexing unavailable.", "index_qdrant", {"error": str(exc)})
        )
        event_refs.append(
            await _emit_event(runtime.context, state["run_id"], "failed", "index_qdrant failed.", {"node": "index_qdrant", "error": str(exc)})
        )
        return {"event_refs": event_refs, "errors": [f"Qdrant indexing failed: {exc}"]}

    retrieval_ref = f"qdrant:{result.collection_name}"
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Qdrant chunks indexed.",
            "index_qdrant",
            {"collection_name": result.collection_name, "chunk_count": result.chunk_count},
        )
    )
    return {"retrieval_refs": [retrieval_ref], "event_refs": event_refs, "decision_log": [f"indexed qdrant collection {result.collection_name}"]}


async def upsert_neo4j(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    neo4j_service = runtime.context["neo4j_service"]
    if neo4j_service is None:
        event_id = await _emit_step(runtime.context, state, "step_skipped", "Neo4j import skipped; service is not configured.", "upsert_neo4j")
        return {"event_refs": [event_id], "decision_log": ["skipped neo4j import because no neo4j service was supplied"]}

    event_refs = [await _emit_step(runtime.context, state, "step_started", "Upserting evidence-backed graph in Neo4j.", "upsert_neo4j")]
    repo = await _current_repo(runtime.context, state)
    repo_path = _validate_repo_target(repo)
    try:
        init_graph_schema(neo4j_service.client)
        result = import_repo_graph(neo4j_service.client, repo.repo_id, repo_path, run_id=state["run_id"])
    except Neo4jUnavailableError as exc:
        event_refs.append(
            await _emit_step(runtime.context, state, "step_failed", "Neo4j import unavailable.", "upsert_neo4j", {"error": str(exc)})
        )
        event_refs.append(
            await _emit_event(runtime.context, state["run_id"], "failed", "upsert_neo4j failed.", {"node": "upsert_neo4j", "error": str(exc)})
        )
        return {"event_refs": event_refs, "errors": [f"Neo4j graph import failed: {exc}"]}
    except Exception as exc:
        event_refs.append(
            await _emit_step(runtime.context, state, "step_failed", "Neo4j import unavailable.", "upsert_neo4j", {"error": str(exc)})
        )
        event_refs.append(
            await _emit_event(runtime.context, state["run_id"], "failed", "upsert_neo4j failed.", {"node": "upsert_neo4j", "error": str(exc)})
        )
        return {"event_refs": event_refs, "errors": [f"Neo4j graph import failed: {exc}"]}

    retrieval_ref = f"neo4j:{repo.repo_id}"
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Neo4j graph upserted.",
            "upsert_neo4j",
            {"node_count": result.node_count, "edge_count": result.edge_count},
        )
    )
    return {"retrieval_refs": [retrieval_ref], "event_refs": event_refs, "decision_log": [f"upserted neo4j graph for {repo.repo_id}"]}


async def generate_deterministic_reports(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Writing deterministic Markdown reports.", "generate_deterministic_reports")]
    repo = await _current_repo(runtime.context, state)
    file_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["file_index"])
    entity_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["entity_index"])
    evolution_index = await _load_json_artifact(runtime.context, state["artifact_refs"]["evolution_index"])

    report_dir = runtime.context["reports_root"] / validate_repo_id(repo.repo_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_specs = {
        "file-map": ("File Map", "file-map.md", render_file_map(file_index)),
        "entity-map": ("Entity Map", "entity-map.md", render_entity_map(entity_index)),
        "workflow-map": ("Workflow Map", "workflow-map.md", render_workflow_map(entity_index)),
        "evolution-timeline": ("Evolution Timeline", "evolution-timeline.md", render_evolution_timeline(evolution_index, repo.repo_id)),
    }

    artifact_refs: dict[str, str] = {}
    report_index: dict[str, Any] = {"schema_version": 1, "repo_id": repo.repo_id, "run_id": state["run_id"], "reports": {}}
    async with runtime.context["db_session_factory"]() as session:
        for kind, (title, filename, content) in report_specs.items():
            path = report_dir / filename
            path.write_text(content, encoding="utf-8")
            artifact = await _store_markdown_artifact(runtime.context, kind, content, repo.repo_id, state["run_id"])
            artifact_refs[kind.replace("-", "_")] = artifact.artifact_id
            report_index["reports"][kind] = {"artifact_id": artifact.artifact_id, "path": str(path)}
            session.add(
                Report(
                    report_id=uuid.uuid4().hex,
                    title=f"{title}: {repo.repo_id}",
                    status="ready",
                    artifact_id=artifact.artifact_id,
                    run_id=state["run_id"],
                )
            )
        await session.commit()

    report_index_artifact = await _store_json_artifact(runtime.context, "report-index", report_index, repo.repo_id, state["run_id"])
    artifact_refs["report_index"] = report_index_artifact.artifact_id
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Deterministic Markdown reports written.",
            "generate_deterministic_reports",
            {"artifact_id": report_index_artifact.artifact_id},
        )
    )
    return {
        "artifact_refs": artifact_refs,
        "event_refs": event_refs,
        "decision_log": [f"stored report-index artifact {report_index_artifact.artifact_id}"],
        "final_report_ref": report_index_artifact.artifact_id,
    }


async def verify_evidence(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    event_refs = [await _emit_step(runtime.context, state, "step_started", "Verifying evidence references.", "verify_evidence")]
    missing_refs = []
    async with runtime.context["db_session_factory"]() as session:
        for name, artifact_id in state["artifact_refs"].items():
            if await session.get(Artifact, artifact_id) is None:
                missing_refs.append(f"{name}:{artifact_id}")
    payload = {
        "schema_version": 1,
        "run_id": state["run_id"],
        "repo_id": state.get("current_repo_id"),
        "missing_artifact_refs": missing_refs,
        "artifact_ref_count": len(state["artifact_refs"]),
        "state_evidence_ref_count": len(state["evidence_refs"]),
    }
    repo_id = state.get("current_repo_id")
    artifact = await _store_json_artifact(runtime.context, "evidence-check", payload, repo_id, state["run_id"])
    if missing_refs:
        event_refs.append(
            await _emit_step(runtime.context, state, "step_failed", "Evidence verification found missing artifact refs.", "verify_evidence", payload)
        )
        return {"artifact_refs": {"evidence_check": artifact.artifact_id}, "event_refs": event_refs, "errors": missing_refs}
    event_refs.append(
        await _emit_step(
            runtime.context,
            state,
            "step_succeeded",
            "Evidence references verified.",
            "verify_evidence",
            {"artifact_id": artifact.artifact_id, "artifact_ref_count": len(state["artifact_refs"])},
        )
    )
    return {
        "artifact_refs": {"evidence_check": artifact.artifact_id},
        "event_refs": event_refs,
        "decision_log": [f"verified {len(state['artifact_refs'])} artifact refs"],
    }


async def finish(state: WorkflowState, runtime: Runtime[RuntimeContext]) -> dict[str, Any]:
    final_state = normalize_workflow_state(dict(state))
    assert_artifact_ref_state(final_state)
    report_paths: dict[str, str] = {}
    report_index_ref = final_state.get("final_report_ref")
    if report_index_ref:
        try:
            report_index = await _load_json_artifact(runtime.context, report_index_ref)
            reports = report_index.get("reports", {}) if isinstance(report_index, dict) else {}
            report_paths = {str(kind): str(value.get("path")) for kind, value in reports.items() if isinstance(value, dict) and value.get("path")}
        except Exception:
            report_paths = {}

    async with runtime.context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, state["run_id"])
        if run is None:
            raise ValueError(f"Run not found: {state['run_id']}")
        metadata = dict(run.metadata_json or {})
        metadata["artifact_ids"] = dict(final_state["artifact_refs"])
        metadata["workflow_state"] = final_state
        metadata["report_paths"] = report_paths
        run.metadata_json = metadata
        run.status = "succeeded"
        run.updated_at = utc_now()
        await session.commit()
    event_id = await _emit_event(runtime.context, state["run_id"], "run_succeeded", "Analysis run succeeded.", {"artifact_ids": final_state["artifact_refs"], "report_paths": report_paths})
    return {"event_refs": [event_id], "decision_log": ["analysis workflow finished"], "final_report_ref": final_state.get("final_report_ref")}


def extract_entities_from_index(repo_path: Path, file_index: dict[str, Any]) -> dict[str, Any]:
    return extract_entity_index(repo_path, file_index)


async def persist_workflow_state(context: RuntimeContext, state: WorkflowState) -> None:
    assert_artifact_ref_state(state)
    async with context["db_session_factory"]() as session:
        run = await session.get(AnalysisRun, state["run_id"])
        if run is None:
            return
        metadata = dict(run.metadata_json or {})
        metadata["workflow_state"] = dict(state)
        run.metadata_json = metadata
        run.updated_at = utc_now()
        await session.commit()


async def _persist_canonical_indexes(
    context: RuntimeContext,
    *,
    repo_id: str,
    run_id: str,
    artifact_refs: dict[str, str | None],
    canonical_indexes: dict[str, Any],
) -> None:
    entity_index = canonical_indexes.get("canonical_entity_index", {})
    relation_index = canonical_indexes.get("canonical_relation_index", {})
    quality = entity_index.get("quality", {}) if isinstance(entity_index, dict) else {}
    async with context["db_session_factory"]() as session:
        await session.merge(
            AnalysisSnapshot(
                snapshot_id=run_id,
                repo_id=repo_id,
                run_id=run_id,
                commit_hash=_snapshot_commit(canonical_indexes),
                file_index_artifact_id=artifact_refs.get("file_index"),
                entity_index_artifact_id=artifact_refs.get("entity_index"),
                canonical_entity_artifact_id=artifact_refs.get("canonical_entity_index"),
                canonical_relation_artifact_id=artifact_refs.get("canonical_relation_index"),
                graph_projection_artifact_id=artifact_refs.get("graph_projection_index"),
                operation_index_artifact_id=artifact_refs.get("operation_index"),
                operation_projection_artifact_id=artifact_refs.get("operation_projection"),
                evolution_artifact_id=artifact_refs.get("evolution_index"),
                quality_json=quality if isinstance(quality, dict) else {},
            )
        )
        for entity in entity_index.get("entities", []) if isinstance(entity_index, dict) else []:
            if not isinstance(entity, dict):
                continue
            evidence_id = entity.get("primary_evidence_id")
            await session.merge(
                CanonicalEntity(
                    entity_uid=str(entity.get("entity_uid")),
                    repo_id=repo_id,
                    run_id=run_id,
                    entity_type=str(entity.get("entity_type") or "unknown"),
                    display_name=str(entity.get("display_name") or ""),
                    primary_path=str(entity.get("primary_path") or "") or None,
                    line_start=_int_or_none(entity.get("line_start")),
                    line_end=_int_or_none(entity.get("line_end")),
                    evidence_id=evidence_id if isinstance(evidence_id, str) and evidence_id else None,
                    commit_hash=entity.get("commit_sha") if isinstance(entity.get("commit_sha"), str) else None,
                    data_json=entity,
                )
            )
            if isinstance(evidence_id, str) and evidence_id:
                await session.merge(
                    EvidenceLink(
                        link_id=uuid.uuid5(uuid.NAMESPACE_URL, f"harnessgraph:evidence-link:{repo_id}:{run_id}:entity:{entity.get('entity_uid')}:{evidence_id}").hex,
                        repo_id=repo_id,
                        run_id=run_id,
                        subject_type="canonical_entity",
                        subject_id=str(entity.get("entity_uid")),
                        evidence_id=evidence_id,
                        relation="SUPPORTED_BY",
                    )
                )
        for relation in relation_index.get("relations", []) if isinstance(relation_index, dict) else []:
            if not isinstance(relation, dict):
                continue
            evidence_ids = [str(item) for item in relation.get("evidence_ids", []) if item]
            await session.merge(
                CanonicalRelation(
                    relation_id=str(relation.get("relation_id")),
                    repo_id=repo_id,
                    run_id=run_id,
                    source_entity_uid=str(relation.get("source_entity_uid") or ""),
                    target_entity_uid=str(relation.get("target_entity_uid") or ""),
                    relation_type=str(relation.get("relation_type") or "RELATED_TO"),
                    evidence_ids_json=evidence_ids,
                    confidence=int(float(relation.get("confidence") or 0) * 100),
                    data_json=relation,
                )
            )
            for evidence_id in evidence_ids:
                await session.merge(
                    EvidenceLink(
                        link_id=uuid.uuid5(uuid.NAMESPACE_URL, f"harnessgraph:evidence-link:{repo_id}:{run_id}:relation:{relation.get('relation_id')}:{evidence_id}").hex,
                        repo_id=repo_id,
                        run_id=run_id,
                        subject_type="canonical_relation",
                        subject_id=str(relation.get("relation_id")),
                        evidence_id=evidence_id,
                        relation=str(relation.get("relation_type") or "SUPPORTED_BY"),
                    )
                )
        await session.commit()


def _snapshot_commit(canonical_indexes: dict[str, Any]) -> str | None:
    entity_index = canonical_indexes.get("canonical_entity_index", {})
    if not isinstance(entity_index, dict):
        return None
    for entity in entity_index.get("entities", []):
        if isinstance(entity, dict) and isinstance(entity.get("commit_sha"), str):
            return str(entity["commit_sha"])
    return None


async def _current_repo(context: RuntimeContext, state: WorkflowState) -> Repo:
    repo_id = state.get("current_repo_id") or (state["target_repo_ids"][0] if state["target_repo_ids"] else None)
    if not repo_id:
        raise ValueError("Workflow state does not include a current repository id.")
    async with context["db_session_factory"]() as session:
        repo = await session.get(Repo, repo_id)
        if repo is None:
            raise ValueError(f"Repository not found: {repo_id}")
        return repo


def _validate_repo_target(repo: Repo) -> Path:
    if not repo.read_only:
        raise ValueError("Repository is not marked read-only.")
    path = Path(repo.local_path).expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Repository path is not a directory: {repo.local_path}")
    return path


async def _emit_step(
    context: RuntimeContext,
    state: WorkflowState,
    event_type: str,
    message: str,
    step: str,
    payload: dict[str, Any] | None = None,
) -> str:
    event_payload = {"step": step}
    event_payload.update(payload or {})
    return await _emit_event(context, state["run_id"], event_type, message, event_payload)


async def _emit_event(context: RuntimeContext, run_id: str, event_type: str, message: str, payload: dict[str, Any] | None = None) -> str:
    from harnessgraph.analysis import emit_event

    async with context["db_session_factory"]() as session:
        event = await emit_event(session, run_id, event_type, message, payload or {})
        return event.event_id


async def _emit_entity_evidence(context: RuntimeContext, repo_id: str, entity_index: dict[str, Any], run_id: str) -> list[str]:
    evidence_ids: list[str] = []
    async with context["db_session_factory"]() as session:
        seen: set[str] = set()
        for entity in entity_index.get("entities", []):
            evidence = entity.get("evidence")
            if not isinstance(evidence, dict):
                continue
            evidence_id = str(entity.get("evidence_ref") or evidence.get("evidence_id") or uuid.uuid4().hex)
            if evidence_id in seen:
                continue
            seen.add(evidence_id)
            evidence_ids.append(evidence_id)
            await session.merge(
                Evidence(
                    evidence_id=evidence_id,
                    repo_id=repo_id,
                    source_path=str(entity.get("path", "")),
                    start_line=entity.get("line_start") or entity.get("start_line"),
                    end_line=entity.get("line_end") or entity.get("end_line"),
                    commit_hash=evidence.get("commit_sha") if isinstance(evidence.get("commit_sha"), str) else None,
                    evidence_kind=str(entity.get("entity_type", "entity")),
                    metadata_json={
                        "entity_id": entity.get("entity_id"),
                        "name": entity.get("name"),
                        "snippet_hash": evidence.get("snippet_hash"),
                    },
                )
            )
        await session.commit()
    if evidence_ids:
        await _emit_event(
            context,
            run_id,
            "evidence_linked",
            "Entity evidence linked.",
            {"repo_id": repo_id, "evidence_count": len(evidence_ids)},
        )
    return evidence_ids


async def _emit_chunk_evidence(context: RuntimeContext, repo_id: str, chunks: list[Any]) -> list[str]:
    evidence_ids: list[str] = []
    async with context["db_session_factory"]() as session:
        seen: set[str] = set()
        for chunk in chunks:
            payload = chunk.payload
            evidence_id = str(payload.get("evidence_id") or "")
            if not evidence_id or evidence_id in seen:
                continue
            seen.add(evidence_id)
            evidence_ids.append(evidence_id)
            await session.merge(
                Evidence(
                    evidence_id=evidence_id,
                    repo_id=repo_id,
                    source_path=str(payload.get("path", "")),
                    start_line=_int_or_none(payload.get("line_start")),
                    end_line=_int_or_none(payload.get("line_end")),
                    commit_hash=payload.get("commit_sha") if isinstance(payload.get("commit_sha"), str) else None,
                    evidence_kind=str(payload.get("entity_type", "chunk")),
                    metadata_json={
                        "entity_id": payload.get("entity_id"),
                        "entity_name": payload.get("entity_name"),
                        "chunk_hash": payload.get("chunk_hash"),
                        "text_hash": payload.get("text_hash"),
                        "snippet_hash": payload.get("snippet_hash"),
                        "chunk_type": payload.get("chunk_type"),
                        "heading_path": payload.get("heading_path"),
                    },
                )
            )
        await session.commit()
    if evidence_ids:
        run_id = None
        if chunks:
            run_id = chunks[0].payload.get("run_id")
        if isinstance(run_id, str) and run_id:
            await _emit_event(
                context,
                run_id,
                "evidence_linked",
                "Chunk evidence linked.",
                {"repo_id": repo_id, "evidence_count": len(evidence_ids)},
            )
    return evidence_ids


async def _emit_operation_evidence(context: RuntimeContext, repo_id: str, operation_index: dict[str, Any], run_id: str) -> list[str]:
    evidence_ids: list[str] = []
    async with context["db_session_factory"]() as session:
        seen: set[str] = set()
        subjects = [
            *[item for item in operation_index.get("nodes", []) if isinstance(item, dict)],
            *[item for item in operation_index.get("edges", []) if isinstance(item, dict)],
        ]
        for subject in subjects:
            metadata = subject.get("metadata")
            metadata_json = metadata if isinstance(metadata, dict) else {}
            evidence_id = str(subject.get("evidence_id") or "")
            path = str(subject.get("path") or "")
            if not evidence_id or evidence_id in seen or not path:
                continue
            seen.add(evidence_id)
            evidence_ids.append(evidence_id)
            await session.merge(
                Evidence(
                    evidence_id=evidence_id,
                    repo_id=repo_id,
                    source_path=path,
                    start_line=_int_or_none(subject.get("line_start")),
                    end_line=_int_or_none(subject.get("line_end")),
                    commit_hash=subject.get("commit_sha") if isinstance(subject.get("commit_sha"), str) else None,
                    evidence_kind=str(subject.get("type") or "operation"),
                    metadata_json={
                        "operation_subject_id": subject.get("id"),
                        "operation_label": subject.get("label"),
                        "detector_id": subject.get("detector_id") or metadata_json.get("detector_id"),
                    },
                )
            )
            await session.merge(
                EvidenceLink(
                    link_id=uuid.uuid5(uuid.NAMESPACE_URL, f"harnessgraph:evidence-link:{repo_id}:{run_id}:operation:{subject.get('id')}:{evidence_id}").hex,
                    repo_id=repo_id,
                    run_id=run_id,
                    subject_type="operation",
                    subject_id=str(subject.get("id") or ""),
                    evidence_id=evidence_id,
                    relation=str(subject.get("type") or "SUPPORTED_BY"),
                )
            )
        await session.commit()
    if evidence_ids:
        await _emit_event(
            context,
            run_id,
            "evidence_linked",
            "Operation evidence linked.",
            {"repo_id": repo_id, "evidence_count": len(evidence_ids)},
        )
    return evidence_ids


async def _emit_evolution_evidence(context: RuntimeContext, repo_id: str, evolution_index: dict[str, Any], run_id: str) -> list[str]:
    evidence_ids: list[str] = []
    async with context["db_session_factory"]() as session:
        seen: set[str] = set()
        for event in evolution_index.get("events", []):
            if not isinstance(event, dict):
                continue
            commit = str(event.get("commit") or "")
            if not commit:
                continue
            changes = event.get("changes", [])
            if not isinstance(changes, list):
                continue
            for index, change in enumerate(changes, start=1):
                if not isinstance(change, dict):
                    continue
                path = str(change.get("path") or "")
                if not path:
                    continue
                status = str(change.get("status") or "")
                event_type = str(change.get("event_type") or "git_change")
                evidence_id = uuid.uuid5(uuid.NAMESPACE_URL, f"harnessgraph:evolution:{repo_id}:{commit}:{path}:{status}:{index}").hex
                if evidence_id in seen:
                    continue
                seen.add(evidence_id)
                evidence_ids.append(evidence_id)
                await session.merge(
                    Evidence(
                        evidence_id=evidence_id,
                        repo_id=repo_id,
                        source_path=path,
                        start_line=None,
                        end_line=None,
                        commit_hash=commit,
                        evidence_kind=event_type,
                        metadata_json={
                            "status": status,
                            "subject": event.get("subject"),
                            "date": event.get("date"),
                            "category": change.get("category"),
                        },
                    )
                )
        await session.commit()
    if evidence_ids:
        await _emit_event(
            context,
            run_id,
            "evidence_linked",
            "Evolution evidence linked.",
            {"repo_id": repo_id, "evidence_count": len(evidence_ids)},
        )
    return evidence_ids


async def _store_json_artifact(context: RuntimeContext, kind: str, payload: Any, repo_id: str | None, run_id: str | None) -> Artifact:
    from harnessgraph.analysis import store_json_artifact

    async with context["db_session_factory"]() as session:
        artifact = await store_json_artifact(session, context["artifact_store"], kind=kind, payload=payload, repo_id=repo_id, run_id=run_id)
    if run_id:
        await _emit_event(
            context,
            run_id,
            "artifact_created",
            f"Artifact created: {kind}.",
            {"artifact_id": artifact.artifact_id, "kind": kind, "repo_id": repo_id},
        )
    return artifact


async def _store_markdown_artifact(context: RuntimeContext, kind: str, markdown: str, repo_id: str | None, run_id: str | None) -> Artifact:
    from harnessgraph.analysis import store_markdown_artifact

    async with context["db_session_factory"]() as session:
        artifact = await store_markdown_artifact(session, context["artifact_store"], kind=kind, markdown=markdown, repo_id=repo_id, run_id=run_id)
    if run_id:
        await _emit_event(
            context,
            run_id,
            "artifact_created",
            f"Artifact created: {kind}.",
            {"artifact_id": artifact.artifact_id, "kind": kind, "repo_id": repo_id},
        )
    return artifact


async def _load_json_artifact(context: RuntimeContext, artifact_id: str) -> Any:
    async with context["db_session_factory"]() as session:
        artifact = await session.get(Artifact, artifact_id)
        if artifact is None:
            raise ValueError(f"Artifact not found: {artifact_id}")
        return context["artifact_store"].read_json(artifact.relative_path)


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None
