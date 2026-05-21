# Security Notes

harnessGraph analyzes local repositories and generates evidence-backed artifacts for humans. Target repositories are inputs, and generated data is stored outside those targets. The local API does not include built-in authentication; bind it only to networks you trust or put it behind external authentication for shared deployments.

## Read-Only Target Repository Policy

- Do not modify repositories under `research/repos/` or `data/repos/`.
- Treat registered repository paths as read-only analysis inputs.
- Write derived data only under harnessGraph-owned locations such as `data/`, `reports/`, the metadata database, Qdrant, and Neo4j.
- Ingestion, file classification, entity extraction, git mining, graph import, and report generation must not run formatters, package managers, generators, migrations, or hooks inside target repositories.
- Tests that use fixture repositories may copy fixtures into temporary directories, but production code must not mutate registered targets.

## Secret Handling

- Never commit `.env` files, API keys, database passwords, auth tokens, or generated logs containing secrets.
- Deep Agents and LLM calls are backend-only and must be disabled or mocked unless runtime credentials are explicitly supplied.
- The frontend must not contain backend secrets. Browser-visible environment variables are limited to `NEXT_PUBLIC_API_BASE_URL` and `NEXT_PUBLIC_WS_BASE_URL`.
- Tools exposed to agents must return bounded, evidence-focused outputs and must not expose raw process environments or secret-bearing config files.
- Generated reports must not print credentials, tokens, local private keys, or raw environment dumps found during repository analysis.

## Local And Public Demo Access Behavior

Read and write endpoints are available without a harnessGraph auth token. Write actions can register repos, start runs, write artifacts, generate reports, and mutate Qdrant or Neo4j indexes, so do not expose the API to untrusted networks. For shared or public deployments, use normal authentication, authorization, and TLS at the reverse proxy or hosting layer.

For portfolio/demo hosting, set `HARNESSGRAPH_DEMO_MODE=public` and `HARNESSGRAPH_PUBLIC_READ_ONLY=1`. In that mode, read-only pages remain public, but write and AI-costing endpoints require a server-validated demo unlock code. The browser must never receive `OPENAI_API_KEY`; it only sends the short demo code in `X-HarnessGraph-Demo-Code`, and the server enforces daily OpenAI budget caps.

## Evidence And Claim Safety

Every architectural claim, comparison claim, generated answer, and report paragraph must be tied to stored evidence: file path and line range, commit hash, release note, extracted source snippet, or another evidence record. Semantic search hits, graph paths, and LLM output are leads until evidence validation confirms them.

Unsupported claims must be removed or moved into an unsupported-claims section. Do not fill evidence gaps with assumptions.

## Dependency Health

`GET /api/health/dependencies` reports database, Qdrant, Neo4j, embedding provider, report agent mode, and worker heartbeat status. Qdrant or Neo4j outages should produce clear status errors without taking down the entire API.
