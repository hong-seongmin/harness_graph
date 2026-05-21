import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AnalystBrief } from "@/components/domain/AnalystBrief";
import type { AnalystBriefResponse } from "@/lib/api";

describe("AnalystBrief", () => {
  it("renders control surfaces, workflow paths, capabilities, and evolution themes", () => {
    render(<AnalystBrief brief={briefFixture} />);

    expect(screen.getByText("1. Control Surfaces")).toBeInTheDocument();
    expect(screen.getByText("AGENTS.md")).toBeInTheDocument();
    expect(screen.getByText("2. Workflow Paths")).toBeInTheDocument();
    expect(screen.getAllByText("Review Workflow").length).toBeGreaterThan(0);
    expect(screen.getByText("3. Capability Clusters")).toBeInTheDocument();
    expect(screen.getAllByText("Review Skill").length).toBeGreaterThan(0);
    expect(screen.getByText("4. Evolution Themes")).toBeInTheDocument();
    expect(screen.getByText("Skill Surface Evolution")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Evidence/ }).length).toBeGreaterThan(0);
  });
});

const briefFixture: AnalystBriefResponse = {
  schema_version: 1,
  repo_id: "fixture-oh-my-codex",
  run_id: "run-1",
  title: "fixture-oh-my-codex analyst brief",
  overview: "Read control surfaces into workflow paths.",
  summary_cards: [
    { id: "control_surfaces", label: "Control Surfaces", value: 1, detail: "entry" },
    { id: "workflow_paths", label: "Workflow Paths", value: 1, detail: "paths" }
  ],
  evidence_coverage: { ratio: 1 },
  warnings: [],
  control_surfaces: [
    {
      id: "surface-1",
      type: "plugin_surface",
      label: "AGENTS.md",
      description: "Instruction surface",
      path: "AGENTS.md",
      line_start: 1,
      line_end: 8,
      evidence_id: "evidence-agents",
      commit_sha: null,
      snippet: "1: # AGENTS",
      metadata: {},
      reason: "Instruction surface.",
      related_item_ids: []
    }
  ],
  primary_capabilities: [
    {
      id: "skill-1",
      type: "skill",
      label: "Review Skill",
      description: "Review Skill",
      path: "skills/review/SKILL.md",
      line_start: 1,
      line_end: 12,
      evidence_id: "evidence-review-skill",
      commit_sha: null,
      snippet: "1: # Review Skill",
      metadata: {},
      reason: "Reusable capability.",
      related_item_ids: ["workflow-1"],
      capability_type: "skill",
      related_workflows: [
        {
          id: "workflow-1",
          type: "workflow",
          label: "Review Workflow",
          path: "skills/review/SKILL.md",
          line_start: 4,
          line_end: 12,
          evidence_id: "evidence-review-workflow"
        }
      ],
      related_commands: [],
      related_hooks: [],
      evidence_ids: ["evidence-review-skill", "evidence-review-workflow"]
    }
  ],
  workflow_sequences: [
    {
      id: "workflow-1",
      type: "workflow",
      label: "Review Workflow",
      description: "Review Workflow",
      path: "skills/review/SKILL.md",
      line_start: 4,
      line_end: 12,
      evidence_id: "evidence-review-workflow",
      commit_sha: null,
      snippet: "4: ## Review Workflow",
      metadata: {},
      reason: null,
      related_item_ids: [],
      summary: "1 ordered step extracted.",
      trigger: "Run review gate",
      phases: ["review_gate"],
      steps: [
        {
          id: "step-1",
          type: "workflow_step",
          label: "Run review gate",
          description: "Review gate",
          path: "skills/review/SKILL.md",
          line_start: 5,
          line_end: 6,
          evidence_id: "evidence-review-step",
          commit_sha: null,
          snippet: "5: 1. Run review gate",
          metadata: {},
          reason: null,
          related_item_ids: [],
          order: 1,
          step_kind: "review_gate",
          instruction: "Run review gate"
        }
      ],
      related_capabilities: [],
      evidence_ids: ["evidence-review-workflow", "evidence-review-step"]
    }
  ],
  evolution_themes: [
    {
      id: "skill_surface_evolution",
      label: "Skill Surface Evolution",
      summary: "1 git-backed signal.",
      event_count: 1,
      first_seen_commit: "abc123",
      latest_commit: "abc123",
      affected_paths: ["skills/review/SKILL.md"],
      evidence_refs: ["commit:abc123:skills/review/SKILL.md"],
      representative_events: [
        {
          id: "evolution-1",
          event_type: "skill_added",
          label: "Skill Added",
          summary: "add review skill",
          path: "skills/review/SKILL.md",
          commit_sha: "abc123",
          date: "2024-01-01T00:00:00+00:00",
          status: null,
          category: null,
          snippet: null
        }
      ]
    }
  ]
};
