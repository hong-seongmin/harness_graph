import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ComparisonMatrix } from "@/components/domain/ComparisonMatrix";
import type { AnalysisRunSummary, ReportListItem, Repo } from "@/lib/api";

describe("ComparisonMatrix", () => {
  it("renders concrete run, artifact, graph, and report status instead of placeholder text", () => {
    render(<ComparisonMatrix repos={repos} runs={runs} reports={reports} />);

    expect(screen.getByText("Succeeded")).toBeInTheDocument();
    expect(screen.getAllByText("2 artifact refs")).toHaveLength(1);
    expect(screen.getAllByText("Entity map ready")).toHaveLength(1);
    expect(screen.getAllByText("Projection ready")).toHaveLength(1);
    expect(screen.getByText("1 repo report")).toBeInTheDocument();
    expect(screen.queryByText("Available after analysis")).not.toBeInTheDocument();
  });

  it("uses reports list as the report row ground truth", () => {
    render(
      <ComparisonMatrix
        repos={repos}
        runs={[...runs, succeededReportRunWithoutReport]}
        reports={[]}
      />
    );

    expect(screen.getByText("No reports")).toBeInTheDocument();
    expect(screen.queryByText("repo_teardown • succeeded")).not.toBeInTheDocument();
  });
});

const repos: Repo[] = [
  {
    repo_id: "oh-my-codex",
    display_name: "Oh My Codex",
    local_path: "/repo/omx",
    upstream_url: null,
    read_only: true,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z"
  }
];

const runs: AnalysisRunSummary[] = [
  {
    run_id: "analysis-1",
    repo_id: "oh-my-codex",
    kind: "analysis",
    status: "succeeded",
    artifact_count: 2,
    artifact_keys: ["entity_map", "graph_projection_index"],
    latest_error: null,
    report_type: null,
    related_repo_ids: [],
    created_at: "2026-01-02T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z"
  },
  {
    run_id: "report-1",
    repo_id: "oh-my-codex",
    kind: "report",
    status: "succeeded",
    artifact_count: 1,
    artifact_keys: ["report"],
    latest_error: null,
    report_type: "repo_teardown",
    related_repo_ids: ["oh-my-codex"],
    created_at: "2026-01-03T00:00:00Z",
    updated_at: "2026-01-03T00:00:00Z"
  }
];

const succeededReportRunWithoutReport: AnalysisRunSummary = {
  run_id: "report-run-without-report-row",
  repo_id: "oh-my-codex",
  kind: "report",
  status: "succeeded",
  artifact_count: 1,
  artifact_keys: ["report"],
  latest_error: null,
  report_type: "repo_teardown",
  related_repo_ids: ["oh-my-codex"],
  created_at: "2026-01-04T00:00:00Z",
  updated_at: "2026-01-04T00:00:00Z"
};

const reports: ReportListItem[] = [
  {
    report_id: "report-1",
    title: "Repo teardown",
    status: "ready",
    report_type: "repo_teardown",
    repo_ids: ["oh-my-codex"],
    run_id: "report-1",
    artifact_id: "artifact-1",
    evidence_check_artifact_id: "artifact-2",
    created_at: "2026-01-03T00:00:00Z",
    updated_at: "2026-01-03T00:00:00Z"
  }
];
