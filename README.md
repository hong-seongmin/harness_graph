# harnessGraph

![Status](https://img.shields.io/badge/status-demo--ready-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![Next.js](https://img.shields.io/badge/frontend-Next.js-black)

harnessGraph is an evidence-backed investigation console for AI coding-agent harness repositories.

It turns local, read-only target repos into operation flows, semantic and graph retrieval, evolution timelines, and comparison reports where every surfaced claim is tied back to source evidence.

It is not an agent framework, prompt runner, or skill generator. It is an analysis tool for humans who need to understand how an existing harness works.

## Demo

Hosted demo: <https://harnessgraph.oursophy.com/>

The public demo is read-only by default. Graphs, timelines, saved reports, and evidence views are visible without credentials. Live AI-costing actions may require a temporary demo unlock and are capped server-side.

## Screenshots

| Investigation dashboard | Operation flow |
| --- | --- |
| ![Dashboard showing repository readiness and evidence health](docs/assets/screenshots/dashboard.png) | ![Operation flow showing entry, runtime, state, and evidence inspector](docs/assets/screenshots/operation-flow.png) |

| Evidence-backed answer | Comparison report |
| --- | --- |
| ![Investigate answer with citations and sources](docs/assets/screenshots/investigate.png) | ![Comparison workspace with report preview and evidence side panel](docs/assets/screenshots/compare.png) |

Screenshot capture rules are documented in [docs/screenshots.md](docs/screenshots.md).

## What It Does

- Registers target repositories as read-only inputs.
- Extracts harness entities such as skills, commands, agent roles, hooks, workflows, plugin surfaces, state stores, and releases.
- Builds source-backed artifacts for files, entities, operations, graph relationships, search chunks, timelines, and reports.
- Imports graph relationships into Neo4j and semantic chunks into Qdrant.
- Answers questions with cited evidence and retrieval diagnostics.
- Renders operation flows that show how a command, skill, runtime, agent handoff, and state access connect.
- Generates comparison reports with claim-level evidence and unsupported-claim visibility.

## Architecture

```mermaid
flowchart LR
  User[Analyst] --> Web[Next.js UI]
  Web --> API[FastAPI API]

  API --> DB[(Postgres metadata)]
  API --> Artifacts[(Artifact store)]
  API --> Qdrant[(Qdrant semantic index)]
  API --> Neo4j[(Neo4j graph)]

  API --> Investigate[Adaptive retrieval and answer synthesis]
  Investigate --> Qdrant
  Investigate --> Neo4j
  Investigate --> Artifacts

  API --> Runs[Analysis and report runs]
  Runs --> Worker[Background worker]
  Worker --> LangGraph[LangGraph analysis workflows]
  Worker --> ReportAgent[Deep Agents or deterministic report runner]

  LangGraph --> Core[harnessgraph analyzers]
  Core --> TargetRepos[Read-only target repos]
  Core --> Artifacts
  Core --> Qdrant
  Core --> Neo4j

  ReportAgent --> Reports[Evidence-checked reports]
  Reports --> Artifacts
  Reports --> Web
```

See [docs/architecture/overview.md](docs/architecture/overview.md) for the fuller design.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Core analysis | Python package `harnessgraph` |
| API | FastAPI, Pydantic Settings, SQLAlchemy async |
| Metadata | Postgres in local stack, SQLite in tests |
| Workflows | LangGraph with artifact-ref state |
| Semantic search | Qdrant, OpenAI embeddings when configured |
| Graph | Neo4j plus frontend operation projections |
| Reports | Deep Agents path with deterministic fallback and evidence checking |
| Frontend | Next.js App Router, TypeScript, TanStack Query, React Flow |
| Tooling | uv, pnpm, ruff, mypy, Vitest, pytest, GitHub Actions |

## Quickstart

Install dependencies:

```bash
uv sync --extra dev
pnpm install
```

Check local prerequisites:

```bash
make doctor
```

Start local infrastructure:

```bash
make infra-up
```

Run API, worker, and web app in separate terminals:

```bash
make api-dev
make worker
make web-dev
```

Seed and analyze the demo repositories:

```bash
make demo-seed
make demo-analyze
make demo-status
make demo-report
```

Open the web URL printed by `make web-dev`.

Optional OpenAI-backed semantic search, Ask synthesis, and Deep Agents reports require `OPENAI_API_KEY` in your local `.env`. Secrets are backend-only and must not be committed.

## Docker

For an image-based local or server run:

```bash
docker-compose build
docker-compose rm -sf api worker web
docker-compose up -d
```

Set public host, API base URL, WebSocket base URL, and any provider keys in your local `.env` or deployment secret manager. Do not commit real secrets or demo unlock codes.
For hosted deployments, also set non-default `HARNESSGRAPH_POSTGRES_PASSWORD` and
`HARNESSGRAPH_NEO4J_PASSWORD`; the root compose file refuses to start without them and binds
browser/API ports to loopback by default for Cloudflare Tunnel fronting.

Operational deployment notes live in [docs/operations.md](docs/operations.md).

## CLI

The CLI is useful for local automation and smoke checks:

```bash
harnessgraph --help
harnessgraph ingest local oh-my-codex research/repos/oh-my-codex
harnessgraph inspect files oh-my-codex
harnessgraph index qdrant oh-my-codex
harnessgraph graph import oh-my-codex
harnessgraph search semantic oh-my-codex "planning workflow"
harnessgraph worker run-once
```

## Evidence Policy

Every architectural claim, generated answer, comparison claim, and report paragraph must resolve to evidence. Valid evidence includes:

- repo path and line range,
- evidence record id,
- artifact id and checksum,
- commit hash,
- release note,
- extracted source snippet.

Semantic search results, graph paths, and LLM outputs are treated as leads until validated against stored evidence. Unsupported claims must not remain in the main supported report body.

Target repositories under `research/repos/` and `data/repos/` are read-only inputs. harnessGraph writes only to its own metadata database, artifact store, report output, Qdrant collections, and Neo4j database.

## Development

Run the validation suite:

```bash
make lint
make typecheck
make test
make format-check
make smoke
```

Useful narrower checks:

```bash
make backend-lint
make backend-typecheck
make backend-test
make frontend-lint
make frontend-typecheck
make frontend-test
```

## Documentation

- [Demo guide](docs/demo.md)
- [Architecture overview](docs/architecture/overview.md)
- [Operations guide](docs/operations.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Screenshots guide](docs/screenshots.md)
- [API contract](docs/api.md)
- [Security notes](docs/security.md)
- [Qdrant indexing](docs/architecture/qdrant-indexing.md)
- [Neo4j schema](docs/architecture/neo4j-schema.md)
- [LangGraph state design](docs/architecture/state-flexibility.md)
- [Product web service spec](docs/product/web-service-spec.md)
- [Contributing](CONTRIBUTING.md)

Sample outputs live under [examples](examples), including a static comparison report fixture and frontend-friendly graph JSON.
