import { describe, expect, it } from "vitest";

import {
  buildFacets,
  filterSearchResults,
  highlightTokens,
  normalizeSearchResults,
  prepareSearchResults,
  queryCenteredSnippet,
  sortSearchResults
} from "@/lib/search-results";

describe("search result normalization", () => {
  it("normalizes distinct result types and dedupes visible evidence ids", () => {
    const results = normalizeSearchResults({
      repoId: "oh-my-codex",
      semanticHits: [
        {
          score: 4.5,
          repo_id: "oh-my-codex",
          run_id: "run-1",
          commit_sha: "2026-01-01T00:00:00Z",
          path: "skills/code-review/SKILL.md",
          line_start: 68,
          line_end: 120,
          heading_path: ["Code Review", "Agent Delegation"],
          entity_type: "workflow",
          entity_id: "workflow-1",
          entity_name: "Agent Delegation",
          chunk_type: "skill_workflow_section",
          chunk_hash: "chunk-1",
          text_hash: "text-1",
          evidence_id: "evidence-1",
          evidence_ids: ["evidence-1"],
          source_path: "skills/code-review/SKILL.md",
          line_range: [68, 120],
          rank_reason: "lexical hits=2",
          sort_date: null,
          text_preview: "delegate to subagents",
          payload: {}
        }
      ],
      exactHits: [
        {
          repo_id: "oh-my-codex",
          path: "skills/code-review/SKILL.md",
          line_start: 70,
          line_end: 70,
          text: "delegate to subagents",
          score: 3,
          evidence_id: "evidence-1"
        }
      ],
      graphHits: [
        {
          repo_id: "oh-my-codex",
          node_id: "node-1",
          node_type: "Concept",
          label: "Delegation",
          score: 2,
          path: "skills/code-review/SKILL.md",
          line_start: 68,
          line_end: 120,
          evidence_id: "evidence-2",
          data: { entity_id: "concept-1", entity_type: "concept" }
        }
      ],
      graphPaths: [
        {
          id: "path-1",
          seed_id: "evidence-3",
          nodes: [
            {
              id: "node-a",
              type: "Evidence",
              label: "Evidence",
              evidence_id: "evidence-3",
              path: "skills/team/SKILL.md",
              line_start: 1,
              line_end: 5,
              data: {}
            }
          ],
          edges: [],
          evidence_ids: ["evidence-3"],
          explanation: "Evidence connects to a skill."
        }
      ]
    });

    expect(results.map((item) => item.kind)).toEqual([
      "semantic_chunk",
      "graphrag_path",
      "graph_entity"
    ]);
    expect(results.some((item) => item.kind === "exact_match")).toBe(false);
    expect(buildFacets(results).source.map((facet) => facet.value)).toEqual([
      "graph",
      "graphrag",
      "semantic"
    ]);
    expect(
      filterSearchResults(results, {
        sources: ["semantic"],
        entityTypes: [],
        chunkTypes: [],
        repoIds: [],
        minScore: 0
      })
    ).toHaveLength(1);
    expect(sortSearchResults(results, "confidence")[0]?.score).toBe(4.5);
    expect(highlightTokens("subagent delegation")).toEqual(["subagent", "delegation"]);
  });

  it("builds query-centered snippets, source rank labels, and file-section groups", () => {
    const longPreview =
      "## Parallel exploration policy This section starts with broad orchestration context before it eventually describes native subagent delegation contracts and worker evidence.";
    const results = normalizeSearchResults({
      repoId: "oh-my-codex",
      semanticHits: [
        {
          score: 3.6,
          repo_id: "oh-my-codex",
          run_id: "run-1",
          commit_sha: "2026-01-01T00:00:00Z",
          path: "skills/team/SKILL.md",
          line_start: 10,
          line_end: 30,
          heading_path: ["Parallel exploration policy"],
          entity_type: "workflow",
          entity_id: "workflow-1",
          entity_name: "Parallel exploration policy",
          chunk_type: "skill_workflow_section",
          chunk_hash: "chunk-1",
          text_hash: "text-1",
          evidence_id: "evidence-1",
          evidence_ids: ["evidence-1"],
          source_path: "skills/team/SKILL.md",
          line_range: [10, 30],
          rank_reason: "lexical hits=1",
          sort_date: null,
          text_preview: longPreview,
          payload: {}
        },
        {
          score: 2.1,
          repo_id: "oh-my-codex",
          run_id: "run-1",
          commit_sha: "2026-01-01T00:00:00Z",
          path: "skills/team/SKILL.md",
          line_start: 14,
          line_end: 32,
          heading_path: ["Parallel exploration policy"],
          entity_type: "workflow",
          entity_id: "workflow-2",
          entity_name: "Parallel exploration policy",
          chunk_type: "skill_workflow_section",
          chunk_hash: "chunk-2",
          text_hash: "text-2",
          evidence_id: "evidence-2",
          evidence_ids: ["evidence-2"],
          source_path: "skills/team/SKILL.md",
          line_range: [14, 32],
          rank_reason: "lexical hits=1",
          sort_date: null,
          text_preview: "native subagents are delegated through the same worker contract",
          payload: {}
        }
      ]
    });

    const prepared = prepareSearchResults(results, "subagent");

    expect(queryCenteredSnippet(longPreview, ["subagent"])).toContain("subagent delegation");
    expect(prepared).toHaveLength(1);
    expect(prepared[0].displaySnippet).toContain("subagent delegation");
    expect(prepared[0].scoreLabel).toBe("#1");
    expect(prepared[0].rankReason).toBe("Matched on: 1 exact term hit.");
    expect(prepared[0].matchCount).toBe(2);
    expect(prepared[0].relatedMatches).toHaveLength(1);
    expect(prepared[0].evidenceIds).toEqual(["evidence-1", "evidence-2"]);
  });

  it("collapses repeated exact boilerplate patterns across files", () => {
    const results = normalizeSearchResults({
      repoId: "oh-my-claudecode",
      exactHits: ["architect", "reviewer", "designer", "executor"].map((agent, index) => ({
        repo_id: "oh-my-claudecode",
        path: `agents/${agent}.md`,
        line_start: 12,
        line_end: 12,
        text: `Use \\Task(subagent_type="oh-my-claudecode:${agent}") when this role is needed.`,
        score: 2,
        evidence_id: `evidence-${index}`
      }))
    });

    const prepared = prepareSearchResults(results, "subagent");

    expect(prepared).toHaveLength(1);
    expect(prepared[0].label).toBe("Repeated exact pattern in agents/");
    expect(prepared[0].matchCount).toBe(4);
    expect(prepared[0].scoreLabel).toBe("#1");
    expect(prepared[0].rankReason).toContain("Repeated exact boilerplate pattern across 4 files");
    expect(prepared[0].relatedMatches).toHaveLength(3);
  });
});
