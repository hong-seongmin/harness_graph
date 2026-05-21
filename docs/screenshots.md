# Screenshot Capture Guide

Use this guide when preparing repository screenshots for the README, project page, or portfolio write-up.

## Prerequisites

Run the full local demo first:

```bash
make infra-up
make api-dev
make worker
make web-dev
make demo-seed
make demo-analyze
make demo-report
```

Wait until `make demo-status` shows succeeded analysis runs for both `oh-my-codex` and `superpowers`.

## Destination

Store committed screenshots under:

```text
docs/assets/screenshots/
```

Do not commit raw browser captures, one-off design audit images, or root-level
screenshots. Keep temporary captures under ignored locations such as
`.playwright-mcp/` or `docs/assets/screenshots/raw/`, then copy only the final
reviewed images into `docs/assets/screenshots/`.

Recommended filenames:

```text
dashboard.png
repo-detail.png
graph-explorer.png
timeline.png
semantic-search.png
compare.png
report-viewer.png
evidence-viewer.png
```

## Required Shots

Capture these pages at desktop width first, then repeat the most important three at mobile width:

| Page | URL | What to show |
| --- | --- | --- |
| Dashboard | Web browser URL + `/dashboard` | dependency health, registered repos, recent runs |
| Repo detail | Web browser URL + `/repos/oh-my-codex` | file/entity artifacts and run event stream |
| Graph explorer | Web browser URL + `/repos/oh-my-codex/graph` | harness entity nodes with evidence details open |
| Timeline | Web browser URL + `/repos/oh-my-codex/timeline` | git change events and line-backed evidence |
| Search | Web browser URL + `/search` | semantic or hybrid results for `planning workflow` |
| Compare | Web browser URL + `/compare` | generated comparison report summary |
| Report viewer | `/reports/{report_id}` | evidence side panel, source appendix, unsupported claims |
| Evidence viewer | `/evidence/{evidence_id}` | source path, line range, snippet |

## Capture Notes

- Use demo data from `research/repos/oh-my-codex` and `research/repos/superpowers`.
- Do not expose local secrets or environment values.
- Do not expose demo unlock codes, local `.env` values, browser chrome, or
  private operational notes.
- Prefer screenshots with dependency health green and completed runs.
- Keep browser chrome out of the image unless documenting local setup.
- Crop only enough to keep the UI readable.
- If Qdrant or Neo4j is intentionally down for a troubleshooting screenshot, make the dependency error visible.

## README Table

After screenshots are captured, replace the placeholder paths in `README.md` with Markdown image tags:

```markdown
![Dashboard](docs/assets/screenshots/dashboard.png)
![Graph Explorer](docs/assets/screenshots/graph-explorer.png)
![Report Viewer](docs/assets/screenshots/report-viewer.png)
```
