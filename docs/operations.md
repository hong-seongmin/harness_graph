# Operations Guide

This guide covers local operation of the harnessGraph web service.

## Local Commands

```bash
make doctor
make infra-up
make api-dev
make worker
make web-dev
make demo-seed
make demo-analyze
make demo-status
make demo-report
make infra-down
```

Run `make doctor` first when setting up a new workstation. It checks local tools, project manifests, target repo folders, package imports, and local service reachability.

## Ports

| Service | Default |
| --- | --- |
| API bind | `127.0.0.1:8010`, or the next free port |
| Web bind | `127.0.0.1:3001`, or the next free port |
| Postgres | `127.0.0.1:55432`, or the next free port |
| Qdrant | `127.0.0.1:6333`, or the next free port |
| Neo4j Bolt | `127.0.0.1:7687`, or the next free port |
| Neo4j browser | `127.0.0.1:7474`, or the next free port |

Selected local ports are written to `.harnessgraph-dev.env`. Demo scripts, `make worker`, and `make doctor` read that file so they follow the actual selected ports.

## Environment Variables

| Variable | Default | Used by |
| --- | --- | --- |
| `HARNESSGRAPH_PUBLIC_HOST` | auto-detected primary host | API and web printed URLs |
| `HARNESSGRAPH_DATABASE_URL` | based on selected `HARNESSGRAPH_POSTGRES_PORT` in dev scripts | API, worker |
| `DATABASE_URL` | mirrors `HARNESSGRAPH_DATABASE_URL` in dev scripts | API, worker |
| `HARNESSGRAPH_ARTIFACT_ROOT` | `data/artifacts` | API, worker |
| `HARNESSGRAPH_REPORTS_ROOT` | `reports` | worker |
| `HARNESSGRAPH_REPO_CACHE_ROOT` | `data/repos` | API |
| `HARNESSGRAPH_QDRANT_URL` | based on selected `HARNESSGRAPH_QDRANT_HTTP_PORT` | API, worker |
| `HARNESSGRAPH_QDRANT_COLLECTION_PREFIX` | `harnessgraph` | API, worker |
| `HARNESSGRAPH_NEO4J_URI` | based on selected `HARNESSGRAPH_NEO4J_BOLT_PORT` | API, worker |
| `HARNESSGRAPH_NEO4J_USER` | `neo4j` | API, worker |
| `HARNESSGRAPH_NEO4J_PASSWORD` | `harnessgraph` in dev scripts | API, worker |
| `HARNESSGRAPH_EMBEDDING_PROVIDER` | `openai` | Qdrant indexing |
| `HARNESSGRAPH_OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI Qdrant indexing |
| `HARNESSGRAPH_OPENAI_EMBEDDING_DIM` | `1536` | Qdrant collection validation |
| `OPENAI_API_KEY` | unset | OpenAI embeddings or Deep Agents mode; loaded from `.env` by dev scripts |
| `HARNESSGRAPH_REPORT_AGENT_MODE` | `deepagents` with `OPENAI_API_KEY`, otherwise `deterministic` | report generation |
| `HARNESSGRAPH_REPORT_MODEL` | `gpt-5-nano` with `OPENAI_API_KEY`, otherwise unset | Deep Agents mode |
| `HARNESSGRAPH_SURFACE_MODEL` | `gpt-5-nano` | comparison surface-diff subagent |
| `HARNESSGRAPH_BEHAVIOR_MODEL` | `gpt-5-mini` | comparison behavioral implication subagent |
| `HARNESSGRAPH_IMPLICATION_MODEL` | `gpt-5-mini` | comparison design/audience/trade-off implication subagent |
| `HARNESSGRAPH_WRITER_MODEL` | `gpt-5-mini` | comparison report writer subagent |
| `HARNESSGRAPH_CHECKER_MODEL` | `gpt-5-nano` | comparison evidence checker subagent |
| `HARNESSGRAPH_REPORT_CRITIC_MODEL` | `gpt-5-mini` | optional comparison report critique/refinement |
| `HARNESSGRAPH_REPORT_SECONDARY_MODEL` | `gpt-4.1-nano` | fallback nano model for report quality helpers |
| `HARNESSGRAPH_REPORT_MAX_REFINEMENT_ROUNDS` | `2` | maximum comparison report quality refinement passes |
| `HARNESSGRAPH_REPORT_MAX_EVIDENCE_PER_REPO` | `80` | Maximum selected evidence records per repo in a report evidence bundle; reports also record total evidence counts for transparency |
| `HARNESSGRAPH_LLM_PROVIDER` | `openai` with `OPENAI_API_KEY`, otherwise `disabled` | optional Ask classifier provider |
| `HARNESSGRAPH_LLM_MODEL` | `gpt-5-nano` | optional Ask LLM model |
| `HARNESSGRAPH_LLM_CLASSIFIER_ENABLED` | `true` with `OPENAI_API_KEY`, otherwise `false` | opt-in LLM fallback for low-confidence question classification |
| `HARNESSGRAPH_LLM_POLISH_ENABLED` | `false` | reserved opt-in polish layer for deterministic Ask blocks |
| `HARNESSGRAPH_LLM_TIMEOUT_MS` | `30000` with `OPENAI_API_KEY`, otherwise `3000` | optional Ask LLM timeout |
| `HARNESSGRAPH_DEMO_MODE` | `local` | Set to `public` for hosted read-only demo policy |
| `HARNESSGRAPH_PUBLIC_READ_ONLY` | `0` | Blocks write/AI endpoints without a demo unlock code when enabled |
| `HARNESSGRAPH_DEMO_UNLOCK_CODE_HASH` | unset | SHA-256 hash of the demo unlock code; never expose the raw code in frontend config |
| `HARNESSGRAPH_DAILY_OPENAI_USD_CAP` | `2.00` | Daily public-demo AI budget cap |
| `HARNESSGRAPH_OPENAI_PRICE_TABLE_JSON` | `{}` | Optional per-capability estimated USD overrides, for example `{"ask":0.002,"semantic":0.0002,"report":0.05,"index_qdrant":0.01}` |
| `HARNESSGRAPH_CORS_ORIGINS` | local Next.js origins | API |
| `NEXT_PUBLIC_API_BASE_URL` | selected API URL from `.harnessgraph-dev.env` | web |
| `NEXT_PUBLIC_WS_BASE_URL` | selected API WebSocket URL from `.harnessgraph-dev.env` | web |
| `API_HOST` | `127.0.0.1` | `make api-dev` |
| `API_PORT` | `8010`, or next free port | `make api-dev` |
| `WEB_HOST` | `127.0.0.1` | `make web-dev` |
| `WEB_PORT` | `3001`, or next free port | `make web-dev` |

Only `NEXT_PUBLIC_*` variables should be exposed to frontend code.

## Infra Lifecycle

### Full Docker Stack

The project root contains `docker-compose.yml` for server deployments. From the repository root, this starts Postgres, Qdrant, Neo4j, API, worker, and web:

```bash
docker-compose build
docker-compose rm -sf api worker web
docker-compose up -d
```

The root compose file builds the API, worker, and web apps as local images. The web app starts
with production `next start`; the API and worker run the installed `harnessgraph` package while
mounting only derived `data/` and `reports/` directories. Rebuild before redeploying whenever code
or browser-visible `NEXT_PUBLIC_*` URLs change. Every service uses `restart: unless-stopped`;
containers restart after host reboot once the Docker daemon starts.
On Linux servers, enable Docker boot startup:

```bash
systemctl enable --now docker
```

For public browser access, set `HARNESSGRAPH_PUBLIC_HOST` or explicit browser URLs in `.env` before startup:

```env
HARNESSGRAPH_PUBLIC_HOST=your-domain.example
NEXT_PUBLIC_API_BASE_URL=https://your-domain.example
NEXT_PUBLIC_WS_BASE_URL=wss://your-domain.example
HARNESSGRAPH_POSTGRES_PASSWORD=<strong-random-password>
HARNESSGRAPH_NEO4J_PASSWORD=<strong-random-password>
CLOUDFLARE_TUNNEL_TOKEN=...
```

The root compose file includes a `cloudflared` service. It does not publish Postgres, Qdrant, or Neo4j host ports. The web and API services bind to `127.0.0.1` by default through `HARNESSGRAPH_BIND_ADDRESS`, so Cloudflare can reach them from the host while they are not directly exposed on the server's public interface. Configure Cloudflare published application routes in this order:

```text
your-domain.example /api/* -> http://localhost:8010
your-domain.example /ws/*  -> http://localhost:8010
your-domain.example *      -> http://localhost:3001
```

If the catch-all `*` route is listed before `/api/*` or `/ws/*`, it may capture API and WebSocket requests before they reach FastAPI.

### Local Development Infra

Start local databases and indexes:

```bash
make infra-up
```

This command chooses non-conflicting host ports, writes them to `.harnessgraph-dev.env`, and then starts Postgres, Qdrant, and Neo4j.

Check dependency health:

```bash
make doctor
```

Switch local model-backed demo settings:

```bash
make openai-demo-env
```

This writes provider/model names to `.harnessgraph-dev.env` and leaves `OPENAI_API_KEY` in `.env` or the shell environment. Restart `make api-dev` and `make worker` after changing model settings.

Stop local databases and indexes:

```bash
make infra-down
```

The target repositories are not managed by Docker Compose. They remain local read-only inputs under `research/repos/`.

## API Lifecycle

Start the API:

```bash
make api-dev
```

The script initializes the database before starting Uvicorn. Health endpoints:

```bash
make doctor
```

## Worker Lifecycle

Start the worker:

```bash
make worker
```

The worker polls queued runs, writes AnalysisEvent rows, writes artifacts, and runs configured indexing steps.

## Web Lifecycle

Start the web app:

```bash
make web-dev
```

Open:

```text
the Web browser URL printed by make web-dev
```

Write actions are available directly from the local web UI. Do not expose the API or web app to untrusted networks.

## Troubleshooting

Run:

```bash
make doctor
```

Then check [docs/troubleshooting.md](troubleshooting.md) for dependency-specific fixes.
