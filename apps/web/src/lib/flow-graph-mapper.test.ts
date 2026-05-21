import { describe, expect, it, vi } from "vitest";

import type { OperationMapResponse } from "@/lib/api";
import {
  isSemanticOperationEdge,
  mapOperationToFocusedFlow,
  mapOperationMapToFlow,
  SEMANTIC_OPERATION_EDGES,
  isSemanticTraceEdge
} from "@/lib/flow-graph-mapper";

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

describe("flow graph mapper", () => {
  it("keeps only semantic operation edges and enriches nodes with evidence", async () => {
    const result = await mapOperationMapToFlow(operationMapFixture);

    expect(result.edges.map((edge) => edge.data?.edgeType)).toEqual([
      "ACTIVATES",
      "LAUNCHES",
      "SPAWNS",
      "READS_STATE",
      "WRITES_STATE"
    ]);
    expect(result.edges.some((edge) => String(edge.data?.edgeType) === "MENTIONS")).toBe(false);
    expect(result.edges).toHaveLength(5);
    expect(result.nodes.map((node) => node.data.lane)).toEqual([
      "entry",
      "capability",
      "runtime",
      "agent",
      "state"
    ]);

    const skillNode = result.nodes.find((node) => node.id === "skill-review");
    expect(skillNode?.data.evidenceIds).toContain("evidence-skill-review");
    expect(skillNode?.data.evidenceIds).toContain("evidence-activates");
    expect(skillNode?.data.confidence).toBe(0.9);
    expect(skillNode?.data.incomingCount).toBe(1);
    expect(skillNode?.data.outgoingCount).toBe(1);
    expect(skillNode?.position).toEqual({ x: 320, y: 128 });
  });

  it("classifies operation edge types explicitly", () => {
    expect(isSemanticOperationEdge({ ...edgeBase, type: "LAUNCHES" })).toBe(true);
    expect(isSemanticOperationEdge({ ...edgeBase, type: "DISPATCHES" })).toBe(true);
    expect(isSemanticOperationEdge({ ...edgeBase, type: "MENTIONS" })).toBe(false);
    expect(SEMANTIC_OPERATION_EDGES).not.toContain("MENTIONS");
    expect(SEMANTIC_OPERATION_EDGES).not.toContain("SUPPORTED_BY");
  });

  it("maps one operation into a focused flow and keeps Superpowers dispatch relations", async () => {
    const operation = {
      ...operationMapFixture.operations[0],
      trace_edges: [
        traceEdge("trace-activates", "command-review", "skill-review", "ACTIVATES"),
        traceEdge("trace-dispatches", "skill-review", "agent-reviewer", "DISPATCHES"),
        traceEdge("trace-prompt", "agent-reviewer", "prompt-reviewer", "USES_PROMPT_TEMPLATE"),
        traceEdge("trace-noise", "skill-review", "concept-noise", "MENTIONS"),
        traceEdge("trace-support", "skill-review", "evidence-node", "SUPPORTED_BY")
      ]
    };

    const result = await mapOperationToFocusedFlow(operation);

    expect(result.edges.map((edge) => edge.data?.edgeType)).toEqual([
      "ACTIVATES",
      "DISPATCHES",
      "USES_PROMPT_TEMPLATE"
    ]);
    expect(result.nodes.map((node) => node.id)).toContain("agent-reviewer");
    expect(result.nodes.map((node) => node.id)).toContain("prompt-reviewer");
    expect(result.nodes.some((node) => node.id === "concept-noise")).toBe(false);

    const dispatchEdge = result.edges.find((edge) => edge.data?.edgeType === "DISPATCHES");
    expect(dispatchEdge?.data?.sourceLabel).toBe("review");
    expect(dispatchEdge?.data?.targetLabel).toBe("reviewer");
    expect(isSemanticTraceEdge(operation.trace_edges[1])).toBe(true);
  });

  it("normalizes single-entry shortcuts into a readable causal spine", async () => {
    const operation = workerOperationFixture();

    const result = await mapOperationToFocusedFlow(operation);

    expect(
      result.edges.some(
        (edge) => edge.source === "command-workers" && edge.target === "runtime-worker"
      )
    ).toBe(false);
    expect(
      result.edges.some(
        (edge) => edge.source === "command-workers" && edge.target === "skill-worker"
      )
    ).toBe(true);
    expect(
      result.edges.some(
        (edge) => edge.source === "skill-worker" && edge.target === "runtime-worker"
      )
    ).toBe(true);
    expect(result.nodes.some((node) => node.id.includes(":hub:runtime-worker:SPAWNS:agent"))).toBe(
      true
    );

    const commandNode = result.nodes.find((node) => node.id === "command-workers");
    expect(commandNode?.data.supportingRelations).toHaveLength(1);
    expect(commandNode?.data.supportingRelations[0]?.sourceLabel).toBe("/workers");
    expect(commandNode?.data.supportingRelations[0]?.targetLabel).toBe("worker runtime");

    const hubEdge = result.edges.find((edge) => edge.target.includes(":hub:runtime-worker"));
    expect(hubEdge?.label).toBeUndefined();
    expect(hubEdge?.sourceHandle).toBe("spawn-out");
  });
});

const edgeBase = {
  id: "edge-base",
  source: "command-review",
  target: "skill-review",
  type: "ACTIVATES",
  label: "activates",
  path: "README.md",
  line_start: 1,
  line_end: 1,
  evidence_id: "evidence-base",
  commit_sha: null,
  detector_id: "fixture",
  confidence: 0.75,
  display_default: true,
  metadata: {}
};

const operationMapFixture: OperationMapResponse = {
  schema_version: 1,
  repo_id: "fixture",
  run_id: "run-1",
  commit_sha: "abc123",
  summary: {},
  nodes: [
    {
      id: "command-review",
      type: "Command",
      label: "/review",
      path: "README.md",
      line_start: 1,
      line_end: 4,
      evidence_id: "evidence-command-review",
      commit_sha: "abc123",
      metadata: {}
    },
    {
      id: "skill-review",
      type: "Skill",
      label: "review",
      path: "skills/review/SKILL.md",
      line_start: 1,
      line_end: 20,
      evidence_id: "evidence-skill-review",
      commit_sha: "abc123",
      metadata: {}
    },
    {
      id: "runtime-review",
      type: "RuntimeOperation",
      label: "skill runner",
      path: "src/runtime.ts",
      line_start: 10,
      line_end: 30,
      evidence_id: "evidence-runtime",
      commit_sha: "abc123",
      metadata: {}
    },
    {
      id: "agent-reviewer",
      type: "AgentRole",
      label: "reviewer",
      path: "AGENTS.md",
      line_start: 5,
      line_end: 8,
      evidence_id: "evidence-agent",
      commit_sha: "abc123",
      metadata: {}
    },
    {
      id: "state-artifact",
      type: "StateStore",
      label: "artifact store",
      path: "AGENTS.md",
      line_start: 20,
      line_end: 22,
      evidence_id: "evidence-state",
      commit_sha: "abc123",
      metadata: {}
    },
    {
      id: "concept-noise",
      type: "Concept",
      label: "noise",
      path: "README.md",
      line_start: 40,
      line_end: 44,
      evidence_id: "evidence-noise",
      commit_sha: "abc123",
      metadata: {}
    }
  ],
  edges: [
    {
      ...edgeBase,
      id: "edge-activates",
      source: "command-review",
      target: "skill-review",
      type: "ACTIVATES",
      evidence_id: "evidence-activates",
      confidence: 0.9
    },
    {
      ...edgeBase,
      id: "edge-launches",
      source: "skill-review",
      target: "runtime-review",
      type: "LAUNCHES",
      evidence_id: "evidence-launches",
      confidence: 0.82
    },
    {
      ...edgeBase,
      id: "edge-spawns",
      source: "runtime-review",
      target: "agent-reviewer",
      type: "SPAWNS",
      evidence_id: "evidence-spawns",
      confidence: 0.72
    },
    {
      ...edgeBase,
      id: "edge-reads",
      source: "agent-reviewer",
      target: "state-artifact",
      type: "READS_STATE",
      evidence_id: "evidence-reads",
      confidence: 0.65
    },
    {
      ...edgeBase,
      id: "edge-writes",
      source: "runtime-review",
      target: "state-artifact",
      type: "WRITES_STATE",
      evidence_id: "evidence-writes",
      confidence: 0.7
    },
    {
      ...edgeBase,
      id: "edge-mentions",
      source: "skill-review",
      target: "concept-noise",
      type: "MENTIONS",
      evidence_id: "evidence-mentions",
      confidence: 0.99
    }
  ],
  chains: [],
  flows: [],
  operations: [
    {
      id: "operation-review",
      label: "Review operation",
      summary: "A command activates a skill, runtime, agent, and state path.",
      completeness: "complete",
      confidence: 0.9,
      rank: 1,
      entry_surfaces: [operationItem("command-review", "Command", "/review")],
      capabilities: [operationItem("skill-review", "Skill", "review")],
      runtime_handlers: [operationItem("runtime-review", "RuntimeOperation", "skill runner")],
      delegated_agents: [operationItem("agent-reviewer", "AgentRole", "reviewer")],
      prompt_templates: [operationItem("prompt-reviewer", "PromptTemplate", "review prompt")],
      state_stores: [operationItem("state-artifact", "StateStore", "artifact store")],
      evidence_nodes: [],
      trace_edges: [],
      evidence_ids: ["evidence-command-review"],
      warnings: [],
      analyst_questions: []
    }
  ],
  quality: {},
  warnings: []
};

function operationItem(id: string, type: string, label: string) {
  return {
    id,
    type,
    label,
    path: "README.md",
    line_start: 1,
    line_end: 1,
    evidence_id: `evidence-${id}`,
    commit_sha: "abc123",
    metadata: {}
  };
}

function traceEdge(id: string, source: string, target: string, type: string) {
  const sourceItem = operationMapFixture.operations[0]
    ? operationItems(operationMapFixture.operations[0]).find((item) => item.id === source)
    : null;
  const targetItem = operationMapFixture.operations[0]
    ? operationItems(operationMapFixture.operations[0]).find((item) => item.id === target)
    : null;
  return {
    id,
    operation_id: "operation-review",
    source,
    target,
    source_label: sourceItem?.label ?? source,
    target_label: targetItem?.label ?? target,
    source_type: sourceItem?.type ?? "Concept",
    target_type: targetItem?.type ?? "Concept",
    type,
    verb: type.toLowerCase(),
    label: type.toLowerCase(),
    path: "README.md",
    line_start: 1,
    line_end: 4,
    evidence_id: `evidence-${id}`,
    confidence: 0.88,
    display_default: true,
    detector_id: "fixture"
  };
}

function workerOperationFixture() {
  const items = [
    operationItem("command-workers", "Command", "/workers"),
    operationItem("skill-worker", "Skill", "Worker"),
    operationItem("runtime-worker", "RuntimeOperation", "worker runtime"),
    operationItem("agent-worker", "AgentRole", "Worker"),
    operationItem("agent-codex", "AgentRole", "Codex CLI worker"),
    operationItem("agent-claude", "AgentRole", "Claude CLI worker"),
    operationItem("agent-team", "AgentRole", "Team leader")
  ];
  const byId = new Map(items.map((item) => [item.id, item]));
  const edge = (id: string, source: string, target: string, type: string) => {
    const sourceItem = byId.get(source);
    const targetItem = byId.get(target);
    return {
      id,
      operation_id: "operation-worker",
      source,
      target,
      source_label: sourceItem?.label ?? source,
      target_label: targetItem?.label ?? target,
      source_type: sourceItem?.type ?? "Concept",
      target_type: targetItem?.type ?? "Concept",
      type,
      verb: type.toLowerCase(),
      label: type.toLowerCase(),
      path: "skills/worker/SKILL.md",
      line_start: 1,
      line_end: 8,
      evidence_id: `evidence-${id}`,
      confidence: 0.85,
      display_default: true,
      detector_id: "fixture"
    };
  };
  return {
    id: "operation-worker",
    label: "Worker operation",
    summary: "starts at /workers; enters Worker; is handled by worker runtime.",
    completeness: "complete",
    confidence: 0.85,
    rank: 1,
    entry_surfaces: [items[0]],
    capabilities: [items[1]],
    runtime_handlers: [items[2]],
    delegated_agents: items.slice(3),
    prompt_templates: [],
    state_stores: [],
    evidence_nodes: [],
    trace_edges: [
      edge("trace-activates-worker", "command-workers", "skill-worker", "ACTIVATES"),
      edge("trace-launches-worker", "command-workers", "runtime-worker", "LAUNCHES"),
      edge("trace-spawns-worker", "runtime-worker", "agent-worker", "SPAWNS"),
      edge("trace-spawns-codex", "runtime-worker", "agent-codex", "SPAWNS"),
      edge("trace-spawns-claude", "runtime-worker", "agent-claude", "SPAWNS"),
      edge("trace-spawns-team", "runtime-worker", "agent-team", "SPAWNS")
    ],
    evidence_ids: [],
    warnings: [],
    analyst_questions: []
  };
}

function operationItems(operation: (typeof operationMapFixture.operations)[number]) {
  return [
    ...operation.entry_surfaces,
    ...operation.capabilities,
    ...operation.runtime_handlers,
    ...operation.delegated_agents,
    ...operation.prompt_templates,
    ...operation.state_stores,
    ...operation.evidence_nodes
  ];
}
