# Retrieval Strategy

harnessGraph should use the simplest retrieval method that can answer a question with inspectable evidence.

The retrieval stack should operate in this order:

1. Exact search with `rg` or SQLite FTS.
2. Graph search over source-backed graph artifacts and Neo4j imports.
3. Semantic and hybrid search with Qdrant.
4. Evidence validation against source paths, line ranges, commits, snippets, and artifacts.

Qdrant and Neo4j are now first-class web-service components. The Milestone 1 guidance below explains why they were not part of the first read-only file inventory slice, not why they are optional.

## Principles

- Exact source evidence is the source of truth.
- Semantic hits are leads, not evidence.
- Every accepted claim must cite file path, line range, commit hash, release note, or extracted source snippet.
- Retrieval systems should return artifact refs and source locations, not large payloads in workflow state.
- Local deterministic retrieval should work without network access or external services.

## Exact Search

Exact search should be the default retrieval layer for known identifiers and literal facts.

Use `ripgrep` first when searching local checkouts:

- File names
- Command names
- Skill names
- Hook names
- Config keys
- Plugin metadata keys
- Function or class names
- Literal strings from docs, scripts, or release notes

`rg` is fast, dependency-light, and easy to cite because it can return file paths and line numbers directly.

SQLite FTS becomes useful when harnessGraph has extracted stable text chunks and wants repeatable indexed search without shelling out each time. SQLite FTS is a good fit for:

- Markdown section search
- Extracted evidence search
- Small-to-medium local research indexes
- CI-friendly deterministic tests
- Queries where line ranges are already stored in chunk metadata

Exact search should produce candidate evidence records with:

- `repo_id`
- `commit`
- `path`
- `start_line`
- `end_line`
- `snippet`
- `match_text`
- `retrieval_method`

## Graph Search

Graph search should answer relationship questions after harnessGraph has extracted source-backed nodes and edges.

Build a deterministic graph model before importing into Neo4j. The JSON-shaped model is inspectable, easy to diff, easy to test, and gives the importer a stable evidence-backed contract.

JSON graph artifacts should represent relationships such as:

- repo contains file
- file defines skill
- skill references hook
- plugin metadata declares command
- command invokes script
- report claim cites evidence
- commit changes file

Use graph search for:

- Which skills exist in a harness?
- Which files support a command map?
- Which hooks are declared by plugin metadata?
- Which evidence supports this architecture claim?
- How did a workflow area change across commits?

Neo4j is the interactive graph store for the web service. It becomes valuable when the UI needs graph traversal, timeline exploration, constrained named queries, and multi-repo relationship analysis. See `docs/architecture/neo4j-schema.md` for the import schema and evidence policy.

## Qdrant Semantic Search

Qdrant is the semantic discovery layer for fuzzy retrieval. It should not replace exact search or graph search.

Semantic search is valuable when the user asks conceptual questions where the exact vocabulary is unknown or inconsistent across harnesses.

Examples:

- "Where does this harness define safety boundaries?"
- "Find workflows related to parallel agent dispatch."
- "Which files explain how skills are installed?"
- "Where is context compaction or session resume behavior discussed?"
- "Find plugin metadata that exposes hooks or commands."

Qdrant results must be validated against source artifacts before they become report evidence. A high vector score should only promote a chunk for inspection.

## Why Qdrant Is Not Milestone 1

Milestone 1 is read-only repo ingestion. Its output is a file index with relative paths, sizes, extensions, categories, and simple booleans. That milestone does not parse entities, extract chunks, generate embeddings, build graphs, or call model APIs.

Adding Qdrant in Milestone 1 would be premature because:

- There are no stable chunks to embed yet.
- There is no evidence artifact schema to attach results to.
- Embedding generation would require model selection and likely network or local model setup.
- Qdrant would add operational complexity before exact search has been evaluated.
- File-level metadata can be answered deterministically without vector search.

Milestone 1 should remain dependency-light and reproducible.

## When Qdrant Becomes Useful

Qdrant becomes useful after harnessGraph has:

- Deterministic chunk extraction.
- Stable artifact IDs.
- Evidence records with source locations.
- Exact search baselines.
- A small benchmark set of retrieval questions.
- A policy that semantic hits must be source-validated.

The likely introduction point is after exact search and JSON graph traversal can already produce evidence-backed reports. Qdrant should then improve recall for conceptual discovery, not provide the first evidence layer.

## Proposed Qdrant Payload Schema

Each Qdrant point should represent one source-backed chunk. The vector stores the semantic representation. The payload stores enough metadata to reconnect the hit to source evidence.

Proposed payload:

```json
{
  "schema_version": 1,
  "chunk_id": "oh-my-codex:README.md:section:introduction",
  "repo_id": "oh-my-codex",
  "run_id": "analysis-run-id",
  "commit_sha": "abc1234",
  "path": "README.md",
  "line_start": 1,
  "line_end": 24,
  "heading_path": ["Introduction"],
  "entity_type": "concept",
  "entity_id": "README.md:1",
  "entity_name": "Introduction",
  "chunk_type": "readme_section",
  "chunk_hash": "sha256...",
  "text_hash": "sha256...",
  "evidence_id": "evidence-id"
}
```

Payload rules:

- Store relative paths only.
- Store line ranges whenever possible.
- Store commit hashes for target repo evidence.
- Store `evidence_id` so search results can open the source-backed evidence record.
- Store small metadata fields, not full documents.
- Keep `schema_version` for future migrations.

The chunk text may be included in Qdrant payload only if size limits and privacy constraints are acceptable. The safer default is to store text in a local artifact and keep Qdrant payloads metadata-focused.

## Chunking Strategy

Chunking should preserve source boundaries that humans recognize. It should avoid arbitrary fixed-size chunks until structural chunking has failed.

### README Sections

Split README files by Markdown headings.

Recommended fields:

- `chunk_type`: `readme_section`
- `title`: heading text
- `start_line`
- `end_line`
- `heading_level`
- `parent_ref` for nested sections

Keep introductory text before the first heading as a separate `readme_preamble` chunk.

### SKILL.md Sections

Split `SKILL.md` files by Markdown headings and preserve the skill directory as metadata.

Recommended fields:

- `chunk_type`: `skill_section`
- `skill_name`
- `title`
- `start_line`
- `end_line`
- `category`: `skills`

If a `SKILL.md` has frontmatter or a structured description block later, store that as a separate `skill_metadata` chunk.

### AGENTS.md Sections

Split `AGENTS.md` files by headings. Preserve the governing path scope because AGENTS instructions apply by directory.

Recommended fields:

- `chunk_type`: `agent_instruction_section`
- `scope_path`
- `title`
- `start_line`
- `end_line`
- `category`: `agents`

The payload should make it clear whether the section is from a root instruction file or a nested instruction file.

### Hook Scripts

Chunk hook scripts by whole file first. Later, split by function definitions when the language is known.

Recommended fields:

- `chunk_type`: `hook_script`
- `hook_name`
- `start_line`
- `end_line`
- `language`
- `category`: `hooks`

Small hook scripts should stay as one chunk to preserve context. Large scripts can be split by functions or logical comment headers.

### Plugin Metadata

Chunk plugin metadata by structured object, not by raw line count.

Recommended fields:

- `chunk_type`: `plugin_metadata_object`
- `metadata_kind`: `plugin`, `marketplace`, `hook`, `command`, or `skill`
- `json_pointer`
- `start_line`
- `end_line`
- `category`: `plugin_metadata`

Use a JSON parser for structure once metadata parsing is implemented. Until then, whole-file metadata chunks are acceptable.

### Source Functions And Classes Later

Source code chunking should wait until entity parsing exists.

Later chunks should map to:

- Function definitions
- Class definitions
- Module-level constants
- CLI command handlers
- Test cases

Recommended fields:

- `chunk_type`: `source_function` or `source_class`
- `symbol`
- `language`
- `start_line`
- `end_line`
- `category`: `source`

Do not use Qdrant for source functions/classes until harnessGraph can extract source locations deterministically.

## Example Semantic Queries

Potential Qdrant queries:

- "How does this harness discover available skills?"
- "Where does the project explain hooks that run at session start?"
- "Find documentation about installing plugins into Codex."
- "Which sections describe parallel agent dispatch?"
- "Where are safety, approvals, or sandbox behavior discussed?"
- "Find files that explain command routing or slash commands."
- "Where does the harness persist session or run state?"
- "Which docs describe testing a skill before release?"

For each query, Qdrant should return candidate chunk refs. harnessGraph should then load the source artifact, verify the snippet and line range, and only then use it as evidence.

## Evaluation Plan

Qdrant should be introduced only with an evaluation plan that compares it against exact search.

Build a small benchmark set:

- 20 to 50 retrieval questions across oh-my-codex and Superpowers.
- Include literal questions where exact search should win.
- Include conceptual questions where semantic search may improve recall.
- Record expected source files and line ranges where possible.

Measure exact search:

- `rg` hits for direct terms.
- SQLite FTS hits over extracted chunks.
- Recall@5 and Recall@10.
- Precision@5.
- Whether cited line ranges are correct.
- Runtime and setup cost.

Measure Qdrant:

- Recall@5 and Recall@10.
- Precision@5 after source validation.
- Number of useful hits not found by exact search.
- Number of high-scoring false leads.
- Runtime and indexing cost.
- Embedding model and dimension stability.

Compare combined retrieval:

1. Exact search only.
2. Qdrant only.
3. Exact search plus Qdrant reranked candidates.
4. Exact search, Neo4j graph expansion, then Qdrant fallback.

Qdrant should be adopted only if it improves recall for conceptual questions without weakening evidence quality or making local deterministic workflows impractical.

## Combined Flow

A future retrieval flow should usually work like this:

1. Try exact search for direct identifiers and literal terms.
2. Use Neo4j graph search to expand through known source-backed relationships.
3. Use Qdrant only when exact and graph search miss relevant conceptual material.
4. Load source artifacts for every candidate.
5. Validate file path, line range, commit, and snippet.
6. Store accepted evidence with provenance.
7. Cite accepted evidence in reports.

This keeps harnessGraph grounded in source-backed analysis while leaving room for semantic discovery.

## Non-Goals

This document describes retrieval responsibilities. Implementation details live in the Qdrant indexing and Neo4j schema documents, and future LLM-powered answer/report generation must still validate every retrieved candidate against stored evidence.
