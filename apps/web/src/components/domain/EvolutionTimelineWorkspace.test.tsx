import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EvolutionTimelineWorkspace } from "@/components/domain/EvolutionTimelineWorkspace";
import type { EvolutionLanesResponse } from "@/lib/api";

const apiMocks = vi.hoisted(() => ({
  getRepoEvolutionEvents: vi.fn(),
  getRepoEvolutionCommits: vi.fn(),
  getRepoEvolutionSnippet: vi.fn()
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      getRepoEvolutionEvents: apiMocks.getRepoEvolutionEvents,
      getRepoEvolutionCommits: apiMocks.getRepoEvolutionCommits,
      getRepoEvolutionSnippet: apiMocks.getRepoEvolutionSnippet
    }
  };
});

describe("EvolutionTimelineWorkspace", () => {
  beforeEach(() => {
    apiMocks.getRepoEvolutionEvents.mockResolvedValue({
      schema_version: 1,
      repo_id: "fixture",
      run_id: "run-1",
      page: 1,
      limit: 50,
      total: timelineFixture.events.length,
      events: timelineFixture.events,
      warnings: []
    });
    apiMocks.getRepoEvolutionCommits.mockResolvedValue({
      schema_version: 1,
      repo_id: "fixture",
      run_id: "run-1",
      page: 1,
      limit: 50,
      total: timelineFixture.commits.length,
      commits: timelineFixture.commits,
      warnings: []
    });
    apiMocks.getRepoEvolutionSnippet.mockResolvedValue({ snippet: null, warnings: [] });
  });

  it("renders track counts instead of a commit wall and opens selection-driven detail", async () => {
    renderWithQueryClient(<EvolutionTimelineWorkspace timeline={timelineFixture} />);

    expect(screen.getByText("Evolution tracks")).toBeInTheDocument();
    expect(screen.getByText("Skills")).toBeInTheDocument();
    expect(screen.getByText("Hooks")).toBeInTheDocument();
    expect(screen.getByText("Time-aligned stages")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument();
    expect(screen.queryByText("Add review skill")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Skills 2 changes in 2026-05-01/i }));

    expect(screen.getByText("Skills in 2026-05-01")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("Review operation").length).toBeGreaterThan(0));
    expect(screen.getByText("review runtime")).toBeInTheDocument();
    expect(screen.getByText(/commit:abc123456789/)).toBeInTheDocument();
    expect(screen.getByText("(2 evidence)")).toBeInTheDocument();
    expect(
      screen.getByText("Full graph reconstruction requires exact historical diff")
    ).toBeDisabled();
    expect(screen.queryByText(/exact path/i)).not.toBeInTheDocument();
  });

  it("keeps raw commits collapsed until explicitly opened", async () => {
    renderWithQueryClient(<EvolutionTimelineWorkspace timeline={timelineFixture} />);

    expect(screen.queryByText("Add review skill")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("Raw commits"));
    await waitFor(() => expect(screen.getByText("Add review skill")).toBeInTheDocument());
  });
});

function renderWithQueryClient(children: ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
        })
      }
    >
      {children}
    </QueryClientProvider>
  );
}

const timelineFixture: EvolutionLanesResponse = {
  schema_version: 1,
  repo_id: "fixture",
  run_id: "run-1",
  granularity: "day",
  time_range: { start: "2026-05-01T00:00:00+00:00", end: "2026-05-01T00:00:00+00:00" },
  coverage: {
    source: "live_git",
    artifact_used: false,
    artifact_reason: "missing coverage metadata",
    analyzed_commit_count: 2,
    total_commit_count: 2,
    history_truncated: false,
    history_limit: null,
    oldest_commit: "abc123456789",
    newest_commit: "def123456789"
  },
  warnings: [],
  tracks: [
    {
      id: "skills",
      label: "Skills",
      description: "Skill changes",
      count: 2,
      event_ids: ["event-skill-added", "event-skill-modified"],
      buckets: [
        {
          id: "2026-05-01",
          label: "2026-05-01",
          start_date: "2026-05-01",
          end_date: "2026-05-01",
          count: 2,
          magnitude: 2,
          commit_count: 2,
          event_ids: ["event-skill-added", "event-skill-modified"],
          sample_event_ids: ["event-skill-added", "event-skill-modified"],
          sample_subjects: ["Add review skill", "Tune review skill"],
          dominant_event_type: "skill_added"
        }
      ]
    },
    {
      id: "hooks",
      label: "Hooks",
      description: "Hook changes",
      count: 0,
      event_ids: [],
      buckets: []
    },
    {
      id: "commands",
      label: "Commands",
      description: "Command changes",
      count: 0,
      event_ids: [],
      buckets: []
    },
    {
      id: "workflows",
      label: "Workflows",
      description: "Workflow changes",
      count: 0,
      event_ids: [],
      buckets: []
    },
    {
      id: "plugin_surfaces",
      label: "Plugin Surfaces",
      description: "Plugin changes",
      count: 0,
      event_ids: [],
      buckets: []
    },
    {
      id: "docs_policy",
      label: "Docs / Policy",
      description: "Docs changes",
      count: 0,
      event_ids: [],
      buckets: []
    }
  ],
  stages: [
    {
      id: "skill_expansion",
      label: "Skill Expansion",
      summary: "Skill and command surface changes.",
      event_count: 2,
      theme_count: 1,
      track_counts: { skills: 2 },
      start_date: "2026-05-01T00:00:00+00:00",
      end_date: "2026-05-01T00:00:00+00:00",
      affected_paths: ["skills/review/SKILL.md"],
      representative_event_ids: ["event-skill-added"],
      evidence_refs: [
        "commit:abc123:skills/review/SKILL.md",
        "commit:abc123:skills/review/SKILL.md"
      ]
    }
  ],
  commits: [
    {
      commit_sha: "abc123456789",
      date: "2026-05-01T00:00:00+00:00",
      subject: "Add review skill",
      event_count: 2,
      track_counts: { skills: 2 },
      event_ids: ["event-skill-added", "event-skill-modified"]
    }
  ],
  events: [
    {
      id: "event-skill-added",
      track_id: "skills",
      track_label: "Skills",
      stage_id: "skill_expansion",
      event_type: "skill_added",
      label: "Skill Added",
      summary: "Add review skill",
      path: "skills/review/SKILL.md",
      commit_sha: "abc123456789",
      date: "2026-05-01T00:00:00+00:00",
      status: "A",
      category: "skills",
      snippet: "1: ---\n2: name: review",
      evidence_refs: [
        "commit:abc123456789:skills/review/SKILL.md",
        "commit:abc123456789:skills/review/SKILL.md",
        "evidence-runtime"
      ],
      impact: {
        affected_operations: [
          {
            id: "operation-review",
            label: "Review operation",
            summary: "Review command enters review runtime.",
            completeness: "complete",
            confidence: 0.9
          }
        ],
        changed_entities: [
          {
            id: "runtime-review",
            type: "RuntimeOperation",
            label: "review runtime",
            path: "skills/review/SKILL.md",
            line_start: 8,
            line_end: 8,
            evidence_ids: ["evidence-runtime"],
            operation_id: "operation-review",
            operation_label: "Review operation"
          }
        ],
        introduced_relations: [
          {
            id: "edge-runtime",
            operation_id: "operation-review",
            operation_label: "Review operation",
            source: "runtime-review",
            target: "agent-review",
            source_label: "review runtime",
            target_label: "Review agent",
            type: "SPAWNS",
            verb: "spawns",
            path: "skills/review/SKILL.md",
            line_start: 8,
            line_end: 8,
            evidence_ids: ["evidence-runtime"],
            confidence: 0.9
          }
        ],
        affected_relations: [],
        removed_relations: []
      }
    },
    {
      id: "event-skill-modified",
      track_id: "skills",
      track_label: "Skills",
      stage_id: "skill_expansion",
      event_type: "skill_modified",
      label: "Skill Modified",
      summary: "Tune review skill",
      path: "skills/review/SKILL.md",
      commit_sha: "def123456789",
      date: "2026-05-01T01:00:00+00:00",
      status: "M",
      category: "skills",
      snippet: null,
      evidence_refs: ["commit:def123456789:skills/review/SKILL.md"],
      impact: {
        affected_operations: [],
        changed_entities: [],
        introduced_relations: [],
        affected_relations: [],
        removed_relations: []
      }
    }
  ]
};
