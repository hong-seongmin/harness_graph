import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { InvestigatePanel } from "@/components/domain/InvestigatePanel";

const apiMocks = vi.hoisted(() => ({
  listRepos: vi.fn(),
  investigateSearch: vi.fn()
}));

let searchParamsMock = new URLSearchParams("repo=oh-my-codex&q=subagent");

vi.mock("next/navigation", () => ({
  useSearchParams: () => searchParamsMock
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    apiClient: {
      listRepos: apiMocks.listRepos,
      investigateSearch: apiMocks.investigateSearch
    }
  };
});

vi.mock("@xyflow/react", () => ({
  ReactFlow: ({
    children,
    edges,
    nodes,
    onEdgeClick,
    onInit,
    onNodeClick
  }: {
    children: ReactNode;
    edges: Array<{ id: string; label?: string; data?: { label: string } }>;
    nodes: Array<{ id: string; data: { label: string } }>;
    onEdgeClick?: (event: unknown, edge: { id: string; data?: Record<string, unknown> }) => void;
    onInit?: (instance: { fitView: () => void }) => void;
    onNodeClick?: (event: unknown, node: { id: string; data: Record<string, unknown> }) => void;
  }) => {
    onInit?.({ fitView: vi.fn() });
    return (
      <div data-testid="investigate-react-flow">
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
          x: index * 240,
          y: index * 96
        }))
      };
    }
  }
}));

describe("InvestigatePanel", () => {
  beforeEach(() => {
    searchParamsMock = new URLSearchParams("repo=oh-my-codex&q=subagent");
    apiMocks.listRepos.mockReset();
    apiMocks.investigateSearch.mockReset();
    apiMocks.listRepos.mockResolvedValue([
      {
        repo_id: "oh-my-codex",
        display_name: "Oh My Codex",
        local_path: "/repo",
        upstream_url: null,
        read_only: true,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z"
      }
    ]);
    apiMocks.investigateSearch.mockResolvedValue(investigateResponse);
  });

  it("runs adaptive evidence retrieval and shows the planner diagnostics", async () => {
    renderInvestigate(<InvestigatePanel initialMode="find_evidence" />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Search$/i }));

    await waitFor(() =>
      expect(apiMocks.investigateSearch).toHaveBeenCalledWith({
        repo_id: "oh-my-codex",
        query: "subagent",
        output_mode: "find_evidence",
        intent_mode: "auto",
        limit: 20
      })
    );
    expect(await screen.findByText(/detected definition/i)).toBeInTheDocument();
    expect(screen.getByText(/1 evidence results/i)).toBeInTheDocument();
    expect(await screen.findByText(/List controls/i)).toBeInTheDocument();
    expect(screen.getByText(/subagent docs/i)).toBeInTheDocument();
    expect(screen.getByText(/Retrieval summary/i)).toBeInTheDocument();
  });

  it("runs answer mode through adaptive investigation retrieval with inline citations", async () => {
    apiMocks.investigateSearch.mockResolvedValue(answerResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    expect(screen.queryByRole("button", { name: /Find evidence/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Answer this/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    await waitFor(() =>
      expect(apiMocks.investigateSearch).toHaveBeenCalledWith({
        repo_id: "oh-my-codex",
        query: "subagent",
        output_mode: "answer",
        intent_mode: "auto",
        limit: 8
      })
    );
    expect(await screen.findByText(/Subagents delegate focused work/i)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "[1]" })).toBeInTheDocument();
    expect(screen.getByText("Sources")).toBeInTheDocument();
  });

  it("renders answer citations in evidence order and shows source coverage", async () => {
    apiMocks.investigateSearch.mockResolvedValue(shuffledCitationAnswerResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    const segment = await screen.findByText(/Definition segment cites shuffled evidence/i);
    expect(segment.closest("p")).toHaveTextContent(/\[1\].*\[2\].*\[3\]/);
    expect(screen.getByText(/Cited 3\/3 exact definition sources/i)).toBeInTheDocument();
    expect(screen.getByText("complete")).toBeInTheDocument();
  });

  it("renders relationship path edge labels for operation answers", async () => {
    searchParamsMock = new URLSearchParams("repo=oh-my-codex&q=How%20are%20Team%20and%20Hud%20connected%3F");
    apiMocks.investigateSearch.mockResolvedValue(operationAnswerResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("How are Team and Hud connected?")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    expect(await screen.findByText(/Relationship paths/i)).toBeInTheDocument();
    expect(screen.getByText("SPAWNS")).toBeInTheDocument();
  });

  it("defaults definition evidence to list while keeping graph available", async () => {
    apiMocks.investigateSearch.mockResolvedValue(answerResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Evidence$/i }));

    expect(await screen.findByText(/List controls/i)).toBeInTheDocument();
    expect(screen.getByText(/subagent docs/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Graph$/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Graph$/i }));
    expect(await screen.findByText(/Evidence graph/i)).toBeInTheDocument();
  });

  it("shows semantic retrieval as proximity dots in the evidence map", async () => {
    apiMocks.investigateSearch.mockResolvedValue(diagnosticsResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Evidence$/i }));

    expect(await screen.findByText(/Evidence map/i)).toBeInTheDocument();
    expect(screen.getByText(/Semantic neighborhood/i)).toBeInTheDocument();
    expect(screen.getByText(/Semantic dots show proximity, not a factual edge/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/semantic docs · semantic/i)).toBeInTheDocument();
  });

  it("defaults operation-flow evidence to the relationship graph", async () => {
    searchParamsMock = new URLSearchParams("repo=oh-my-codex&q=How%20are%20Team%20and%20Hud%20connected%3F");
    apiMocks.investigateSearch.mockResolvedValue(operationAnswerResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("How are Team and Hud connected?")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Evidence$/i }));

    expect(await screen.findByText(/Path graph/i)).toBeInTheDocument();
    expect(screen.getByText("SPAWNS")).toBeInTheDocument();
  });

  it("turns the evidence list into a cited-aware triage view", async () => {
    apiMocks.investigateSearch.mockResolvedValue(listTriageResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Evidence$/i }));
    fireEvent.click(screen.getByRole("button", { name: /^List$/i }));

    expect(await screen.findByText(/List controls/i)).toBeInTheDocument();
    expect(screen.getByText(/1\/2 retrieved rows support answer claims/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Coverage gaps/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Cited evidence/i)).toBeInTheDocument();
    expect(screen.getByText(/used by Claim 1/i)).toBeInTheDocument();
    expect(screen.getByText(/retrieved, not cited/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Only cited$/i }));

    expect(screen.getByText("cited docs")).toBeInTheDocument();
    expect(screen.queryByText("uncited docs")).not.toBeInTheDocument();
  });

  it("supports evidence table mode and pinning", async () => {
    apiMocks.investigateSearch.mockResolvedValue(listTriageResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Evidence$/i }));
    fireEvent.click(screen.getByRole("button", { name: /^List$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Table$/i }));

    expect(screen.getByRole("columnheader", { name: /^Path$/i })).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: /^Pin$/i })[0]);
    fireEvent.click(screen.getByRole("button", { name: /^Pinned \(1\)$/i }));

    expect(screen.getByText(/docs\/uncited.md/i)).toBeInTheDocument();
  });

  it("renders interpreted diagnostics before the raw payload", async () => {
    apiMocks.investigateSearch.mockResolvedValue(diagnosticsResponse);
    renderInvestigate(<InvestigatePanel />);

    await waitFor(() => expect(screen.getByDisplayValue("subagent")).toBeInTheDocument());
    await screen.findByText("Oh My Codex");
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /^Diagnostics$/i }));

    expect(await screen.findByText(/Pipeline timeline/i)).toBeInTheDocument();
    expect(screen.getByText(/Retriever contribution/i)).toBeInTheDocument();
    expect(screen.getByText(/Answer audit/i)).toBeInTheDocument();
    expect(screen.getByText(/GraphRAG path quality/i)).toBeInTheDocument();
    expect(screen.getByText(/Raw event payload/i)).toBeInTheDocument();
    expect(screen.getByText(/Executed semantic \+ exact \+ overview graph/i)).toBeInTheDocument();
    expect(screen.getByText(/citation repair applied/i)).toBeInTheDocument();
  });
});

function renderInvestigate(node: ReactElement) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      {node}
    </QueryClientProvider>
  );
}

const investigateResponse = {
  repo_id: "oh-my-codex",
  query: "subagent",
  query_type: "definition",
  retrieval_query: "subagent",
  retrieval_plan: {
    question_type: "definition",
    classifier: "rule-low-confidence",
    primary: ["semantic"],
    fallback: ["exact", "graph"],
    skipped: [{ retriever: "graphrag", reason: "not relational" }]
  },
  exact_hits: [
    {
      repo_id: "oh-my-codex",
      path: "README.md",
      line_start: 1,
      line_end: 2,
      text: "subagent docs",
      score: 2,
      evidence_id: "ev-exact",
      evidence_ids: ["ev-exact"]
    }
  ],
  semantic_hits: [],
  graph_hits: [],
  graph_paths: [],
  evidence_ids: ["ev-exact"],
  errors: [],
  observability: { selected_retrievers: ["semantic", "exact", "graph"], hit_counts: { exact: 1 } },
  answer: null,
  answer_segments: [],
  answer_blocks: [],
  claims: [],
  key_findings: [],
  confidence: null,
  gaps: [],
  evidence: [],
  retrieval_errors: [],
  unsupported_claims: []
};

const answerResponse = {
  ...investigateResponse,
  answer: "Subagents delegate focused work to smaller agents using source-backed instructions.",
  answer_segments: [
    {
      text: "Subagents delegate focused work to smaller agents using source-backed instructions.",
      evidence_ids: ["ev-exact"]
    }
  ],
  answer_blocks: [],
  claims: [],
  key_findings: [],
  confidence: "medium",
  gaps: [],
  evidence: [
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "README.md:1",
      path: "README.md",
      line_start: 1,
      line_end: 2,
      preview: "subagent docs",
      score: 2,
      evidence_id: "ev-exact",
      metadata: {}
    }
  ],
  retrieval_errors: [],
  unsupported_claims: []
};

const shuffledCitationAnswerResponse = {
  ...answerResponse,
  answer: "Definition segment cites shuffled evidence.",
  answer_segments: [
    {
      text: "Definition segment cites shuffled evidence.",
      evidence_ids: ["ev-c", "ev-a", "ev-b"]
    }
  ],
  evidence: [
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "agents/a.md:1",
      path: "agents/a.md",
      line_start: 1,
      line_end: 2,
      preview: "designer subagent",
      score: 2,
      evidence_id: "ev-a",
      metadata: {}
    },
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "agents/b.md:1",
      path: "agents/b.md",
      line_start: 1,
      line_end: 2,
      preview: "reviewer subagent",
      score: 2,
      evidence_id: "ev-b",
      metadata: {}
    },
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "agents/c.md:1",
      path: "agents/c.md",
      line_start: 1,
      line_end: 2,
      preview: "architect subagent",
      score: 2,
      evidence_id: "ev-c",
      metadata: {}
    }
  ]
};

const listTriageResponse = {
  ...answerResponse,
  answer: "Subagents delegate focused work.",
  answer_segments: [
    {
      text: "Subagents delegate focused work.",
      evidence_ids: ["ev-cited"]
    }
  ],
  exact_hits: [
    {
      repo_id: "oh-my-codex",
      path: "docs/cited.md",
      line_start: 1,
      line_end: 2,
      text: "cited docs",
      score: 2,
      evidence_id: "ev-cited",
      evidence_ids: ["ev-cited"]
    },
    {
      repo_id: "oh-my-codex",
      path: "docs/uncited.md",
      line_start: 3,
      line_end: 4,
      text: "uncited docs",
      score: 1,
      evidence_id: "ev-uncited",
      evidence_ids: ["ev-uncited"]
    }
  ],
  semantic_hits: [],
  graph_hits: [],
  graph_paths: [],
  evidence_ids: ["ev-cited", "ev-uncited"],
  observability: {
    ...answerResponse.observability,
    citation_coverage: {
      available: 2,
      cited: 1,
      required: 2,
      required_reason: "definition_top_exact_evidence",
      required_evidence_ids: ["ev-cited", "ev-uncited"],
      missing_required_evidence_ids: ["ev-uncited"],
      cited_evidence_ids: ["ev-cited"],
      needs_repair: true
    }
  },
  evidence: [
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "docs/cited.md:1",
      path: "docs/cited.md",
      line_start: 1,
      line_end: 2,
      preview: "cited docs",
      score: 2,
      evidence_id: "ev-cited",
      metadata: {}
    },
    {
      source: "exact",
      repo_id: "oh-my-codex",
      label: "docs/uncited.md:3",
      path: "docs/uncited.md",
      line_start: 3,
      line_end: 4,
      preview: "uncited docs",
      score: 1,
      evidence_id: "ev-uncited",
      metadata: {}
    }
  ]
};

const diagnosticsResponse = {
  ...answerResponse,
  evidence_ids: ["ev-exact", "ev-semantic"],
  semantic_hits: [
    {
      score: 0.8,
      repo_id: "oh-my-codex",
      run_id: "run",
      commit_sha: "abc",
      path: "docs/semantic.md",
      line_start: 3,
      line_end: 4,
      heading_path: [],
      entity_type: "doc",
      entity_id: "doc-1",
      entity_name: "semantic docs",
      chunk_type: "docs",
      chunk_hash: "chunk",
      text_hash: "text",
      evidence_id: "ev-semantic",
      evidence_ids: ["ev-semantic"],
      source_path: "docs/semantic.md",
      line_range: [3, 4],
      rank_reason: "dense_score=0.8",
      text_preview: "semantic subagent docs",
      payload: {}
    }
  ],
  evidence: [
    ...answerResponse.evidence,
    {
      source: "semantic",
      repo_id: "oh-my-codex",
      label: "docs/semantic.md:3",
      path: "docs/semantic.md",
      line_start: 3,
      line_end: 4,
      preview: "semantic subagent docs",
      score: 0.8,
      evidence_id: "ev-semantic",
      metadata: {}
    }
  ],
  observability: {
    selected_retrievers: ["semantic", "exact", "graph"],
    planned_retrievers: ["semantic", "exact", "graph", "graphrag"],
    executed_retrievers: ["semantic", "exact", "graph"],
    skipped_retrievers: ["graphrag"],
    hit_counts: { exact: 1, semantic: 1, graph: 0, graphrag_path: 0 },
    dedup: { before: 2, after: 2 },
    semantic_graphrag_overlap: { semantic_evidence: 1, graphrag_evidence: 0, overlap: 0, new_from_graphrag: 0 },
    errors: [],
    answer_synthesis: {
      llm_used: true,
      fallback_reason: null,
      structured_output: true,
      citation_repair_used: true,
      citation_order_normalized: true
    },
    citation_coverage: {
      available: 2,
      cited: 1,
      required: 1,
      required_reason: "definition_top_exact_evidence",
      required_evidence_ids: ["ev-exact"],
      missing_required_evidence_ids: [],
      cited_evidence_ids: ["ev-exact"],
      needs_repair: false
    },
    invalid_evidence_refs: [],
    graphrag_path_diagnostics: {
      total_paths: 0,
      meaningful_paths: 0,
      structural_only_paths: 0,
      empty_paths: 0,
      edge_type_counts: {}
    }
  }
};

const operationAnswerResponse = {
  ...answerResponse,
  query: "How are Team and Hud connected?",
  query_type: "operation_flow",
  retrieval_query: "Team Hud connected",
  retrieval_plan: {
    question_type: "operation_flow",
    classifier: "rule",
    primary: ["operation", "graph", "graphrag"],
    fallback: ["exact"],
    skipped: []
  },
  answer: "Team sends runtime updates that Hud consumes.",
  answer_segments: [
    {
      text: "Team sends runtime updates that Hud consumes.",
      evidence_ids: ["ev-team"]
    }
  ],
  graph_paths: [
    {
      id: "path-1",
      seed_id: "ev-team",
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
          type: "Agent",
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
          id: "team:SPAWNS:hud",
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
    }
  ],
  evidence: [
    {
      source: "graphrag",
      repo_id: "oh-my-codex",
      label: "Team spawns Hud",
      path: "agents/team.md",
      line_start: 1,
      line_end: 5,
      preview: "Team spawns Hud.",
      score: 1,
      evidence_id: "ev-team",
      metadata: {}
    }
  ]
};
