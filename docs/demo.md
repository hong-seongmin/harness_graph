# Local Demo

This demo runs harnessGraph as a local full-stack web service over real local repository data:

- `research/repos/oh-my-codex`
- `research/repos/superpowers`

The target repositories are read-only inputs. The demo writes metadata, artifacts, reports, vector indexes, and graph data only to harnessGraph-owned services and directories.

## Prerequisites

- Docker or Docker Compose for Postgres, Qdrant, and Neo4j.
- `uv` for Python commands.
- `pnpm` for the Next.js frontend.
- Both target repositories present under `research/repos/`.

Write actions are available directly in the local web UI. Run the demo only on a network you trust.

Check local dependencies before starting:

```bash
make doctor
```

Expected output includes tool checks for `uv`, `pnpm`, Docker Compose, target repo folders, Python imports, frontend packages, and local service reachability. Service warnings are expected before `make infra-up`, `make api-dev`, and `make web-dev` are running.

## 1. Start Infra

For a hosted Docker demo, use the root compose file from the repository root:

```bash
docker-compose build
docker-compose rm -sf api worker web
docker-compose up -d
```

The root compose file starts the full stack from built images and serves the web app with a
production `next start` build. It uses `restart: unless-stopped` so containers restart after
reboot when Docker is enabled. Set `HARNESSGRAPH_PUBLIC_HOST`, `NEXT_PUBLIC_API_BASE_URL`, and
`NEXT_PUBLIC_WS_BASE_URL` in `.env` before `docker-compose build` so the browser bundle uses the
public API and WebSocket URLs.

For local host-process development, start only the backing services:

```bash
make infra-up
```

Expected output includes selected non-conflicting host ports and the three local services:

```text
postgres: 55432
qdrant http: 6333
neo4j http: 7474
postgres ... up-to-date
qdrant ... up-to-date
neo4j ... up-to-date
```

If one of those defaults is already busy, `make infra-up` chooses the next free port and writes the value to `.harnessgraph-dev.env`.

## 2. Start API

In a second terminal:

```bash
make api-dev
```

Expected output:

```text
initialized database: postgresql+asyncpg://...
API binding on http://127.0.0.1:8010
API browser URL: http://...
Uvicorn running on http://127.0.0.1:8010
Application startup complete.
```

Check health:

```bash
make doctor
```

Expected dependency status:

```json
{
  "status": "ok",
  "dependencies": {
    "postgres": { "status": "ok" },
    "qdrant": { "status": "ok" },
    "neo4j": { "status": "ok" }
  }
}
```

If Qdrant or Neo4j is down, demo commands print a dependency error and point back to `make infra-up`.

## Optional OpenAI Model-Backed Demo

Without an OpenAI key, the app stays usable in read-only mode with restored artifacts, graphs, timelines, and reports. Live Qdrant indexing, live semantic search, Ask classifier calls, and live report regeneration require `OPENAI_API_KEY`. To run the analyst-grade path with OpenAI-backed retrieval and reports, put `OPENAI_API_KEY` in `.env`, then run:

```bash
make openai-demo-env
```

Expected output:

```text
OpenAI demo model settings written to .harnessgraph-dev.env
embedding: openai:text-embedding-3-small dimension=1536
ask classifier: openai:gpt-5-nano enabled=1 timeout_ms=30000 polish=0
report agent: deepagents:gpt-5-nano routes=surface:gpt-5-nano,behavior:gpt-5-mini,implication:gpt-5-mini,writer:gpt-5-mini,checker:gpt-5-nano critic=gpt-5-mini
```

Restart `make api-dev` and `make worker` after this step. The generated `.harnessgraph-dev.env` stores only provider and model names, never `OPENAI_API_KEY`.

## 3. Start Worker

In a third terminal:

```bash
make worker
```

Expected output:

```text
initialized database: postgresql+asyncpg://...
```

The worker polls queued runs. Runtime embeddings use OpenAI `text-embedding-3-small`; without `OPENAI_API_KEY`, live Qdrant indexing and live semantic queries are unavailable, but restored seed bundles can still show precomputed graph, timeline, report, and curated retrieval examples while keeping target repositories read-only.

## 4. Start Web

In a fourth terminal:

```bash
make web-dev
```

Expected output:

```text
Next.js ... Ready
Web binding on http://127.0.0.1:3001
Web browser URL: http://...
```

Open:

```text
the Web browser URL printed by make web-dev
```

Set `HARNESSGRAPH_PUBLIC_HOST=<your-lan-ip-or-hostname>` before `make api-dev` and `make web-dev` when you want another device on the network to use a specific host.

## 5. Register Demo Repos

```bash
make demo-seed
```

Expected output:

```text
registered oh-my-codex
registered superpowers
```

If you have already seeded the demo database, the command prints:

```text
already registered oh-my-codex
already registered superpowers
```

## 6. Run Analysis

```bash
make demo-analyze
```

Expected output:

```text
queued analysis for oh-my-codex
{"run_id":"...","repo_id":"oh-my-codex","kind":"analysis","status":"queued",...}
queued analysis for superpowers
{"run_id":"...","repo_id":"superpowers","kind":"analysis","status":"queued",...}
```

The worker should process each run through validation, file scanning, entity extraction, git evolution mining, Qdrant indexing, Neo4j import, deterministic reports, evidence verification, and finish.

## 7. Check Demo Status

```bash
make demo-status
```

Expected output shape:

```text
harnessGraph demo status
api: ok (http://...)
dependencies:
  postgres: ok
  qdrant: ok
  neo4j: ok
registered repos:
  - oh-my-codex
      path: .../research/repos/oh-my-codex
      read_only: True
      latest run: succeeded (...)
      artifacts: ...
  - superpowers
      path: .../research/repos/superpowers
      read_only: True
      latest run: succeeded (...)
      artifacts: ...
totals:
  artifacts: ...
  reports: ...
```

Run this command until both latest runs show `succeeded`.

## 8. Generate Reports

```bash
make demo-report
```

This generates or verifies the three demo report flows:

- repo teardown report for `oh-my-codex`
- repo teardown report for `superpowers`
- comparison report for `oh-my-codex` vs `superpowers`

Expected output:

```text
repo teardown oh-my-codex: ready report=... artifact=... evidence_check=...
repo teardown superpowers: ready report=... artifact=... evidence_check=...
comparison oh-my-codex vs superpowers: ready report=... artifact=... evidence_check=...
```

## 9. Use The Web UI

Open these pages using the Web browser URL printed by `make web-dev`:

```text
/dashboard
/repos/oh-my-codex
/repos/superpowers
/repos/oh-my-codex/graph
/repos/oh-my-codex/timeline
/search
/compare
```

The repo detail page shows file/entity artifact summaries and run events. The graph page reads Neo4j-backed graph data. The timeline page shows mined change events. Search queries Qdrant semantic and hybrid indexes.

The graph page supports these Neo4j-backed views:

```text
overview
workflow
skill_command
evolution
```

The default `Analyst Graph` tab shows canonical projections built for human review, so the first view is grouped by harness concepts instead of raw database nodes. Use the view selector for `overview`, `workflow`, `skill_command`, and `evolution`. The `Raw Graph` tab remains available for Neo4j debugging with node and edge filters. Selecting an item opens its source path, line range, metadata, and evidence link when a stored evidence record is available. Sample read-only Cypher queries are in `examples/graphs/neo4j-demo-queries.cypher`.

## Semantic Search Examples

After both demo repos have succeeded analysis runs and Qdrant indexing has completed, open:

```text
/search
```

Use `Semantic hybrid` mode for concept discovery. These demo queries are curated to check whether semantic search finds harness concepts even when the exact filename or command name is unknown:

```text
review gate
durable state
planning workflow
subagent delegation
TDD
```

Expected result rows show the repo id, file path, line range, snippet, related entity or chunk type when available, and an evidence link. If Qdrant is not running or the repo has not been indexed, the page shows the backend dependency error instead of a stack trace.

You can compare exact and semantic retrieval from the CLI:

```bash
HARNESSGRAPH_DATABASE_URL=postgresql+asyncpg://harnessgraph:harnessgraph@localhost:55432/harnessgraph \
  harnessgraph eval retrieval --embedding-provider openai
```

Expected output is a Markdown table with exact hit counts, semantic hit counts, top source locations, and dependency warnings if Qdrant is unavailable.

## OpenAI E2E Verification

After API and worker have been restarted with `make openai-demo-env`, run:

```bash
make e2e-openai-demo
```

Expected checks:

- OpenAI model access includes `text-embedding-3-small`, `gpt-5-nano`, and `gpt-5-mini`.
- `/api/health/dependencies` reports `openai:text-embedding-3-small`, `openai:gpt-5-nano`, and routed DeepAgents report models.
- both demo repos are reindexed into Qdrant with 1536-dimensional vectors.
- semantic search returns evidence-backed hits for `review gate`, `durable state`, `planning workflow`, `subagent delegation`, and `TDD`.
- Ask returns evidence-backed answers for an operation question and an ambiguous low-confidence question.
- repo teardown reports for both repos and the comparison report are generated without deterministic fallback.

## Demo Seed Bundle

For portfolio hosting or self-hosted review, build a release artifact after the demo repos have been analyzed, indexed, and reported:

```bash
make demo-bundle-build
```

This writes `dist/demo-bundle.tar.gz` with harnessGraph-owned Docker volumes and derived local data: Postgres metadata, Qdrant vectors, Neo4j graph data, artifacts, reports, and managed repo cache. To restore it into a local Docker stack:

```bash
make infra-up
make demo-bundle-restore BUNDLE=dist/demo-bundle.tar.gz
```

Restoring replaces harnessGraph-owned demo volumes and derived data. Target repositories remain read-only inputs; live semantic queries and live Qdrant indexing still require `OPENAI_API_KEY` unless the restored bundle already contains the precomputed vector collections.

## Useful Commands

```bash
make demo-status
make smoke
make lint
make typecheck
make test
make format-check
make infra-down
```
