# Architecture Overview

harnessGraph is a full-stack web service for evidence-backed analysis of AI coding agent harness repositories.

## System Shape

```mermaid
flowchart TD
  Web[Next.js frontend] --> API[FastAPI backend]
  Web -. run events .-> WS[WebSocket endpoint]
  WS --> API
  API --> Postgres[(Postgres metadata)]
  API --> ArtifactStore[(Artifact store)]
  API --> Worker[Worker command]
  Worker --> LangGraph[LangGraph workflows]
  LangGraph --> Core[Deterministic analyzers]
  Core --> Repos[Read-only target repos]
  Core --> ArtifactStore
  LangGraph --> Qdrant[(Qdrant)]
  LangGraph --> Neo4j[(Neo4j)]
  LangGraph --> Reports[Deep Agents reports]
  Reports --> Evidence[Evidence checker]
  Evidence --> ArtifactStore
```

## FastAPI

The backend lives under `apps/api/harnessgraph_api`.

Responsibilities:

- expose repo, run, artifact, evidence, search, graph, ask, compare, and report APIs,
- stream run progress through `/ws/runs/{run_id}`,
- leave local write endpoints open to trusted local networks,
- keep local Next.js CORS configuration explicit,
- report dependency health for Postgres, Qdrant, Neo4j, and worker heartbeat where available.

FastAPI is the boundary between the browser and backend-only secrets. The frontend receives only public base URLs and never receives OpenAI keys, database URLs, or Neo4j credentials as bundled code.

## Next.js

The frontend lives under `apps/web`.

Responsibilities:

- render the dashboard, repo registry, repo detail, graph explorer, timeline, search, ask, compare, report, and evidence pages,
- use TanStack Query for server state,
- use React Flow for graph visualization,
- connect to WebSocket run events,
- show dependency errors as user-facing states instead of stack traces,
- provide evidence links and copy actions for report claims.

## Postgres Metadata

Postgres is the durable metadata store in local and production-like runs.

It stores:

- registered repos,
- analysis runs and events,
- artifact refs and checksums,
- evidence records,
- report metadata,
- search logs.

Large extracted data belongs in artifacts, Qdrant, or Neo4j, not in database text blobs.

## Artifact Store

The artifact store writes JSON and Markdown under `HARNESSGRAPH_ARTIFACT_ROOT`.

It stores:

- file indexes,
- entity maps,
- workflow maps,
- evolution timelines,
- Qdrant chunk manifests,
- report Markdown,
- evidence-check payloads,
- LangGraph result payloads.

Every artifact ref includes metadata and a SHA-256 checksum so workflows can keep state small and repeatable.

## Qdrant

Qdrant stores semantic vectors for source-backed chunks.

Chunk payloads include:

- `repo_id`,
- `run_id`,
- `commit_sha`,
- `path`,
- `line_start`,
- `line_end`,
- `heading_path`,
- `entity_type`,
- `entity_id`,
- `chunk_type`,
- `chunk_hash`,
- `text_hash`,
- `evidence_id`,
- `harness_signal_score`.

Qdrant is used for concept discovery and hybrid retrieval. Hybrid search combines vector similarity with deterministic lexical signals, heading/entity metadata, and harness-specific signal scoring. Runtime embeddings use OpenAI `text-embedding-3-small`; if `OPENAI_API_KEY` is missing, live semantic features are reported as unavailable rather than silently falling back to low-quality vectors.

Qdrant is not the source of truth. Search hits must point back to source evidence before they are used in answers or reports.

## Neo4j

Neo4j stores graph relationships extracted from artifacts and evidence. The web graph defaults to a canonical projection artifact rather than a raw Neo4j dump, then keeps raw Neo4j views available for debugging and Cypher-backed exploration.

Graph views include:

- repo overview,
- workflow graph,
- skill-command graph,
- evolution graph,
- comparison graph.

Graph API responses use frontend-friendly data:

```json
{
  "nodes": [{ "id": "...", "type": "Skill", "label": "...", "data": {} }],
  "edges": [{ "id": "...", "source": "...", "target": "...", "type": "SUPPORTED_BY", "data": {} }],
  "summary": {},
  "facets": {},
  "evidence_coverage": {},
  "quality_warnings": []
}
```

Every harness concept, skill, workflow, and change event should link to evidence when possible. Graph nodes carry `display_rank`, `harness_signal_score`, `degree`, and `evidence_count`. The canonical projection layer additionally groups duplicate raw observations into stable analyst entities, filters obvious command/path noise, and exposes question-oriented views such as "which capabilities are primary?" and "which workflow steps actually connect?".

## LangGraph

LangGraph orchestrates analysis, ask, and report workflows.

State is intentionally small and stable:

- `schema_version`,
- `run_id`,
- `task_type`,
- `target_repo_ids`,
- `current_repo_id`,
- `artifact_refs`,
- `retrieval_refs`,
- `evidence_refs`,
- `event_refs`,
- `decision_log`,
- `errors`,
- `final_report_ref`.

Runtime context holds service clients, artifact store, repo roots, model settings, and credentials. Extracted entity arrays, report Markdown, and retrieval payloads are stored as artifacts.

Full evidence lists are also stored as manifest artifacts. Workflow state may keep a small bounded set of refs for progress display, but source evidence arrays, chunk arrays, entity arrays, and report Markdown stay outside state.

## Deep Agents

Deep Agents are used for report generation when configured. The deterministic fallback report generator remains available and is the default local mode.

Report generation rules:

- tools return bounded, evidence-focused outputs,
- agents read artifacts and evidence through tools,
- target repos remain read-only,
- report evidence bundles are stratified by harness entity kind instead of first-created rows,
- claims without evidence are removed from supported sections or moved to `Unsupported Claims`,
- reports include a source appendix with evidence id, repo, path, line range, and commit sha when available.

## Read-Only Repo Boundary

The target repositories under `research/repos/` and `data/repos/` are inputs. harnessGraph may read files and git history, but must never write into those directories.
