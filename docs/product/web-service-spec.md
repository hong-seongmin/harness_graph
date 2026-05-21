# harnessGraph Web Service Spec

## Product Vision

harnessGraph is a complete web application for analyzing AI coding agent harness repositories. It helps engineers, researchers, and maintainers understand how harnesses are structured, how their workflows operate, how skills and commands are wired, and how those designs evolve over time.

The product must stay evidence-backed. Every generated map, answer, comparison, and report should trace claims back to source evidence: repository path, line range, commit hash, release note, extracted snippet, or stored evidence record.

The CLI remains useful for automation, but the primary product direction is a FastAPI backend, Next.js frontend, WebSocket run updates, Qdrant semantic/hybrid indexing, Neo4j graph exploration, LangGraph workflow orchestration with artifact-ref state, and Deep Agents report generation with evidence checking.

## Target Users

- Harness maintainers who need to document their own agent systems.
- Engineers comparing AI coding agent harnesses before adopting or extending one.
- Researchers studying agent harness architecture, workflows, safety, and evolution.
- Tool builders who need source-backed maps of skills, commands, hooks, plugins, and runtime behavior.
- Reviewers who need inspectable reports rather than plausible summaries.

## Main Workflows

### Repo Registration

Users register a local or cloned repository with:

- Stable repo ID
- Display name
- Local path or managed clone location
- Optional upstream URL
- Target branch or commit
- Read-only policy

The system validates that the repo is readable and records metadata without modifying the repository.

### Read-Only Ingestion

Users start an ingestion run. The backend walks the repository read-only and writes artifacts for:

- File index
- File categories
- Basic repository metadata
- Git commit metadata
- Extraction readiness checks

Ingestion never writes into `research/repos/` or `data/repos/`.

### File Map And Harness Entity Extraction

After ingestion, users can extract harness entities:

- README and docs sections
- `AGENTS.md` scopes
- `SKILL.md` skills
- Commands and prompts
- Hooks
- Plugin metadata
- Configuration files
- Source handlers and classes in later slices

Extraction should emit evidence records with source locations before any narrative report uses those facts.

### Git Evolution Mining

Users can mine repository history to understand how a harness changed:

- Skill additions/removals
- Command additions/removals
- Hook and plugin metadata changes
- Documentation and policy changes
- Release-note correlations
- Important commits touching harness architecture

Timeline entries must cite commits and changed files.

### Semantic And Hybrid Indexing

Users can build semantic/hybrid indexes after chunk extraction exists. Qdrant stores vectors and payload metadata for source-backed chunks. Exact search and graph search remain first-class retrieval paths.

### Graph Import And Exploration

Users can import extracted nodes and edges into Neo4j:

- Repos
- Commits
- Files
- Chunks
- Skills
- Commands
- Hooks
- Plugins
- Evidence records
- Claims
- Reports

The graph explorer lets users traverse relationships and inspect supporting evidence.

### Analysis Runs

Users launch LangGraph-backed analysis workflows:

- Architecture map
- Workflow map
- Skill/command map
- Evolution timeline
- Search/ask retrieval
- Repo comparison
- Evidence-checked report

Run state uses artifact refs, not large payloads. WebSocket updates show progress, warnings, and artifact creation.

### Report Generation

Users generate human-readable reports using Deep Agents report workflows. Reports must include citations and pass an evidence-checking stage before being marked ready.

## Page Map

- `/`: dashboard with registered repos, recent runs, system health, and pending actions.
- `/repos`: repo registry and add-repo flow.
- `/repos/[repoId]`: repo detail with ingest status, file category summary, extraction status, git summary, and recent artifacts.
- `/repos/[repoId]/files`: file map browser with filters by category, extension, markdown/source/config, and size.
- `/repos/[repoId]/entities`: extracted skills, commands, hooks, plugins, docs sections, and AGENTS scopes.
- `/repos/[repoId]/graph`: graph explorer backed by Neo4j paths and evidence details.
- `/repos/[repoId]/timeline`: git evolution timeline with commit and evidence links.
- `/search`: exact, graph, semantic, and hybrid search across indexed repos.
- `/ask`: evidence-backed question answering over selected repos.
- `/compare`: side-by-side comparison setup and results.
- `/reports`: report library with status, repo, workflow, and date filters.
- `/reports/[reportId]`: report viewer with citations, evidence drawer, export actions, and evidence-check status.
- `/runs/[runId]`: real-time run view with WebSocket events, logs, artifacts, warnings, and retry actions.
- `/settings`: local services, environment status, model/provider configuration, indexing settings, and safety policy.

## API Surface

The API should be versioned under `/api/v1`.

### Repos

- `GET /api/v1/repos`: list registered repositories.
- `POST /api/v1/repos`: register a repository.
- `GET /api/v1/repos/{repo_id}`: get repo metadata and latest status.
- `PATCH /api/v1/repos/{repo_id}`: update display metadata or indexing settings.
- `DELETE /api/v1/repos/{repo_id}`: unregister a repo without deleting source data by default.

### Ingestion And Extraction

- `POST /api/v1/repos/{repo_id}/ingest`: start read-only file ingestion.
- `GET /api/v1/repos/{repo_id}/file-index`: read file index summary or paginated files.
- `POST /api/v1/repos/{repo_id}/extract`: start harness entity extraction.
- `GET /api/v1/repos/{repo_id}/entities`: list extracted entities.
- `GET /api/v1/repos/{repo_id}/evidence`: list evidence records.

### Git Evolution

- `POST /api/v1/repos/{repo_id}/mine-git`: start git evolution mining.
- `GET /api/v1/repos/{repo_id}/timeline`: return timeline events.
- `GET /api/v1/repos/{repo_id}/commits/{commit}`: return commit summary and touched evidence.

### Indexing And Search

- `POST /api/v1/repos/{repo_id}/index/qdrant`: build or refresh Qdrant chunks.
- `POST /api/v1/search/exact`: exact search using `rg` or SQLite FTS.
- `POST /api/v1/search/graph`: graph traversal query.
- `POST /api/v1/search/semantic`: Qdrant semantic search.
- `POST /api/v1/search/hybrid`: combined exact, graph, and semantic retrieval.

### Graph

- `POST /api/v1/repos/{repo_id}/graph/import`: import extracted artifacts into Neo4j.
- `GET /api/v1/graph/nodes/{node_id}`: fetch graph node details.
- `GET /api/v1/graph/neighbors/{node_id}`: fetch neighboring nodes and edges.
- `POST /api/v1/graph/query`: run a constrained graph query.

### Runs

- `GET /api/v1/runs`: list analysis and indexing runs.
- `POST /api/v1/runs`: start a workflow run.
- `GET /api/v1/runs/{run_id}`: get run status and artifacts.
- `POST /api/v1/runs/{run_id}/cancel`: request cancellation.
- `POST /api/v1/runs/{run_id}/retry`: retry a failed run.
- `GET /api/v1/runs/{run_id}/events`: fetch persisted run events.
- `WS /api/v1/runs/{run_id}/ws`: live run updates.

### Reports And Ask

- `POST /api/v1/reports`: start a report generation workflow.
- `GET /api/v1/reports`: list reports.
- `GET /api/v1/reports/{report_id}`: get report content and evidence-check status.
- `POST /api/v1/reports/{report_id}/check`: rerun evidence checking.
- `POST /api/v1/ask`: ask an evidence-backed question over selected repos.
- `POST /api/v1/compare`: generate a comparison run over two or more repos.

### System

- `GET /api/v1/health`: backend health.
- `GET /api/v1/system/services`: status for database, Qdrant, Neo4j, and configured model providers.
- `GET /api/v1/system/config`: public runtime capabilities and feature flags only.

## Database Responsibilities

The relational database is the system of record for web application metadata and run coordination.

Responsibilities:

- Registered repos and path metadata.
- Read-only policy and repo settings.
- Run records, statuses, timestamps, and error summaries.
- Artifact registry with artifact refs, types, schema versions, paths, and checksums.
- File index summaries and pagination metadata.
- Entity records with source evidence refs.
- Evidence records and claim-to-evidence links.
- Report metadata and evidence-check status.
- WebSocket event persistence for replay.
- User-visible settings and non-secret provider configuration.

The database should not store large extracted payloads when artifacts are more appropriate. It should store refs, summaries, indexes, and metadata needed for navigation and resuming workflows.

## Qdrant Responsibilities

Qdrant is responsible for semantic and hybrid retrieval over source-backed chunks.

Responsibilities:

- Store embeddings for README sections, `SKILL.md` sections, `AGENTS.md` sections, hook scripts, plugin metadata objects, docs sections, and later source functions/classes.
- Store payload metadata needed to reconnect each hit to source evidence.
- Support filters by `repo_id`, `commit`, `category`, `chunk_type`, path prefix, tags, and artifact refs.
- Support semantic recall for conceptual queries where exact search misses vocabulary variants.
- Participate in hybrid search after exact and graph retrieval have produced deterministic candidates.

Qdrant is not the source of truth. Its hits must be validated against artifacts and evidence records before becoming claims.

## Neo4j Responsibilities

Neo4j is responsible for interactive graph exploration and relationship queries once JSON graph artifacts are proven.

Responsibilities:

- Import source-backed graph artifacts.
- Represent repos, commits, files, chunks, entities, evidence records, claims, reports, and run artifacts.
- Support graph explorer traversal.
- Support comparison queries across harnesses.
- Support evidence impact queries such as "which claims depend on this file?"
- Preserve refs back to database records and artifact files.

Neo4j should not replace artifact storage or evidence validation. It organizes relationships over evidence-backed facts.

## LangGraph Workflow Design

LangGraph orchestrates multi-step analysis workflows after the core artifacts exist.

Required design constraints:

- State must be artifact-ref based.
- State includes `schema_version` from day one.
- State keys should be stable and generic.
- Large payloads stay in artifact storage, database records, Qdrant, or Neo4j.
- Runtime context holds service clients, project root, config, feature flags, and credentials.
- Nodes emit run events for WebSocket streaming.

Core workflow nodes:

- Validate repo registration.
- Ingest file index.
- Extract harness entities.
- Mine git history.
- Build chunks.
- Build Qdrant index.
- Build JSON graph.
- Import Neo4j graph.
- Retrieve evidence.
- Generate claims.
- Generate report.
- Check evidence.
- Publish artifacts.

Typical artifact refs:

- `file_index_ref`
- `entity_index_ref`
- `git_timeline_ref`
- `chunk_index_ref`
- `qdrant_collection_ref`
- `json_graph_ref`
- `neo4j_import_ref`
- `evidence_bundle_ref`
- `claim_set_ref`
- `report_ref`
- `evidence_check_ref`

## Deep Agents Report Design

Deep Agents are used for long-form report generation and multi-step report refinement, not for ungrounded source claims.

Report workflow:

1. Build a report brief from selected repos, task, audience, and allowed sections.
2. Retrieve candidate evidence using exact, graph, and semantic retrieval.
3. Convert accepted evidence into an evidence bundle.
4. Generate a claim set where each claim has evidence refs.
5. Draft report sections from the claim set.
6. Run evidence checking against every paragraph and claim.
7. Mark unsupported claims as blocked, uncertain, or requiring more retrieval.
8. Publish only reports that expose citations and evidence-check status.

Deep Agents calls must be backend-only, configurable, and mockable in tests. They must not run in unit tests unless explicitly configured with a fake provider.

## Evidence Policy

Every report, map, comparison, and answer must follow the evidence policy.

Rules:

- Claims require evidence refs.
- Evidence refs must resolve to source path, line range where available, commit hash where available, and snippet or structured source record.
- Semantic hits are not evidence until source-validated.
- Graph paths are not evidence unless their nodes and edges cite source-backed artifacts.
- LLM-generated text must be checked against evidence before publication.
- Unsupported claims must be removed, marked as unknown, or sent back for more retrieval.
- Reports should distinguish observation, interpretation, and uncertainty.
- Evidence records must be immutable or versioned once used by a published report.

## Local Development Commands

Backend and core Python dependencies:

```bash
uv sync --extra dev
uv run --extra test pytest
```

Backend:

```bash
make api-dev
```

Frontend:

```bash
pnpm install
make web-dev
```

Full local stack:

```bash
make infra-up
make api-dev
make worker
make web-dev
```

Quality gates:

```bash
make smoke
make lint
make typecheck
make test
make format-check
```

These commands are the release validation path for the demo-ready web service.

## Definition Of Done For Complete Web Service

The complete web service is done when:

- Users can register local repos and managed clones.
- Target repos under `research/repos/` and `data/repos/` remain read-only.
- Users can run read-only ingestion from the UI and CLI.
- File maps are visible in the UI and available as artifacts.
- Harness entities are extracted with source evidence.
- Git evolution timelines are mined and displayed.
- Qdrant semantic/hybrid indexes can be built and queried.
- Neo4j graph import works and powers the graph explorer.
- LangGraph workflows use artifact-ref state and emit run events.
- WebSocket run updates work and can be replayed from persisted events.
- Deep Agents reports are generated through backend workflows.
- Every report has an evidence-check status and visible citations.
- Dashboard, repo detail, graph explorer, timeline, search, ask, compare, and report viewer pages are implemented.
- FastAPI OpenAPI docs reflect the implemented API.
- Next.js frontend has no secrets in browser-visible code.
- Docker Compose starts the backend, frontend, database, Qdrant, Neo4j, and required workers.
- Tests cover backend services, API routes, workflow nodes, evidence checking, and key frontend pages.
- Lint and typecheck commands pass for backend and frontend.
- CI can run tests and quality gates without external secrets.
- Documentation explains setup, architecture, evidence policy, and operational troubleshooting.
