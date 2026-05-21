import { describe, expect, it, vi } from "vitest";

import type { InvestigateSearchResponse } from "@/lib/api";
import { mapInvestigateResponseToEvidenceFlow } from "@/lib/investigate-evidence-flow";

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
          x: index * 260,
          y: index * 110
        }))
      };
    }
  }
}));

describe("mapInvestigateResponseToEvidenceFlow", () => {
  it("maps answer claims to cited and retrieved evidence nodes", async () => {
    const flow = await mapInvestigateResponseToEvidenceFlow(definitionResponse);

    expect(flow.kind).toBe("answer_evidence");
    expect(flow.summary).toMatch(/1 answer claim/);
    expect(flow.nodes.map((node) => node.data.kind)).toEqual(
      expect.arrayContaining(["query", "claim", "evidence", "source_group"])
    );
    expect(flow.nodes.find((node) => node.id === "evidence:ev-a")?.data.cited).toBe(true);
    expect(flow.nodes.find((node) => node.id === "evidence:ev-b")?.data.muted).toBe(true);
    expect(flow.edges.map((edge) => edge.data?.label)).toEqual(
      expect.arrayContaining(["answers", "cites", "from"])
    );
  });

  it("maps operation flow responses to meaningful GraphRAG path edges", async () => {
    const flow = await mapInvestigateResponseToEvidenceFlow(operationResponse);

    expect(flow.kind).toBe("relationship_path");
    expect(flow.nodes.map((node) => node.data.label)).toEqual(
      expect.arrayContaining(["Team", "Hud"])
    );
    expect(flow.edges.map((edge) => edge.data?.relationType)).toContain("SPAWNS");
    expect(flow.edges.map((edge) => edge.data?.relationType)).not.toContain("EXTRACTED_FROM");
  });

  it("uses overflow nodes when retrieved-only evidence exceeds the visible cap", async () => {
    const evidence = Array.from({ length: 9 }, (_, index) =>
      evidenceItem({
        evidence_id: `ev-${index}`,
        label: `docs/${index}.md`,
        path: `docs/${index}.md`,
        source: "semantic"
      })
    );
    const flow = await mapInvestigateResponseToEvidenceFlow({
      ...definitionResponse,
      answer_segments: [],
      evidence
    });

    expect(flow.nodes.some((node) => node.data.kind === "overflow")).toBe(true);
  });
});

const definitionResponse: InvestigateSearchResponse = {
  repo_id: "oh-my-codex",
  query: "What is a subagent?",
  query_type: "definition",
  retrieval_query: "subagent",
  retrieval_plan: {
    question_type: "definition",
    classifier: "rule",
    primary: ["semantic"],
    fallback: ["exact"],
    skipped: []
  },
  exact_hits: [],
  semantic_hits: [],
  graph_hits: [],
  graph_paths: [],
  evidence_ids: ["ev-a", "ev-b"],
  errors: [],
  observability: {},
  answer: "A subagent delegates focused work.",
  answer_segments: [{ text: "A subagent delegates focused work.", evidence_ids: ["ev-a"] }],
  answer_blocks: [],
  claims: [],
  key_findings: [],
  confidence: "medium",
  gaps: [],
  evidence: [
    evidenceItem({
      evidence_id: "ev-a",
      label: "agents/designer.md",
      path: "agents/designer.md",
      source: "exact"
    }),
    evidenceItem({
      evidence_id: "ev-b",
      label: "docs/subagents.md",
      path: "docs/subagents.md",
      source: "semantic"
    })
  ],
  retrieval_errors: [],
  unsupported_claims: []
};

const operationResponse: InvestigateSearchResponse = {
  ...definitionResponse,
  query: "How are Team and Hud connected?",
  query_type: "operation_flow",
  graph_paths: [
    {
      id: "path-meaningful",
      seed_id: "team",
      nodes: [
        {
          id: "team",
          type: "Command",
          label: "Team",
          evidence_id: "ev-team",
          path: "agents/team.md",
          line_start: 1,
          line_end: 5,
          data: {}
        },
        {
          id: "hud",
          type: "AgentRole",
          label: "Hud",
          evidence_id: "ev-hud",
          path: "agents/hud.md",
          line_start: 1,
          line_end: 5,
          data: {}
        }
      ],
      edges: [
        {
          id: "team-spawns-hud",
          source: "team",
          target: "hud",
          type: "SPAWNS",
          evidence_id: "ev-team",
          confidence: 0.9,
          data: {}
        }
      ],
      evidence_ids: ["ev-team", "ev-hud"],
      explanation: "Team spawns Hud."
    },
    {
      id: "path-structural",
      seed_id: "file",
      nodes: [],
      edges: [
        {
          id: "file-edge",
          source: "a",
          target: "b",
          type: "EXTRACTED_FROM",
          evidence_id: "ev-file",
          confidence: 0.5,
          data: {}
        }
      ],
      evidence_ids: ["ev-file"],
      explanation: "Structural extraction path."
    }
  ]
};

function evidenceItem(input: {
  evidence_id: string;
  label: string;
  path: string;
  source: "exact" | "semantic" | "graph" | "graphrag";
}) {
  return {
    source: input.source,
    repo_id: "oh-my-codex",
    label: input.label,
    path: input.path,
    line_start: 1,
    line_end: 5,
    preview: "Task(subagent_type=\"designer\")",
    score: 1,
    evidence_id: input.evidence_id,
    metadata: {}
  };
}
