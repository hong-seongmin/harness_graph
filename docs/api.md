# harnessGraph API Contract

harnessGraph exposes a FastAPI backend for repository registration, read-only analysis runs, artifact retrieval, search, graph retrieval, and report generation. The canonical machine-readable contract is the FastAPI OpenAPI schema.

Export the current OpenAPI schema:

```bash
harnessgraph api export-openapi --output docs/openapi.json
```

For CI and review workflows, prefer exporting to a temporary path and diffing it intentionally. Do not hand-edit generated OpenAPI JSON.

## Authentication

The local API does not require a built-in harnessGraph auth token. Read and write endpoints are available to the local network where the server is bound. Search endpoints use `POST` because they accept structured request bodies.

The frontend must not embed secrets. Browser code can use only `NEXT_PUBLIC_API_BASE_URL` and `NEXT_PUBLIC_WS_BASE_URL`. For shared or public deployments, put the API behind normal network or application-layer authentication.

For the portfolio demo, `HARNESSGRAPH_DEMO_MODE=public` enables a read-only policy. `GET` endpoints and read-only searches remain available, while write and live AI-cost endpoints require `X-HarnessGraph-Demo-Code` with a code whose SHA-256 hash matches `HARNESSGRAPH_DEMO_UNLOCK_CODE_HASH`. The browser keeps that code only in memory. The API also enforces daily capability limits and `HARNESSGRAPH_DAILY_OPENAI_USD_CAP`; when the cap is exhausted, read-only graph, timeline, report, and evidence views continue to work.

## Health And Version

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Process health. Returns `status: ok` when the API is up. |
| `GET` | `/api/health/dependencies` | Dependency health for database, Qdrant, Neo4j, embedding provider, report agent mode, and worker heartbeat when run events exist. |
| `GET` | `/api/version` | Package name and version. |

## Demo Access

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/demo/status` | Return demo mode, read-only status, visible capability status, and current daily AI budget usage. |
| `POST` | `/api/demo/unlock` | Validate a temporary demo unlock code. The response never returns backend secrets or the configured hash. |

## Repositories

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/repos` | List registered repositories. |
| `POST` | `/api/repos` | Register a GitHub repository URL as a read-only analysis target. If `repo_id`, `display_name`, or `local_path` are omitted, the backend derives them and creates a managed clone under `HARNESSGRAPH_REPO_CACHE_ROOT`. |
| `GET` | `/api/repos/{repo_id}` | Fetch one repository metadata record. |
| `POST` | `/api/repos/{repo_id}/analyze` | Queue an analysis run. |
| `POST` | `/api/repos/{repo_id}/index/qdrant` | Index analyzed chunks into Qdrant. |
| `POST` | `/api/repos/{repo_id}/index/neo4j` | Import repository graph data into Neo4j. |
| `GET` | `/api/repos/{repo_id}/graph?view=overview` | Return frontend-friendly Neo4j graph data. `view` may be `overview`, `workflow`, `skill_command`, or `evolution`. |
| `GET` | `/api/repos/{repo_id}/semantic-map` | Return a Qdrant payload atlas: chunk count, entity/chunk facets, high-signal paths, and representative semantic samples. |
| `GET` | `/api/repos/{repo_id}/graph/rag-paths` | Expand evidence or entity seeds into bounded Neo4j GraphRAG context paths. |
| `GET` | `/api/repos/{repo_id}/graph/projection?view=workflow` | Return the default analyst graph projection built from canonical entities, relations, and evidence refs. |
| `GET` | `/api/repos/{repo_id}/timeline` | Return timeline graph data. |

Repository records store metadata and local paths. Extracted file maps, entity maps, graph payloads, search chunks, reports, and large JSON objects must be stored as artifacts, not as large database text blobs.

## Runs And Events

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/runs` | List analysis and report runs. |
| `GET` | `/api/runs/{run_id}` | Fetch one run. |
| `GET` | `/api/runs/{run_id}/events` | Fetch persisted run events. |
| `POST` | `/api/runs/{run_id}/resume` | Resume a LangGraph-backed run. |
| `GET` | `/api/runs/{run_id}/state` | Fetch small artifact-ref workflow state. |
| `WS` | `/ws/runs/{run_id}` | Stream run events in near real time. |

Run statuses are `queued`, `running`, `succeeded`, `failed`, and `canceled`.

## Artifacts

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/artifacts/{artifact_id}` | Fetch artifact metadata and JSON or Markdown content. |
| `GET` | `/api/evidence/{evidence_id}` | Fetch one evidence record with a bounded read-only source snippet. |

Artifact refs are stable IDs pointing to files under `HARNESSGRAPH_ARTIFACT_ROOT`. They include content hashes and are the handoff mechanism between deterministic analysis, LangGraph state, Deep Agents tools, API responses, and report rendering.

## Search, Ask, Reports, Compare, Graph

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/search/exact` | Query registered repo files with deterministic exact text search. |
| `POST` | `/api/search/semantic` | Query Qdrant-backed dense or hybrid search. |
| `POST` | `/api/search/graph` | Query imported Neo4j graph nodes with deterministic label/data matching. |
| `POST` | `/api/search/hybrid` | Combine exact, semantic, and graph search; dependency failures are returned as bounded errors. |
| `POST` | `/api/rag/retrieve` | Run vector-first GraphRAG retrieval: Qdrant semantic hits become seeds for Neo4j path expansion, returning evidence ids and bounded graph paths. |
| `GET` | `/api/search` | Search route group status. |
| `GET` | `/api/ask` | Ask route group status. |
| `POST` | `/api/ask` | Evidence-backed Q&A over question-type-specific exact, semantic, operation-projection, and graph retrieval. |
| `GET` | `/api/reports` | List generated reports with optional `repo_id`, `kind`, `status`, `run_id`, and `limit` filters. |
| `POST` | `/api/reports/generate` | Queue an evidence-checked report workflow and return a run id immediately. |
| `GET` | `/api/reports/{report_id}` | Fetch a generated report. |
| `POST` | `/api/compare` | Queue a comparison report workflow for two or more repos and return a run id immediately. |
| `GET` | `/api/graph` | Graph route group status. |
| `POST` | `/api/graph/query` | Run a named graph query. |

Search responses must be evidence-oriented. Exact hits include source path, line range, preview text, score, and an evidence id when a stored evidence record covers the hit. Semantic search accepts `repo_id`, `query`, `mode`, `top_k`/`limit`, `entity_type`, and `chunk_type` filters. Semantic responses include chunk metadata: `repo_id`, `run_id`, `commit_sha`, `path`, `line_start`, `line_end`, `heading_path`, `entity_type`, `entity_id`, `entity_name`, `chunk_type`, `chunk_hash`, `text_hash`, `harness_signal_score`, and `evidence_id` when available. GraphRAG retrieval keeps those semantic hits and adds graph paths with node/edge labels, relation types, confidence/evidence metadata, and a short path explanation. Graph responses include `nodes`, `edges`, `summary`, `facets`, `evidence_coverage`, and `quality_warnings`; each node carries bounded data such as source path, line range, display rank, degree, harness signal score, and evidence id when available. Graph search hits include node id, node type, label, score, path/line metadata when present, and bounded node data.

The `/api/ask` endpoint does not synthesize unsupported architecture claims. It returns `question_type`, `retrieval_plan`, deterministic `answer_blocks`, claim-level evidence checks, `key_findings`, graph paths, confidence, gaps, evidence items, retrieval warnings for unavailable Qdrant/Neo4j services, and an `unsupported_claims` list. Optional LLM use is limited to routing, rewriting, and polish; it cannot create evidence ids or unsupported source claims.

Report generation endpoints are asynchronous. Clients should follow the returned `run_id` through `GET /api/runs/{run_id}`, `GET /api/runs/{run_id}/events`, or `/ws/runs/{run_id}`. When the run succeeds, the run metadata and `/api/reports?run_id={run_id}` identify the ready report.
`GET /api/reports` uses linked run metadata and artifact kind to project `report_type`; legacy rows whose type cannot be proven return `report_type: null` and are excluded from typed `kind` filters.

## Error Shape

FastAPI validation errors use the standard `detail` response body. Service failures should return clear `detail` strings and avoid leaking secrets, raw credentials, environment dumps, or unbounded source contents.
