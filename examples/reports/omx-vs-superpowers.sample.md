# OMX vs Superpowers Sample Comparison Report

This fixture shows the evidence-backed report shape that harnessGraph generates. It is not a fresh live analysis result.

## Executive Summary

- The sample compares the two primary target repositories configured in the research manifest: `oh-my-codex` and `superpowers`. (source:research/sources.json)
- `oh-my-codex` is listed with local path `research/repos/oh-my-codex` and role `primary-target`. (source:research/sources.json)
- `superpowers` is listed with local path `research/repos/superpowers` and role `primary-target`. (source:research/sources.json)

## Architecture Map

- The manifest registers `oh-my-codex` as an analysis target with full-history git mining enabled. (source:research/sources.json)
- The manifest registers `superpowers` as an analysis target with full-history git mining enabled. (source:research/sources.json)
- A live report should replace these manifest-level facts with extracted `Repo`, `File`, `Skill`, `Command`, `Workflow`, `Hook`, `PluginSurface`, and `Evidence` graph facts. (source:research/sources.json)

## Workflow Map

- Workflow details are intentionally bounded in this fixture because no generated workflow-map artifact is bundled with the sample. (source:research/sources.json)
- A live demo report should cite workflow entities extracted from Markdown headings, ordered lists, `SKILL.md` sections, `AGENTS.md` sections, hook scripts, and plugin metadata. (source:research/sources.json)

## Skill/Command Map

- Skill and command details must come from generated entity-map artifacts or cited repository line ranges in a live report. (source:research/sources.json)
- This sample keeps the skill/command comparison at manifest scope to avoid unsupported repository claims. (source:research/sources.json)

## Evolution Analysis

- Both sample targets are configured with `full_history: true`, so a live demo can mine git history for change events. (source:research/sources.json)
- A live report should cite `Commit`, `ChangeEvent`, and source evidence records rather than inferring evolution from repo names. (source:research/sources.json)

## Evidence Appendix

| Evidence ID | Source | Notes |
| --- | --- | --- |
| `sample:evidence:primary-targets` | `research/sources.json:60-74` | Primary target repo block |
| `sample:evidence:omx-target` | `research/sources.json:61-67` | OMX target metadata |
| `sample:evidence:superpowers-target` | `research/sources.json:68-74` | Superpowers target metadata |

## Source Appendix

- evidence:sample:evidence:primary-targets | repo:`harnessGraph` | `research/sources.json:60-74` | commit: not available | kind:`manifest`
- evidence:sample:evidence:omx-target | repo:`harnessGraph` | `research/sources.json:61-67` | commit: not available | kind:`manifest`
- evidence:sample:evidence:superpowers-target | repo:`harnessGraph` | `research/sources.json:68-74` | commit: not available | kind:`manifest`

## Unsupported Claims

- None.
