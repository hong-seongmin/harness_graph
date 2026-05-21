# Contributing To harnessGraph

Thanks for helping improve harnessGraph. This project is a web service for evidence-backed analysis of AI coding agent harness repositories.

## Local Setup

Install Python and frontend dependencies:

```bash
uv sync --extra dev
pnpm install
```

Start local infrastructure when working on the full stack:

```bash
make infra-up
```

Run the API, worker, and web app in separate terminals:

```bash
make api-dev
make worker
make web-dev
```

## Validation Commands

Run the same checks CI uses:

```bash
make lint
make typecheck
make test
```

Useful narrower targets:

```bash
make backend-lint
make backend-typecheck
make backend-test
make frontend-lint
make frontend-typecheck
make frontend-test
make format-check
```

## API Contract

Export the OpenAPI schema when reviewing API changes:

```bash
harnessgraph api export-openapi --output /tmp/harnessgraph-openapi.json
```

Keep [docs/api.md](docs/api.md) aligned with any intentional API shape changes.

## Evidence Policy

Every report, comparison, and architecture claim must cite evidence. Valid evidence includes a source file path with line range, commit hash, release note, extracted source snippet, artifact ref, or evidence record.

Semantic search and graph retrieval are discovery mechanisms. Claims become reportable only after evidence checking.

## Repository Safety

Do not modify target repositories under `research/repos/` or `data/repos/`. Treat them as read-only inputs. Write generated artifacts under `data/`, `reports/`, the database, Qdrant, or Neo4j.

## Pull Request Expectations

- Keep changes PR-sized and focused.
- Add or update tests for observable behavior.
- Run relevant lint, typecheck, and tests before requesting review.
- Do not commit secrets, local databases, generated bulky artifacts, dependency caches, or downloaded research PDFs.
- Do not put backend secrets in frontend code.
