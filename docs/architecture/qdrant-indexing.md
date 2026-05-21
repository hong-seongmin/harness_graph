# Qdrant Indexing

Qdrant is now a first-class harnessGraph retrieval component. It provides semantic search over source-backed chunks while exact search, graph search, and evidence validation remain required parts of the product.

## Scope

This slice adds Qdrant chunk indexing and semantic search without adding LLM analysis. Embeddings are produced through an adapter interface:

- `EmbeddingProvider.embed_documents`
- `EmbeddingProvider.embed_query`

The runtime implementation uses OpenAI embeddings when configured with `OPENAI_API_KEY`. Unit tests use a test-only deterministic provider under `tests/support`; deterministic test vectors are not exposed through product CLI, API, or Docker settings.

## Chunk Sources

The indexer creates chunks from:

- README sections
- `SKILL.md` sections
- `AGENTS.md` sections
- Hook scripts
- Plugin metadata files and top-level JSON objects
- Source files as coarse file-level chunks

Chunks preserve relative paths and line ranges whenever possible.

## Payload Schema

Every Qdrant point includes these payload fields:

- `repo_id`
- `run_id`
- `commit_sha`
- `path`
- `line_start`
- `line_end`
- `heading_path`
- `entity_type`
- `entity_id`
- `entity_name`
- `chunk_type`
- `chunk_hash`
- `text_hash`
- `evidence_id`

The payload may also include a short `text_preview` for result display. The payload is not the source of truth; reports must still cite stored source evidence.

## Commands

```bash
harnessgraph index qdrant <repo_id>
harnessgraph search semantic <repo_id> <query>
harnessgraph eval retrieval
```

Useful local options:

```bash
harnessgraph index qdrant fixture --qdrant-url :memory: --embedding-provider openai
harnessgraph search semantic fixture "skill installation" --mode hybrid --entity-type skill --embedding-provider openai
harnessgraph eval retrieval --embedding-provider openai
```

Before running live indexing or live semantic search, set:

```bash
export HARNESSGRAPH_EMBEDDING_PROVIDER=openai
export OPENAI_API_KEY=...
```

When the embedding dimension changes, for example after an OpenAI embedding model or dimension change, the indexer recreates the per-repo Qdrant collection before inserting points. Upserts are batched so large repositories do not exceed Qdrant HTTP payload limits. Embeddings are cached by `text_hash + model + dimension` so repeated analysis does not re-embed unchanged chunks.

## API

```text
POST /api/repos/{repo_id}/index/qdrant
POST /api/search/semantic
```

`/api/search/semantic` accepts `dense` and `hybrid` modes plus `repo_id`, `entity_type`, `chunk_type`, and `top_k` filters. The current hybrid mode uses dense Qdrant retrieval with deterministic lexical reranking.

## Failure Policy

The web app must not fail startup if Qdrant is down. Qdrant failures are returned as clear `503` API responses from indexing/search endpoints. The frontend should surface those responses as service health/status errors.

## Evidence Policy

Qdrant hits are leads, not final evidence. A search hit becomes report evidence only after harnessGraph validates the source path, line range, commit, and snippet against stored artifacts or the read-only repository.
