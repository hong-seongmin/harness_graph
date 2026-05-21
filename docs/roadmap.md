# Roadmap

## v0.0 - Skeleton

- Create the Python package and `harnessgraph` CLI.
- Load `research/sources.json`.
- Add stub command surfaces for research, ingest, inspect, report, and compare.
- Document project scope, evidence rules, and initial architecture constraints.
- Add tests for CLI help and manifest loading.

## v0.1 - Source Inventory

- Build a read-only repository inventory for target harnesses.
- Record files, languages, sizes, hashes, Git metadata, and ignored paths.
- Emit source inventory artifacts with stable IDs and source provenance.
- Keep all target repository access read-only.

Milestone 1 starts this scope with deterministic file indexes and Markdown file-map reports. Language detection, hashes, and Git metadata remain future work.

## v0.2 - Evidence Extraction

- Extract evidence records from source files, docs, release notes, and commit history.
- Store snippets with file path, line range, commit hash, and extraction metadata.
- Separate raw evidence from interpretation.
- Add validation for missing or malformed provenance.

## v0.3 - Harness Maps

- Generate architecture, workflow, skill, command, and configuration maps from evidence records.
- Support human-readable Markdown outputs.
- Require every map node and edge to cite evidence.
- Add confidence levels for claims with partial evidence.

## v0.4 - Evolution Timelines

- Analyze Git history for harness structure changes.
- Track command, skill, configuration, and workflow evolution over time.
- Link timeline entries to commits, files, and extracted evidence.
- Add release-note correlation when available.

## v0.5 - Comparison Reports

- Compare two or more harness repositories across architecture, workflow, extensibility, safety, and context-management dimensions.
- Keep comparison claims evidence-backed.
- Highlight differences, similarities, and unknowns.
- Emit Markdown reports suitable for human review.

## v0.6 - Graph Artifacts

- Introduce a local graph artifact model for repositories, evidence, claims, workflows, and comparisons.
- Keep graph artifacts file-backed and inspectable before introducing a graph database.
- Define stable artifact references that future orchestration can pass around safely.
- Add graph consistency checks.

## v0.7 - Hybrid Retrieval Design

- Introduce exact search and graph traversal as primary retrieval paths.
- Add semantic retrieval only where exact and graph search are insufficient.
- Prepare Qdrant integration behind an explicit interface, without making it required for basic operation.
- Evaluate retrieval quality against evidence-backed analysis tasks.
