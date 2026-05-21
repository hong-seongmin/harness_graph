import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ComparePage from "@/app/compare/page";

const apiMocks = vi.hoisted(() => ({
  listRepos: vi.fn(),
  listRunSummaries: vi.fn(),
  getDependencyHealth: vi.fn(),
  listReports: vi.fn(),
  getRun: vi.fn(),
  getRunEvents: vi.fn(),
  compare: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      listRepos: apiMocks.listRepos,
      listRunSummaries: apiMocks.listRunSummaries,
      getDependencyHealth: apiMocks.getDependencyHealth,
      listReports: apiMocks.listReports,
      getRun: apiMocks.getRun,
      getRunEvents: apiMocks.getRunEvents,
      compare: apiMocks.compare
    }
  };
});

vi.mock("@/lib/run-events", () => ({
  openRunEventSocket: () => ({ close: vi.fn() })
}));

describe("ComparePage", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    apiMocks.listRepos.mockReset();
    apiMocks.listRunSummaries.mockReset();
    apiMocks.getDependencyHealth.mockReset();
    apiMocks.listReports.mockReset();
    apiMocks.getRun.mockReset();
    apiMocks.getRunEvents.mockReset();
    apiMocks.compare.mockReset();
    apiMocks.listRepos.mockResolvedValue(repos);
    apiMocks.listRunSummaries.mockResolvedValue([]);
    apiMocks.getDependencyHealth.mockResolvedValue({
      status: "ok",
      dependencies: { worker: { status: "ok", detail: "Worker heartbeat 1s ago." } }
    });
    apiMocks.listReports.mockResolvedValue([reportItem]);
    apiMocks.getRun.mockResolvedValue(completedRun);
    apiMocks.getRunEvents.mockResolvedValue([]);
    apiMocks.compare.mockResolvedValue(queuedRun);
  });

  it("queues a comparison report and renders the completed report workspace", async () => {
    renderComparePage();

    const button = await screen.findByRole("button", { name: /generate comparison/i });

    await waitFor(() => expect(button).not.toBeDisabled());
    fireEvent.click(button);

    await waitFor(() =>
      expect(apiMocks.compare).toHaveBeenCalledWith({
        repo_ids: ["oh-my-codex", "superpowers"],
        title: "Harness comparison"
      })
    );
    expect(await screen.findByText("Comparison report ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate new comparison/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view existing comparison/i })).toHaveAttribute(
      "href",
      "/reports/report-1"
    );
    expect(screen.queryByText("Write token required")).not.toBeInTheDocument();
  });

  it("does not match a three-repo comparison report to a two-repo selection", async () => {
    apiMocks.listReports.mockResolvedValue([threeRepoReportItem, reportItem]);

    renderComparePage();

    expect(await screen.findByText("Comparison report ready")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open report page/i })).toHaveAttribute(
      "href",
      "/reports/report-1"
    );
  });

  it("shows an actionable dependency error when comparison generation fails", async () => {
    apiMocks.compare.mockRejectedValue(new Error("Report service unavailable."));
    renderComparePage();

    const button = await screen.findByRole("button", { name: /generate comparison/i });
    await waitFor(() => expect(button).not.toBeDisabled());
    fireEvent.click(button);

    expect(await screen.findByText("Comparison generation failed")).toBeInTheDocument();
    expect(screen.getByText(/Report service unavailable/i)).toBeInTheDocument();
  });
});

function renderComparePage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
        })
      }
    >
      <ComparePage />
    </QueryClientProvider>
  );
}

const repos = [
  {
    repo_id: "oh-my-codex",
    display_name: "Oh My Codex",
    local_path: "/repo/omx",
    upstream_url: null,
    read_only: true,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z"
  },
  {
    repo_id: "superpowers",
    display_name: "Superpowers",
    local_path: "/repo/superpowers",
    upstream_url: null,
    read_only: true,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z"
  }
];

const queuedRun = {
  run_id: "run-1",
  kind: "comparison_report",
  status: "queued",
  report_type: "comparison",
  repo_ids: ["oh-my-codex", "superpowers"],
  events_url: "/api/runs/run-1/events",
  websocket_url: "/ws/runs/run-1"
};

const completedRun = {
  run_id: "run-1",
  repo_id: null,
  kind: "comparison_report",
  status: "succeeded",
  metadata_json: { report_id: "report-1" },
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:01:00Z"
};

const reportItem = {
  report_id: "report-1",
  title: "Harness comparison",
  status: "ready",
  report_type: "comparison",
  repo_ids: ["oh-my-codex", "superpowers"],
  run_id: "run-1",
  artifact_id: "artifact-1",
  evidence_check_artifact_id: "artifact-2",
  created_at: "2026-01-01T00:01:00Z",
  updated_at: "2026-01-01T00:01:00Z"
};

const threeRepoReportItem = {
  ...reportItem,
  report_id: "report-3",
  repo_ids: ["oh-my-codex", "superpowers", "other-harness"],
  run_id: "run-3"
};
