import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { LaneFlowCanvas } from "@/components/domain/LaneFlowCanvas";
import type { OperationProjectionResponse } from "@/lib/api";

const fitViewMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getEvidence: vi.fn(async (evidenceId: string) => ({
        evidence_id: evidenceId,
        repo_id: "fixture",
        artifact_id: null,
        source_path: "skills/review/SKILL.md",
        path: "skills/review/SKILL.md",
        start_line: 1,
        end_line: 8,
        line_start: 1,
        line_end: 8,
        commit_hash: "abc123",
        evidence_kind: "source",
        metadata_json: {},
        created_at: "2026-01-01T00:00:00Z",
        snippet: "# Review gate\nActivates the review workflow."
      }))
    }
  };
});

vi.mock("@xyflow/react", () => ({
  applyNodeChanges: (_changes: unknown, nodes: Array<{ id: string; data: { label: string } }>) =>
    nodes,
  ReactFlow: ({
    nodes,
    edges,
    onNodeClick,
    onEdgeClick,
    onNodesChange,
    onInit,
    nodesDraggable,
    children
  }: {
    nodes: Array<{ id: string; data: { label: string } }>;
    edges: Array<{ id: string; label?: string; data?: { label: string } }>;
    onNodeClick?: (event: unknown, node: { id: string; data: Record<string, unknown> }) => void;
    onEdgeClick?: (event: unknown, edge: { id: string; data?: Record<string, unknown> }) => void;
    onNodesChange?: (changes: unknown[]) => void;
    onInit?: (instance: { fitView: typeof fitViewMock }) => void;
    nodesDraggable?: boolean;
    children: ReactNode;
  }) => {
    onInit?.({ fitView: fitViewMock });
    return (
      <div
        data-testid="react-flow"
        data-nodes-draggable={String(nodesDraggable)}
        data-has-node-change={String(Boolean(onNodesChange))}
      >
        {nodes.map((node) => (
          <button key={node.id} type="button" onClick={() => onNodeClick?.({}, node)}>
            {node.data.label}
          </button>
        ))}
        {edges.map((edge) => (
          <button key={edge.id} type="button" onClick={() => onEdgeClick?.({}, edge)}>
            {edge.label ?? edge.data?.label}
          </button>
        ))}
        {children}
      </div>
    );
  },
  Background: () => null,
  Controls: () => <div>Controls</div>,
  Handle: () => null,
  MiniMap: () => null,
  Panel: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  MarkerType: { ArrowClosed: "arrowclosed" },
  Position: { Left: "left", Right: "right" }
}));

vi.mock("elkjs/lib/elk.bundled.js", () => ({
  default: class MockELK {
    async layout(graph: {
      children?: Array<{ id: string }>;
      edges?: unknown[];
    }): Promise<{ children?: Array<{ id: string; x: number; y: number }>; edges?: unknown[] }> {
      return {
        ...graph,
        children: graph.children?.map((child, index) => ({
          ...child,
          x: index * 320,
          y: index * 128
        }))
      };
    }
  }
}));

describe("LaneFlowCanvas", () => {
  it("renders semantic operation flow lanes and opens evidence details", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LaneFlowCanvas operationProjection={operationProjectionFixture} />
      </QueryClientProvider>
    );

    expect(await screen.findByTestId("react-flow")).toBeInTheDocument();
    expect(screen.getByTestId("react-flow")).toHaveAttribute("data-nodes-draggable", "true");
    expect(screen.getByTestId("react-flow")).toHaveAttribute("data-has-node-change", "true");
    const operationSelect = screen.getByLabelText("Select operation") as HTMLSelectElement;
    expect(Array.from(operationSelect.options).map((option) => option.text)).toEqual([
      "Review operation"
    ]);
    expect(operationSelect.options[0].text).not.toMatch(/ENTRY|CAP|RUN|AGENT|STATE/);
    expect(screen.getByRole("button", { name: "/review" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "review skill" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "activates" })).toBeInTheDocument();
    expect(screen.queryByText(/Read left to right/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /How to read this operation flow/i }));
    expect(screen.getByText(/Read left to right/)).toBeInTheDocument();
    expect(screen.getByText(/Showing rank 1 of 1/)).toBeInTheDocument();
    expect(screen.getByText("Operation insight")).toBeInTheDocument();
    expect(screen.getByText(/mostly linear review flow/)).toBeInTheDocument();
    expect(screen.getByText("Confidence details")).toBeInTheDocument();
    expect(screen.getByText("Related operations")).toBeInTheDocument();
    expect(screen.queryByText("mentions")).not.toBeInTheDocument();
    expect(screen.getByText(/Drag nodes/)).toBeInTheDocument();
    expect(fitViewMock).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "/review" }));
    expect(screen.getByRole("heading", { name: "/review" })).toBeInTheDocument();
    expect(screen.getByText("What this is")).toBeInTheDocument();
    expect(screen.getByText("Role in this operation")).toBeInTheDocument();
    expect(await screen.findAllByText("skills/review/SKILL.md:1-8")).not.toHaveLength(0);
    expect(screen.getAllByText(/Review gate/)).not.toHaveLength(0);
    expect(screen.getAllByText(/Activates the review workflow/)).not.toHaveLength(0);
  });

  it("renders legacy operation projection groups without target summaries", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LaneFlowCanvas operationProjection={legacyOperationProjectionFixture} />
      </QueryClientProvider>
    );

    expect(await screen.findByTestId("react-flow")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "review skill" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "delegation bundle x2" })).not.toHaveLength(0);
  });

  it("renders recursive operation groups with inspector context", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LaneFlowCanvas operationProjection={recursiveOperationProjectionFixture} />
      </QueryClientProvider>
    );

    expect(await screen.findByTestId("react-flow")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "recursive group x2" })).toBeInTheDocument();
    expect(screen.getByText(/Recursive call group detected/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "recursive group x2" }));
    expect(screen.getByRole("heading", { name: "recursive group x2" })).toBeInTheDocument();
    expect(screen.getByText(/recursive or cyclic agent behavior/)).toBeInTheDocument();
    expect(screen.getByText(/Recursive relation grouped away/)).toBeInTheDocument();
  });
});

const operationProjectionFixture: OperationProjectionResponse = {
  schema_version: 1,
  policy_version: "operation-projection.v2",
  repo_id: "fixture",
  run_id: "run-1",
  commit_sha: "abc123",
  source: "test",
  summary: {},
  operations: [
    {
      id: "operation-review",
      label: "Review operation",
      summary: "A command activates a skill.",
      completeness: "partial",
      confidence: 0.9,
      rank: 1,
      stage_counts: { trigger: 1, capability: 1 },
      nodes: [
        operationNode("command-review", "Command", "/review", "trigger", "Trigger"),
        operationNode("skill-review", "Skill", "review skill", "capability", "Capability")
      ],
      edges: [
        {
          id: "trace-activates",
          source: "command-review",
          target: "skill-review",
          source_label: "/review",
          target_label: "review skill",
          source_stage: "trigger",
          target_stage: "capability",
          type: "ACTIVATES",
          label: "activates",
          path: "README.md",
          line_start: 1,
          line_end: 4,
          evidence_ids: ["evidence-activates"],
          confidence: 0.9,
          detector_id: "fixture",
          display_role: "primary",
          metadata: {}
        }
      ],
      groups: [],
      supporting_relations: [],
      evidence_ids: ["evidence-activates"],
      warnings: [],
      analyst_questions: [],
      projection_quality: {},
      confidence_breakdown: {
        score: 0.9,
        method: "operation_index_trace_relation_confidence",
        visible_edge_count: 1,
        visible_edge_average: 0.9,
        completeness: "partial",
        complete_when: "entry and capability are present",
        lanes: [
          {
            id: "entry",
            label: "Entry surface",
            status: "detected",
            count: 1,
            detail: "command, hook, or plugin surface"
          },
          {
            id: "capability",
            label: "Capability",
            status: "detected",
            count: 1,
            detail: "skill, workflow, or workflow step"
          }
        ],
        low_confidence_edges: [],
        notes: ["Confidence is inherited from the operation index."]
      },
      interpretation: {
        shape: "linear",
        summary: "Review operation is a mostly linear review flow for this fixture.",
        method: "deterministic_stage_relation_counts",
        signals: [
          {
            id: "state_rank",
            label: "state access rank",
            value: "#1 of 1",
            detail: "0 state signal(s)"
          }
        ],
        metrics: {}
      },
      related_operations: [
        {
          operation_id: "operation-team",
          label: "Team operation",
          shared_count: 1,
          relation_types: ["shared_capability"],
          shared_items: [
            {
              id: "skill-review",
              label: "review skill",
              stage: "capability",
              relation_type: "shared_capability"
            }
          ],
          summary: "Shares capability node(s) with Team operation."
        }
      ]
    }
  ],
  quality: {},
  warnings: []
};

const legacyOperationProjectionFixture = {
  schema_version: 1,
  repo_id: "fixture",
  run_id: "run-1",
  commit_sha: "abc123",
  summary: {},
  operations: [
    {
      id: "operation-review-legacy",
      label: "Review operation",
      summary: "A skill delegates review work.",
      completeness: "partial",
      confidence: 0.9,
      rank: 1,
      stage_counts: { capability: 1, delegation: 2 },
      nodes: [operationNode("skill-review", "Skill", "review skill", "capability", "Capability")],
      edges: [],
      groups: [
        {
          id: "group-review-delegation",
          source: "skill-review",
          target_stage: "delegation",
          type: "DISPATCHES",
          label: "delegation bundle x2",
          source_label: "review skill",
          target_stage_label: "Delegation",
          count: 2,
          target_labels: ["Spec Reviewer", "Quality Reviewer"],
          evidence_ids: ["evidence-activates"],
          confidence: 0.9,
          relations: [],
          display_role: "fanout"
        }
      ],
      supporting_relations: [],
      evidence_ids: ["evidence-activates"],
      warnings: [],
      analyst_questions: []
    }
  ],
  quality: {},
  warnings: []
} as unknown as OperationProjectionResponse;

const recursiveOperationProjectionFixture: OperationProjectionResponse = {
  schema_version: 1,
  policy_version: "operation-projection.v2",
  repo_id: "fixture",
  run_id: "run-1",
  commit_sha: "abc123",
  source: "test",
  summary: {},
  operations: [
    {
      id: "operation-recursive",
      label: "Recursive operation",
      summary: "A runtime reaches a recursive group.",
      completeness: "complete",
      confidence: 0.9,
      rank: 1,
      stage_counts: { trigger: 1, capability: 1, runtime: 1, delegation: 1 },
      nodes: [
        operationNode("command-run", "Command", "/run", "trigger", "Trigger"),
        operationNode("skill-run", "Skill", "run skill", "capability", "Capability"),
        operationNode("runtime-run", "RuntimeOperation", "run runtime", "runtime", "Runtime")
      ],
      edges: [
        {
          id: "trace-activates",
          source: "command-run",
          target: "skill-run",
          source_label: "/run",
          target_label: "run skill",
          source_stage: "trigger",
          target_stage: "capability",
          type: "ACTIVATES",
          label: "activates",
          path: "README.md",
          line_start: 1,
          line_end: 4,
          evidence_ids: ["evidence-activates"],
          confidence: 0.9,
          detector_id: "fixture",
          display_role: "primary",
          metadata: {}
        },
        {
          id: "trace-recursive-entry",
          source: "runtime-run",
          target: "recursive-group",
          source_label: "run runtime",
          target_label: "recursive group x2",
          source_stage: "runtime",
          target_stage: "delegation",
          type: "SPAWNS",
          label: "spawns",
          path: "README.md",
          line_start: 5,
          line_end: 5,
          evidence_ids: ["evidence-spawns"],
          confidence: 0.9,
          detector_id: "fixture",
          display_role: "recursive_group",
          metadata: {}
        }
      ],
      groups: [],
      recursive_groups: [
        {
          id: "recursive-group",
          label: "recursive group x2",
          stage: "delegation",
          stage_label: "Delegation",
          count: 2,
          member_ids: ["agent-a", "skill-b"],
          member_labels: ["Agent A", "Skill B"],
          member_summaries: [
            {
              id: "agent-a",
              type: "AgentRole",
              label: "Agent A",
              path: "skills/run/agent.md",
              line_start: 1,
              line_end: 2,
              evidence_ids: ["evidence-agent"]
            },
            {
              id: "skill-b",
              type: "Skill",
              label: "Skill B",
              path: "skills/b/SKILL.md",
              line_start: 1,
              line_end: 8,
              evidence_ids: ["evidence-skill"]
            }
          ],
          relations: [
            {
              id: "recursive-relation",
              source: "agent-a",
              target: "skill-b",
              source_label: "Agent A",
              target_label: "Skill B",
              source_stage: "delegation",
              target_stage: "capability",
              type: "INVOKES_SKILL",
              label: "invokes skill",
              path: "skills/run/agent.md",
              line_start: 2,
              line_end: 2,
              evidence_ids: ["evidence-recursive"],
              confidence: 0.86,
              detector_id: "fixture",
              display_role: "supporting",
              metadata: {}
            }
          ],
          evidence_ids: ["evidence-recursive"],
          confidence: 0.86,
          display_role: "recursive_group"
        }
      ],
      supporting_relations: [],
      evidence_ids: ["evidence-activates", "evidence-recursive"],
      warnings: [
        "Recursive call group detected. The canvas shows the dominant path with recursive edges grouped."
      ],
      analyst_questions: [],
      projection_quality: {}
    }
  ],
  quality: {},
  warnings: []
};

function operationNode(id: string, type: string, label: string, stage: string, stageLabel: string) {
  return {
    id,
    type,
    label,
    stage,
    stage_label: stageLabel,
    path: "README.md",
    line_start: 1,
    line_end: 1,
    evidence_ids: ["evidence-activates"],
    confidence: 0.9,
    commit_sha: "abc123",
    metadata: {}
  };
}
