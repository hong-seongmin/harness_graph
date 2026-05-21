# Troubleshooting

Start with:

```bash
make doctor
```

The doctor command reports missing tools, unreachable local services, missing target repo folders, and import failures with fix hints.

## Qdrant Down

Symptoms:

- semantic search returns a dependency error,
- Qdrant indexing fails while analysis artifacts still exist,
- `/api/health/dependencies` reports `qdrant` as not ok.

Fix:

```bash
make infra-up
make doctor
```

If the container is running but search still fails, re-index after analysis succeeds:

```bash
harnessgraph index qdrant oh-my-codex
harnessgraph index qdrant superpowers
```

## Neo4j Auth Failure

Symptoms:

- graph page shows a Neo4j dependency error,
- graph import fails,
- `/api/health/dependencies` reports `neo4j` as not ok.

Fix:

```bash
make infra-up
```

Default local credentials:

```text
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=harnessgraph
```

If you changed the password, export matching variables before starting the API and worker:

```bash
export HARNESSGRAPH_NEO4J_PASSWORD='your-password'
make api-dev
make worker
```

## OpenAI Key Missing

Symptoms:

- OpenAI embeddings fail,
- Deep Agents mode cannot call a model,
- report generation records a deterministic fallback reason.

Local deterministic mode does not require OpenAI credentials. For model-backed runs:

```bash
export OPENAI_API_KEY='...'
make openai-demo-env
make api-dev
make worker
```

Expected dependency health should include:

```text
embedding_provider: openai:text-embedding-3-small dimension=1536
llm_provider: openai:gpt-5-nano classifier=True polish=False
report_agent: deepagents:gpt-5-nano critic:gpt-5-mini routes(surface:gpt-5-nano, behavior:gpt-5-mini, implication:gpt-5-mini, writer:gpt-5-mini, checker:gpt-5-nano)
```

If health still shows the embedding provider as unavailable, restart `make api-dev` and `make worker` after `make openai-demo-env`. Keep OpenAI keys in backend environment only. Do not put secrets in `NEXT_PUBLIC_*` variables.

## Worker Not Running

Symptoms:

- analysis runs stay `queued`,
- WebSocket stream has no new run events,
- `make demo-status` shows no latest succeeded run.

Fix:

```bash
make worker
```

Then watch status:

```bash
make demo-status
```

If a run failed because Qdrant or Neo4j was down, restart infra and queue a new analysis run:

```bash
make infra-up
make demo-analyze
```

## WebSocket Not Connecting

Symptoms:

- repo detail page loads but run events do not update live,
- browser console shows WebSocket connection errors.

Fix:

1. Confirm the API is running:

   ```bash
   make doctor
   ```

2. Confirm the web app uses the right WebSocket base URL:

   ```bash
   make web-dev
   ```

3. If `make api-dev` selected a non-default API port, restart the web app after the API so it can read `.harnessgraph-dev.env`.

## Python Command Not Found

Symptoms:

- scripts or docs fail on systems without a `python` executable.

harnessGraph commands use `uv run python` or `python3` consistently. Fix local shell usage by running:

```bash
uv run python --version
python3 --version
```

If `uv` is missing:

```bash
make doctor
```

Follow the `uv` install hint printed by doctor.

## Port Already In Use

Symptoms:

- `make api-dev` or `make web-dev` reports an address already in use.

Fix:

```bash
API_PORT=8011 make api-dev
WEB_PORT=3002 make web-dev
```

By default, `make api-dev` and `make web-dev` already choose the next free port when the requested port is busy. The selected values are written to `.harnessgraph-dev.env`.

For a specific external hostname or LAN IP, set:

```bash
HARNESSGRAPH_PUBLIC_HOST=192.0.2.10 make api-dev
HARNESSGRAPH_PUBLIC_HOST=192.0.2.10 make web-dev
```

## Demo Repos Missing

Symptoms:

- `make demo-seed` cannot register `research/repos/oh-my-codex` or `research/repos/superpowers`.

Fix:

```bash
ls research/repos
```

Fetch or clone the target repositories into:

```text
research/repos/oh-my-codex
research/repos/superpowers
```

Do not edit files inside those target repositories during harnessGraph development.
