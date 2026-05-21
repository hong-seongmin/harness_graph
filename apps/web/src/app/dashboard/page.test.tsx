import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "@/app/dashboard/page";

const apiMocks = vi.hoisted(() => ({
  getDashboardSummary: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getDashboardSummary: apiMocks.getDashboardSummary
    }
  };
});

describe("DashboardPage", () => {
  beforeEach(() => {
    apiMocks.getDashboardSummary.mockReset();
    apiMocks.getDashboardSummary.mockResolvedValue(dashboardSummary);
  });

  it("renders an analyst dashboard without duplicate health or unknown repo rows", async () => {
    renderDashboardPage();

    expect(await screen.findByText("Today’s Investigation Queue")).toBeInTheDocument();
    expect(screen.getByText("Repository Intelligence")).toBeInTheDocument();
    expect(screen.getByText("Continue Where You Left Off")).toBeInTheDocument();
    expect(screen.getByText("Superpowers: Operation map missing")).toBeInTheDocument();
    expect(screen.getAllByText("Oh My Codex").length).toBeGreaterThan(0);
    expect(screen.getByText("Compared Oh My Codex vs Superpowers")).toBeInTheDocument();
    expect(screen.queryByText(/unknown repo/i)).not.toBeInTheDocument();
    expect(screen.queryByText("Dependency Health")).not.toBeInTheDocument();
    await waitFor(() => expect(apiMocks.getDashboardSummary).toHaveBeenCalledTimes(1));
  });
});

function renderDashboardPage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
        })
      }
    >
      <DashboardPage />
    </QueryClientProvider>
  );
}

const dashboardSummary = {
  schema_version: 1,
  generated_at: "2026-05-14T00:00:00Z",
  summary: {
    repo_count: 2,
    active_run_count: 0,
    failed_run_count: 0,
    ready_repo_count: 1,
    attention_count: 2,
    latest_activity_at: "2026-05-14T00:00:00Z"
  },
  dependency_issues: [
    {
      id: "dependency:worker",
      name: "worker",
      status: "stale",
      severity: "warning",
      detail: "Last heartbeat was 5m ago."
    }
  ],
  attention_items: [
    {
      id: "repo:superpowers:operation-map-missing",
      severity: "warning",
      title: "Superpowers: Operation map missing",
      detail: "No operation projection artifact is available for this repo.",
      cta_label: "Open repo",
      href: "/repos/superpowers",
      repo_id: "superpowers",
      run_id: "analysis-superpowers"
    }
  ],
  repos: [
    {
      repo_id: "oh-my-codex",
      display_name: "Oh My Codex",
      local_path: "/repo/oh-my-codex",
      read_only: true,
      latest_analysis_run_id: "analysis-omx",
      latest_analysis_status: "succeeded",
      latest_analysis_at: "2026-05-14T00:00:00Z",
      freshness_label: "5m ago",
      operation_count: 16,
      complete_operation_count: 12,
      partial_operation_count: 4,
      incomplete_operation_count: 0,
      evidence_count: 13500,
      artifact_count: 8,
      readiness: [
        { key: "file_index", label: "Files", ready: true },
        { key: "operation_projection", label: "Operations", ready: true },
        { key: "document_chunks", label: "Search chunks", ready: true }
      ],
      latest_change: {
        label: "Add team skill routing",
        detail: "2 changed files · mostly skills",
        track_id: "skills",
        changed_at: "2026-05-13T00:00:00Z"
      },
      primary_href: "/repos/oh-my-codex"
    },
    {
      repo_id: "superpowers",
      display_name: "Superpowers",
      local_path: "/repo/superpowers",
      read_only: true,
      latest_analysis_run_id: "analysis-superpowers",
      latest_analysis_status: "succeeded",
      latest_analysis_at: "2026-05-14T00:00:00Z",
      freshness_label: "10m ago",
      operation_count: 0,
      complete_operation_count: 0,
      partial_operation_count: 0,
      incomplete_operation_count: 0,
      evidence_count: 1300,
      artifact_count: 3,
      readiness: [
        { key: "file_index", label: "Files", ready: true },
        { key: "operation_projection", label: "Operations", ready: false }
      ],
      latest_change: null,
      primary_href: "/repos/superpowers"
    }
  ],
  recent_activity: [
    {
      id: "run:comparison-1",
      kind: "comparison_report",
      status: "succeeded",
      label: "Compared Oh My Codex vs Superpowers",
      detail: "3 artifacts · 12s",
      target_label: "Oh My Codex vs Superpowers",
      href: "/reports/comparison-report",
      repo_ids: ["oh-my-codex", "superpowers"],
      run_id: "comparison-1",
      artifact_count: 3,
      duration_seconds: 12,
      updated_at: "2026-05-14T00:00:00Z"
    }
  ],
  diagnostics: { dependency_status: "warning" }
};
