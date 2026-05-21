import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CustomFlowNode } from "@/components/domain/CustomFlowNode";
import type { CustomFlowNode as CustomFlowNodeType } from "@/lib/flow-graph-mapper";

vi.mock("@xyflow/react", () => ({
  Handle: () => null,
  Position: { Left: "left", Right: "right" }
}));

describe("CustomFlowNode", () => {
  it("renders the node as an evidence-backed harness card", () => {
    render(
      <CustomFlowNode
        id="skill-review"
        type="harnessFlow"
        selected={false}
        data={node.data}
        dragging={false}
        isConnectable={false}
        selectable={false}
        deletable={false}
        draggable={false}
        zIndex={0}
        positionAbsoluteX={0}
        positionAbsoluteY={0}
      />
    );

    expect(screen.getByText("Capability")).toBeInTheDocument();
    expect(screen.getByText("Review gate")).toBeInTheDocument();
    expect(screen.getByText("Skill")).toBeInTheDocument();
    expect(screen.getByText("2 node refs")).toBeInTheDocument();
    expect(screen.getByText("87%")).toBeInTheDocument();
    expect(screen.queryByText("skills/review/SKILL.md:1-18")).not.toBeInTheDocument();
  });
});

const node: CustomFlowNodeType = {
  id: "skill-review",
  type: "harnessFlow",
  position: { x: 0, y: 0 },
  data: {
    label: "Review gate",
    entityType: "Skill",
    lane: "capability",
    laneLabel: "Capability",
    layoutRole: "entity",
    path: "skills/review/SKILL.md",
    lineStart: 1,
    lineEnd: 18,
    confidence: 0.87,
    evidenceIds: ["evidence-1", "evidence-2"],
    operationIds: ["operation-review"],
    operationLabels: ["Review operation"],
    incomingCount: 1,
    outgoingCount: 2,
    relationVerbs: ["activates"],
    supportingRelations: []
  }
};
