# Demo Walkthrough

This walkthrough is the short portfolio narrative for the local harnessGraph demo.

## Setup

Start the local stack:

```bash
make infra-up
make api-dev
make worker
make web-dev
```

Open:

```text
the Web browser URL printed by make web-dev
```

The dashboard should show the API, Postgres, Qdrant, and Neo4j dependency panel.

## Seed

Register the two primary target repositories:

```bash
make demo-seed
```

Expected output:

```text
registered oh-my-codex
registered superpowers
```

If they already exist, the command prints `already registered`.

## Analyze

Queue analysis runs:

```bash
make demo-analyze
```

Watch the repo detail pages:

```text
/repos/oh-my-codex
/repos/superpowers
```

The run event stream should advance through validation, file scan, entity extraction, git evolution mining, chunk generation, Qdrant indexing, Neo4j import, deterministic report generation, evidence verification, and finish.

## Inspect Outputs

Check status:

```bash
make demo-status
```

Open the graph explorer:

```text
/repos/oh-my-codex/graph
```

Use filters to focus on `Skill`, `Command`, `Workflow`, `WorkflowStep`, `Hook`, `PluginSurface`, and `Evidence`. Select a node to inspect source path, line range, and evidence metadata.

Open the timeline:

```text
/repos/oh-my-codex/timeline
```

Timeline entries should come from git-backed change events and graph relationships.

## Search

Open:

```text
/search
```

Try semantic or hybrid queries:

```text
review gate
durable state
planning workflow
subagent delegation
TDD
```

Each useful result should show repo, source path, line range, snippet, related entity or chunk type, and an evidence link.

## Generate Reports

Generate the portfolio report set:

```bash
make demo-report
```

Expected output:

```text
repo teardown oh-my-codex: ready report=... artifact=... evidence_check=...
repo teardown superpowers: ready report=... artifact=... evidence_check=...
comparison oh-my-codex vs superpowers: ready report=... artifact=... evidence_check=...
```

Open a generated report from the web UI. The report viewer should show:

- executive summary,
- architecture map,
- workflow map,
- skill/command map,
- evolution analysis,
- evidence appendix,
- source appendix,
- unsupported claims section,
- evidence side panel with open and copy-link actions.

## What This Demonstrates

harnessGraph demonstrates a complete evidence-backed repo intelligence loop:

1. register real local harness repos read-only,
2. analyze deterministic file, entity, workflow, and evolution structure,
3. index the same evidence into Qdrant and Neo4j,
4. stream workflow progress to the browser,
5. generate architecture and comparison reports,
6. verify claims against evidence before presentation.
