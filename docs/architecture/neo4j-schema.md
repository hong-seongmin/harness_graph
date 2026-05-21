# Neo4j Graph Schema

harnessGraph uses Neo4j to make harness structure and evolution queryable after deterministic ingestion has produced source-backed artifacts. Neo4j is an index over evidence, not the source of truth. Source repositories stay read-only, and every imported entity or change event should point back to an Evidence node whenever a path, line range, commit, or extracted record is available.

## Scope

The graph import currently reads the registered local repository path and builds a deterministic graph from:

- file tree scanning
- file classification
- markdown/config/hook entity extraction
- local git history mining

It does not call LLMs, parse PDFs, modify target repositories, or require Qdrant.

## Node Labels

Every imported node also receives the internal `HarnessGraphNode` label. Public graph responses still expose the domain `type` values below; the shared label exists so Neo4j relationship upserts can use one indexed `id` lookup across all node types.

- `Repo`: registered repository.
- `File`: source, markdown, config, hook, test, docs, or metadata file.
- `Skill`: extracted skill section or `SKILL.md` entity.
- `Command`: extracted command document or command section.
- `AgentRole`: extracted `AGENTS.md`, `CLAUDE.md`, or similar agent instruction section.
- `Hook`: hook script or hook documentation entity.
- `Workflow`: extracted workflow section when detected by deterministic headings or paths.
- `WorkflowStep`: extracted ordered workflow step or named phase.
- `PluginSurface`: plugin metadata or plugin-facing configuration.
- `Concept`: extracted docs/config/release-note concept.
- `Evidence`: source-backed evidence for an entity or git change.
- `Commit`: git commit from local history.
- `ChangeEvent`: file-level change within a commit.
- `Report`: future evidence-checked report artifact.

All node labels use a stable `id` property with an idempotent uniqueness constraint.

## Relationship Types

- `HAS_FILE`: repo to file.
- `HAS_SKILL`: repo to skill.
- `DEFINES_COMMAND`: repo to command.
- `HAS_AGENT_ROLE`: repo to agent role.
- `HAS_HOOK`: repo to hook.
- `HAS_WORKFLOW`: repo to workflow.
- `HAS_STEP`: workflow to workflow step.
- `ENFORCES`: agent instruction or policy-like entity to the workflow, skill, command, or hook it constrains.
- `IMPLEMENTS`: skill, hook, or plugin surface to the workflow, command, skill, or hook it implements.
- `MENTIONS`: file or repo to extracted concept/plugin/entity.
- `SUPPORTED_BY`: claim-like entity or change event to evidence.
- `EXTRACTED_FROM`: entity or evidence to extraction source.
- `TOUCHED`: commit to file.
- `INTRODUCED`: commit to introduced change event.
- `MODIFIED`: commit to modified change event.
- `AFFECTED`: change event to affected file, or generic affected edge.
- `EVOLVED_IN`: repo to commit, or change event to commit.
- `SIMILAR_TO`: cross-repo entity similarity edge, currently based on same type plus exact label match or shared significant label token for skills, commands, and plugin surfaces.
- `DIFFERS_FROM`: cross-repo comparison edge, currently linking distinct imported repos.

## Evidence Policy

`Skill`, `Workflow`, `Concept`, and `ChangeEvent` nodes must link to `Evidence` when possible.

Source evidence stores:

- `repo_id`
- `evidence_kind`
- `path`
- `line_start`
- `line_end`
- `commit_sha`
- `entity_id`
- `entity_type`

Git change evidence stores:

- `repo_id`
- `evidence_kind`
- `path`
- `commit_sha`
- `status`

Neo4j stores compact evidence metadata and relationships. Large extracted artifacts, full snippets, rendered reports, embeddings, and LangGraph workflow state remain outside Neo4j in the artifact store or specialized indexes.

## Idempotent Import

The importer upserts nodes by stable `id` and relationships by stable relationship `id`.

Typical command flow:

```bash
harnessgraph graph init
harnessgraph graph import oh-my-codex
harnessgraph graph query repo_graph --repo-id oh-my-codex
harnessgraph graph query workflow_graph --repo-id oh-my-codex
harnessgraph graph query skill_command_graph --repo-id oh-my-codex
harnessgraph graph query evolution_graph --repo-id oh-my-codex
harnessgraph graph query comparison_graph
```

Typical API flow:

```http
POST /api/repos/{repo_id}/index/neo4j
GET /api/repos/{repo_id}/graph?view=overview
GET /api/repos/{repo_id}/graph?view=workflow
GET /api/repos/{repo_id}/graph?view=skill_command
GET /api/repos/{repo_id}/graph?view=evolution
GET /api/repos/{repo_id}/timeline
POST /api/graph/query
```

Responses use the frontend graph shape:

```json
{
  "nodes": [{ "id": "repo:oh-my-codex", "type": "Repo", "label": "oh-my-codex", "data": {} }],
  "edges": [{ "id": "edge:...", "source": "repo:oh-my-codex", "target": "file:...", "type": "HAS_FILE", "data": {} }]
}
```

## Query Names

The first constrained named queries are:

- `repos`: list repository nodes.
- `repo_graph`, `repo_overview`, `overview`: return the overview harness graph for one repository.
- `workflow_graph`, `workflow`: return workflows, workflow steps, related skills/commands, and evidence.
- `skill_command_graph`, `skill_command`: return skills, commands, plugin surfaces, hooks, and evidence.
- `evolution_graph`, `timeline`, `evolution`: return commits, change events, touched files, and git evidence.
- `comparison_graph`, `comparison`: return cross-repo `SIMILAR_TO` and `DIFFERS_FROM` relationships.
- `schema`: CLI-only schema metadata for node labels and relationship types.

Free-form Cypher is intentionally not exposed yet. The web service should prefer constrained named queries until authorization, result limits, and evidence checking are in place.

Sample read-only Cypher queries for local demos are stored in `examples/graphs/neo4j-demo-queries.cypher`.
