import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { OperationWorkspace } from "@/components/domain/OperationWorkspace";
import type { OperationProjectionResponse } from "@/lib/api";

const routerReplace = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => "/repos/oh-my-codex",
  useRouter: () => ({ replace: routerReplace }),
  useSearchParams: () => new URLSearchParams()
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    apiClient: {
      ...actual.apiClient,
      getEvidence: vi.fn(async (evidenceId: string) => ({
        evidence_id: evidenceId,
        repo_id: "oh-my-codex",
        artifact_id: null,
        source_path: "plugins/oh-my-codex/skills/team/SKILL.md",
        path: "plugins/oh-my-codex/skills/team/SKILL.md",
        start_line: 8,
        end_line: 8,
        line_start: 8,
        line_end: 8,
        commit_hash: "abc123",
        evidence_kind: "source",
        metadata_json: {},
        created_at: "2026-01-01T00:00:00Z",
        snippet: "$team activates Team"
      }))
    }
  };
});

vi.mock("@xyflow/react", () => ({
  applyNodeChanges: (_changes: unknown, nodes: Array<{ id: string }>) => nodes,
  ReactFlow: ({
    nodes,
    edges,
    onNodeClick,
    onEdgeClick,
    onNodesChange,
    onPaneClick,
    nodesDraggable,
    children
  }: {
    nodes: Array<{ id: string; data: { label: string } }>;
    edges: Array<{ id: string; label?: string; data?: { label: string } }>;
    onNodeClick?: (event: unknown, node: { id: string; data: Record<string, unknown> }) => void;
    onEdgeClick?: (event: unknown, edge: { id: string; data?: Record<string, unknown> }) => void;
    onNodesChange?: (changes: unknown[]) => void;
    onPaneClick?: () => void;
    nodesDraggable?: boolean;
    children: ReactNode;
  }) => (
    <div
      data-testid="react-flow"
      data-nodes-draggable={String(nodesDraggable)}
      data-has-node-change={String(Boolean(onNodesChange))}
    >
      <button type="button" onClick={onPaneClick}>
        canvas background
      </button>
      {nodes.map((node) => (
        <button key={node.id} type="button" onClick={() => onNodeClick?.({}, node)}>
          {node.data.label}
        </button>
      ))}
      <svg aria-label="flow edges">
        {edges.map((edge) => (
          <path key={edge.id} className="react-flow__edge-path" />
        ))}
      </svg>
      {edges.map((edge) => (
        <button key={edge.id} type="button" onClick={() => onEdgeClick?.({}, edge)}>
          {edge.label ?? edge.data?.label}
        </button>
      ))}
      {children}
    </div>
  ),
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
          y: index * 96
        }))
      };
    }
  }
}));

describe("OperationWorkspace", () => {
  it("renders one operation workspace without dossier, trace, appendix, or duplicate evidence ids", async () => {
    const queryClient = new QueryClient();
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <OperationWorkspace repoId="oh-my-codex" operationProjection={operationProjectionFixture} />
      </QueryClientProvider>
    );

    expect(screen.getByRole("button", { name: /Team operation/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Hud operation/i })).toBeInTheDocument();
    expect(screen.queryByText(/Operation Dossier/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Evidence Trace/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Evidence appendix/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Selection Evidence Panel/i)).not.toBeInTheDocument();
    expect(screen.getByText("Operation summary")).toBeInTheDocument();
    expect(screen.queryByText("4 edges")).not.toBeInTheDocument();
    expect(screen.queryByText("1 evidence")).not.toBeInTheDocument();
    expect(screen.getByText(/Entry 1 .*Capability 1 .*Runtime 1/i)).toBeInTheDocument();

    await screen.findByTestId("react-flow");
    expect(screen.getByRole("button", { name: "activates" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "mentions" })).not.toBeInTheDocument();
    expect(container.querySelectorAll(".react-flow__edge-path").length).toBe(4);

    fireEvent.click(screen.getByRole("button", { name: "$team" }));

    expect(await screen.findByText("Evidence inspector")).toBeInTheDocument();
    const nodeInspector = screen.getByText("Evidence inspector").closest("aside");
    expect(nodeInspector).not.toBeNull();
    expect(within(nodeInspector as HTMLElement).getByText("Selected refs")).toBeInTheDocument();
    expect(within(nodeInspector as HTMLElement).queryByText("Confidence")).not.toBeInTheDocument();
    expect(
      within(nodeInspector as HTMLElement).queryByText("Relation confidence")
    ).not.toBeInTheDocument();
    const sourceLocations = await screen.findAllByText((content) =>
      content.includes("plugins/oh-my-codex/skills/team/SKILL.md:8")
    );
    expect(sourceLocations.length).toBeGreaterThan(0);
    await waitFor(() => {
      const visibleOccurrences = container.textContent?.match(/evidence-team/g)?.length ?? 0;
      expect(visibleOccurrences).toBeLessThanOrEqual(1);
    });

    fireEvent.click(screen.getByRole("button", { name: "activates" }));
    const edgeInspector = screen.getByText("Evidence inspector").closest("aside");
    expect(edgeInspector).not.toBeNull();
    expect(
      within(edgeInspector as HTMLElement).getByText("Relation confidence")
    ).toBeInTheDocument();
    expect(within(edgeInspector as HTMLElement).getByText("Selected refs")).toBeInTheDocument();
  });
});

const operationProjectionFixture: OperationProjectionResponse = {
  schema_version: 1,
  policy_version: "operation-projection.v2",
  repo_id: "oh-my-codex",
  run_id: "run-1",
  commit_sha: "abc123",
  source: "test",
  summary: {},
  quality: {},
  warnings: [],
  operations: [
    {
      id: "team-operation",
      label: "Team operation",
      summary: "Team command enters the Team skill and runtime.",
      completeness: "complete",
      confidence: 0.92,
      rank: 10,
      stage_counts: { trigger: 1, capability: 1, runtime: 1, delegation: 1, state: 1 },
      nodes: [
        node("cmd-team", "Command", "$team", "trigger", "Trigger"),
        node("skill-team", "Skill", "Team", "capability", "Capability"),
        node("runtime-team", "RuntimeOperation", "team runtime", "runtime", "Runtime"),
        node("agent-worker", "AgentRole", "Worker", "delegation", "Delegation"),
        node("state-team", "StateStore", ".omx/state/team", "state", "State")
      ],
      edges: [
        edge("edge-1", "cmd-team", "skill-team", "ACTIVATES", "activates"),
        edge("edge-2", "skill-team", "runtime-team", "IMPLEMENTS", "implements"),
        edge("edge-3", "runtime-team", "agent-worker", "SPAWNS", "spawns"),
        edge("edge-4", "runtime-team", "state-team", "WRITES_STATE", "writes state"),
        edge("edge-noise", "cmd-team", "state-team", "MENTIONS", "mentions")
      ],
      groups: [],
      supporting_relations: [],
      evidence_ids: ["evidence-team"],
      warnings: [],
      analyst_questions: [],
      projection_quality: {}
    },
    {
      id: "hud-operation",
      label: "Hud operation",
      summary: "Hud command enters status display behavior.",
      completeness: "partial",
      confidence: 0.74,
      rank: 3,
      stage_counts: { trigger: 1, capability: 1 },
      nodes: [
        node("cmd-hud", "Command", "$hud", "trigger", "Trigger"),
        node("skill-hud", "Skill", "Hud", "capability", "Capability")
      ],
      edges: [edge("edge-hud", "cmd-hud", "skill-hud", "ACTIVATES", "activates")],
      groups: [],
      supporting_relations: [],
      evidence_ids: ["evidence-hud"],
      warnings: [],
      analyst_questions: [],
      projection_quality: {}
    }
  ]
};

function node(id: string, type: string, label: string, stage: string, stageLabel: string) {
  return {
    id,
    type,
    label,
    stage,
    stage_label: stageLabel,
    path: "plugins/oh-my-codex/skills/team/SKILL.md",
    line_start: 8,
    line_end: 8,
    evidence_ids: ["evidence-team"],
    confidence: 0.9,
    commit_sha: "abc123",
    metadata: {}
  };
}

function edge(id: string, source: string, target: string, type: string, label: string) {
  return {
    id,
    source,
    target,
    type,
    label,
    source_label: source,
    target_label: target,
    source_stage: "trigger",
    target_stage: "capability",
    path: "plugins/oh-my-codex/skills/team/SKILL.md",
    line_start: 8,
    line_end: 8,
    evidence_ids: ["evidence-team"],
    confidence: 0.9,
    detector_id: "test",
    display_role: "primary",
    metadata: {}
  };
}
