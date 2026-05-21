# LangGraph State Flexibility

harnessGraph should pass artifact references through future LangGraph state, not large extracted payloads.

LangGraph is intentionally not a project dependency yet. This document is a future design note for the milestone that eventually introduces workflow orchestration.

## Decision

Future LangGraph state should be small, versioned, and artifact-ref based. It should identify the analysis run, repositories, artifact IDs, and workflow progress. It should not store complete file indexes, source snippets, graph neighborhoods, embeddings, rendered reports, or other large extracted data.

Artifact contents should live in durable artifacts such as JSON indexes, evidence bundles, graph exports, report drafts, or future storage backends. State should point to those artifacts by stable IDs or paths.

## Why Artifact Refs

Repository analysis produces bulky intermediate data:

- File inventories
- Extracted snippets
- Evidence bundles
- Claim sets
- Workflow maps
- Timeline events
- Comparison drafts
- Retrieval candidate lists

Putting those payloads directly into orchestration state would make checkpoints large, slow to serialize, and hard to inspect. It would also make state migrations risky because every checkpoint would embed historical data shapes.

Artifact refs keep orchestration state focused on control flow. A node can load the artifact it needs, validate provenance, write a new artifact, and return only the new reference. This keeps resume behavior predictable and lets artifacts evolve independently from workflow state.

Artifact refs also support harnessGraph's evidence rule. Evidence records can preserve file path, line range, commit hash, and extracted snippet inside the evidence artifact, while state only carries IDs such as `evidence_bundle_ref` or `claim_set_ref`.

## Stable Generic Keys

State key names should be stable and generic from day one. They should describe the role of the data, not the implementation that produced it.

Prefer:

- `repo_refs`
- `file_index_refs`
- `evidence_bundle_refs`
- `claim_set_refs`
- `report_refs`
- `warnings`

Avoid:

- `qdrant_results`
- `langgraph_step_4_output`
- `omx_skill_parser_payload`
- `neo4j_nodes`
- `claude_summary`

Generic keys make the workflow easier to migrate. For example, `evidence_bundle_refs` can point to local JSON today and a future graph-backed artifact later without changing the public state contract.

## Schema Version

State should include `schema_version` from day one, even when the first version feels obvious.

Reasons:

- Checkpoints can outlive the code that created them.
- Future milestones will add graph artifacts, retrieval artifacts, and comparison artifacts.
- Migrations need to know which shape they are reading.
- Tests can assert explicit compatibility instead of relying on implied structure.

Use a small integer and migrate through explicit functions:

```python
CURRENT_STATE_SCHEMA_VERSION = 1
```

## State Layers

Future LangGraph usage should separate externally supplied input, externally returned output, shared internal workflow state, and private retrieval scratch state.

### InputState

`InputState` should contain user-supplied or CLI-supplied inputs needed to start the run:

- `schema_version`
- `run_id`
- `repo_refs`
- `task`
- `manifest_ref`

These fields should be stable and small.

### OutputState

`OutputState` should contain only externally meaningful final outputs:

- `schema_version`
- `run_id`
- `report_refs`
- `artifact_refs`
- `warnings`

It should not expose private retrieval candidates, temporary parser outputs, or implementation-specific node state.

### InternalState

`InternalState` should be the shared state visible across workflow nodes:

- `schema_version`
- `run_id`
- `repo_refs`
- `file_index_refs`
- `evidence_bundle_refs`
- `claim_set_refs`
- `graph_artifact_refs`
- `timeline_refs`
- `report_refs`
- `warnings`
- `completed_steps`

This state can grow across the workflow, but it should grow by appending references and status markers rather than embedding payloads.

### PrivateRetrievalState

`PrivateRetrievalState` should hold short-lived retrieval scratch data that is not part of the durable workflow contract:

- `query`
- `candidate_refs`
- `ranking_trace_ref`
- `selected_evidence_refs`

This state should be scoped to retrieval subgraphs or nodes. It should not leak into final outputs unless a candidate is accepted into an evidence artifact.

## TypedDict Example

This example uses only Python typing. It is not a LangGraph dependency and should not require installing LangGraph.

```python
from __future__ import annotations

from typing import Annotated, Literal, NotRequired, TypedDict


CURRENT_STATE_SCHEMA_VERSION = 1


def append_refs(left: list[str], right: list[str]) -> list[str]:
    return left + [item for item in right if item not in left]


def append_log(left: list[str], right: list[str]) -> list[str]:
    return left + right


class RepoRef(TypedDict):
    repo_id: str
    path_ref: str
    commit_ref: NotRequired[str]


class InputState(TypedDict):
    schema_version: Literal[1]
    run_id: str
    task: Literal["file_map", "architecture_map", "timeline", "compare"]
    manifest_ref: str
    repo_refs: list[RepoRef]


class OutputState(TypedDict):
    schema_version: Literal[1]
    run_id: str
    report_refs: list[str]
    artifact_refs: list[str]
    warnings: list[str]


class InternalState(InputState):
    file_index_refs: Annotated[list[str], append_refs]
    evidence_bundle_refs: Annotated[list[str], append_refs]
    claim_set_refs: Annotated[list[str], append_refs]
    graph_artifact_refs: Annotated[list[str], append_refs]
    timeline_refs: Annotated[list[str], append_refs]
    report_refs: Annotated[list[str], append_refs]
    completed_steps: Annotated[list[str], append_refs]
    warnings: Annotated[list[str], append_log]


class PrivateRetrievalState(TypedDict):
    schema_version: Literal[1]
    run_id: str
    query: str
    candidate_refs: Annotated[list[str], append_refs]
    selected_evidence_refs: Annotated[list[str], append_refs]
    ranking_trace_ref: NotRequired[str]
```

The reducer annotations are illustrative. When LangGraph is introduced, use the actual reducer mechanism expected by that version of LangGraph.

## Reducer Fields

Reducers should be used only for fields that multiple nodes may update concurrently or incrementally.

Good reducer candidates:

- `file_index_refs`: append unique artifact refs from independent repo ingestion nodes.
- `evidence_bundle_refs`: append unique evidence bundle refs from independent extractors.
- `claim_set_refs`: append unique claim set refs from map-building nodes.
- `graph_artifact_refs`: append unique graph artifact refs from graph construction nodes.
- `timeline_refs`: append unique timeline refs from history analysis nodes.
- `report_refs`: append unique report refs from report generation nodes.
- `completed_steps`: append unique step IDs.
- `warnings`: append log-style warnings without deduplication unless a later warning model provides stable IDs.

Fields that should not use reducers:

- `schema_version`: single value.
- `run_id`: single value.
- `task`: single value.
- `manifest_ref`: single value.
- `repo_refs`: usually fixed at run start. If the run supports dynamic repo discovery later, add a specific reducer and migration.

## Runtime Context

Runtime context should hold execution configuration, capabilities, and service handles. It should not be checkpointed as durable workflow state.

Belongs in runtime context:

- Project root
- Artifact store base directory
- Current clock or run timestamp provider
- Logging configuration
- Concurrency limits
- Feature flags
- Dry-run mode
- Network allowed or disallowed
- Paths to local tools such as `git` or `rg`
- Future clients for graph stores, vector stores, or model providers

Does not belong in runtime context:

- Evidence accepted into reports
- Artifact IDs required to resume a run
- User-requested repo IDs
- Claim IDs
- Report refs

The rule is simple: if resuming or auditing the workflow requires it, put a stable reference in state or in an artifact. If it is an execution capability or environment setting, put it in runtime context.

## Safe Migration

State migration should be explicit and conservative.

Recommended approach:

1. Read the checkpoint state as an untrusted dictionary.
2. Inspect `schema_version`.
3. Reject states with missing or unknown versions unless a migration exists.
4. Apply one migration step at a time.
5. Preserve existing artifact refs.
6. Add defaults for newly introduced fields.
7. Do not rewrite artifact contents during state migration.
8. Write migrated state under the new schema version.
9. Keep migration tests with representative old-state fixtures.

Example migration policy:

```python
def migrate_state(raw_state: dict) -> dict:
    version = raw_state.get("schema_version")
    if version == 1:
        return raw_state
    raise ValueError(f"Unsupported state schema_version: {version!r}")
```

Artifact migrations should be separate from state migrations. State migration changes refs and workflow shape; artifact migration changes the files or records those refs point to.

## Anti-Patterns

Avoid these state designs:

- Storing full file contents or extracted snippets directly in state.
- Storing embedding vectors in state.
- Storing entire file indexes in state instead of `file_index_refs`.
- Naming keys after temporary tools or providers, such as `qdrant_hits` or `neo4j_payload`.
- Mixing private retrieval scratch data into final `OutputState`.
- Using one giant `state["data"]` dictionary that hides schema changes.
- Changing key meanings without bumping `schema_version`.
- Using reducers for scalar fields where concurrent writes should be impossible.
- Putting credentials, API clients, or filesystem handles in state.
- Treating semantic retrieval hits as evidence before source validation.

## Non-Goals

This document does not add LangGraph, checkpointing, graph persistence, vector storage, or LLM calls. It records the intended state contract so future orchestration can stay small, resumable, and evidence-backed.
