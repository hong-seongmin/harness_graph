import { describe, expect, it } from "vitest";

import type { OperationProjectionOperation } from "@/lib/api";
import { mapOperationProjectionToFlow } from "@/lib/operation-projection-flow";

describe("mapOperationProjectionToFlow", () => {
  it("keeps semantic labels, strips noisy edges, and dedupes grouped targets", async () => {
    const result = await mapOperationProjectionToFlow(operationFixture);

    expect(result.edges.map((edge) => edge.label)).toEqual(["activates", "state access x2"]);
    expect(result.edges.map((edge) => edge.data?.label)).toEqual(["activates", "state access x2"]);
    expect(result.edges.some((edge) => edge.data?.label === "mentions")).toBe(false);
    expect(result.edges[0]?.style?.strokeDasharray).toBeUndefined();
    expect(result.edges[1]?.style?.strokeDasharray).toBe("5 5");

    const groupedNode = result.nodes.find((node) => node.id === "group-state");
    expect(groupedNode?.data.groupedTargets).toHaveLength(1);
    expect(groupedNode?.data.groupedTargetLabels).toEqual([".omx/state/team/<team>"]);
  });
});

const operationFixture: OperationProjectionOperation = {
  id: "operation-team",
  label: "Team operation",
  summary: "Team command enters runtime and touches state.",
  completeness: "complete",
  confidence: 0.9,
  rank: 1,
  stage_counts: { trigger: 1, runtime: 1, state: 2 },
  nodes: [
    node("command-team", "Command", "$team", "trigger", "Trigger"),
    node("runtime-team", "RuntimeOperation", "team runtime", "runtime", "Runtime")
  ],
  edges: [
    edge("edge-activates", "command-team", "runtime-team", "ACTIVATES", "activates"),
    edge("edge-noise", "command-team", "runtime-team", "MENTIONS", "mentions")
  ],
  groups: [
    {
      id: "group-state",
      source: "runtime-team",
      target_stage: "state",
      type: "STATE_ACCESS",
      label: "state access x2",
      source_label: "team runtime",
      target_stage_label: "State",
      count: 2,
      target_labels: [".omx/state/team/<team>", ".omx/state/team/<team>"],
      target_summaries: [
        {
          id: "state-team",
          type: "StateStore",
          label: ".omx/state/team/<team>",
          path: "skills/team/SKILL.md",
          line_start: 10,
          line_end: 10,
          evidence_ids: ["evidence-state"]
        },
        {
          id: "state-team",
          type: "StateStore",
          label: ".omx/state/team/<team>",
          path: "skills/team/SKILL.md",
          line_start: 10,
          line_end: 10,
          evidence_ids: ["evidence-state"]
        }
      ],
      evidence_ids: ["evidence-state"],
      confidence: 0.8,
      relations: [],
      display_role: "fanout"
    }
  ],
  supporting_relations: [
    edge("edge-supporting-noise", "command-team", "runtime-team", "MENTIONS", "mentions")
  ],
  evidence_ids: ["evidence-team"],
  warnings: [],
  analyst_questions: [],
  projection_quality: {}
};

function node(id: string, type: string, label: string, stage: string, stageLabel: string) {
  return {
    id,
    type,
    label,
    stage,
    stage_label: stageLabel,
    path: "skills/team/SKILL.md",
    line_start: 1,
    line_end: 5,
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
    target_stage: "runtime",
    path: "skills/team/SKILL.md",
    line_start: 1,
    line_end: 5,
    evidence_ids: ["evidence-team"],
    confidence: 0.9,
    detector_id: "test",
    display_role: "primary",
    metadata: {}
  };
}
