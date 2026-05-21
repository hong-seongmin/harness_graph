import { MarkerType, Position } from "@xyflow/react";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";

import type {
  OperationProjectionEdge,
  OperationProjectionGroup,
  OperationProjectionOperation,
  OperationProjectionRecursiveGroup
} from "@/lib/api";
import type {
  CustomFlowEdge,
  CustomFlowNode,
  FlowEdgeDisplayRole,
  FlowGroupedTarget,
  FlowLaneId,
  FlowRelationSummary,
  SemanticOperationEdgeType
} from "@/lib/flow-graph-mapper";

const NODE_WIDTH = 180;
const NODE_HEIGHT = 108;
const GROUP_WIDTH = 160;
const GROUP_HEIGHT = 78;

const STAGE_LANE: Record<string, FlowLaneId> = {
  trigger: "entry",
  resolver: "entry",
  capability: "capability",
  runtime: "runtime",
  delegation: "agent",
  state: "state"
};

const STAGE_LABEL: Record<string, string> = {
  trigger: "Trigger",
  resolver: "Resolver",
  capability: "Capability",
  runtime: "Runtime",
  delegation: "Delegation",
  state: "State"
};

const EDGE_COLORS: Record<string, string> = {
  REGISTERS: "#53b6ff",
  ROUTES_KEYWORD_TO: "#47cae8",
  ACTIVATES: "#5ce0b3",
  IMPLEMENTS: "#7dd3fc",
  LAUNCHES: "#ff6b7a",
  INJECTS_CONTEXT: "#ff6b7a",
  DISPATCHES: "#ff7a92",
  INVOKES_SKILL: "#f472b6",
  HANDOFFS_TO_AGENT: "#fb7185",
  SPAWNS: "#b58cff",
  USES_PROMPT_TEMPLATE: "#d59dff",
  READS_STATE: "#e8c766",
  WRITES_STATE: "#f2b84b"
};

const SEMANTIC_EDGE_TYPES = new Set([
  "REGISTERS",
  "ROUTES_KEYWORD_TO",
  "ACTIVATES",
  "IMPLEMENTS",
  "LAUNCHES",
  "INJECTS_CONTEXT",
  "DISPATCHES",
  "INVOKES_SKILL",
  "HANDOFFS_TO_AGENT",
  "SPAWNS",
  "USES_PROMPT_TEMPLATE",
  "READS_STATE",
  "WRITES_STATE"
]);

const elk = new ELK();

export async function mapOperationProjectionToFlow(
  operation: OperationProjectionOperation
): Promise<{ nodes: CustomFlowNode[]; edges: CustomFlowEdge[] }> {
  const operationNodes = operation.nodes ?? [];
  const operationEdges = (operation.edges ?? []).filter((edge) =>
    SEMANTIC_EDGE_TYPES.has(edge.type)
  );
  const operationGroups = operation.groups ?? [];
  const recursiveGroups = operation.recursive_groups ?? [];
  const supportByNode = supportingRelationsByNode(
    (operation.supporting_relations ?? []).filter((edge) => SEMANTIC_EDGE_TYPES.has(edge.type))
  );
  const nodes = operationNodes.map((node) =>
    createNode({
      id: node.id,
      label: node.label,
      entityType: node.type,
      stage: node.stage,
      stageLabel: node.stage_label,
      path: node.path,
      lineStart: node.line_start,
      lineEnd: node.line_end,
      confidence: node.confidence ?? operation.confidence,
      evidenceIds: node.evidence_ids,
      operation,
      incomingCount: 0,
      outgoingCount: 0,
      relationVerbs: [],
      supportingRelations: supportByNode.get(node.id) ?? []
    })
  );

  const groupNodes = operationGroups.map((group) =>
    createGroupNode(group, operation, supportByNode.get(group.id) ?? [])
  );
  const recursiveGroupNodes = recursiveGroups.map((group) =>
    createRecursiveGroupNode(group, operation)
  );
  const nodeLookup = new Map(
    [...nodes, ...groupNodes, ...recursiveGroupNodes].map((node) => [node.id, node])
  );

  const edges = [
    ...operationEdges.map((edge) =>
      createEdge(
        edge,
        edge.display_role === "direct_fanout" || edge.display_role === "recursive_group"
          ? edge.display_role
          : "primary"
      )
    ),
    ...operationGroups.map((group) => createGroupEdge(group))
  ].filter((edge) => nodeLookup.has(edge.source) && nodeLookup.has(edge.target));

  const withDegrees = applyDegrees([...nodes, ...groupNodes, ...recursiveGroupNodes], edges);
  return layout(withDegrees, edges);
}

function createNode({
  id,
  label,
  entityType,
  stage,
  stageLabel,
  path,
  lineStart,
  lineEnd,
  confidence,
  evidenceIds,
  operation,
  incomingCount,
  outgoingCount,
  relationVerbs,
  groupedTargetLabels = [],
  groupedTargets = [],
  layoutRole = "entity",
  groupKind,
  supportingRelations = []
}: {
  id: string;
  label: string;
  entityType: string;
  stage: string;
  stageLabel: string;
  path: string | null;
  lineStart: number | null;
  lineEnd: number | null;
  confidence: number | null;
  evidenceIds: string[];
  operation: OperationProjectionOperation;
  incomingCount: number;
  outgoingCount: number;
  relationVerbs: string[];
  groupedTargetLabels?: string[];
  groupedTargets?: FlowGroupedTarget[];
  layoutRole?: "entity" | "relationHub";
  groupKind?: "fanout" | "recursive";
  supportingRelations?: FlowRelationSummary[];
}): CustomFlowNode {
  const lane = STAGE_LANE[stage] ?? "capability";
  return {
    id,
    type: "harnessFlow",
    position: { x: 0, y: 0 },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: {
      label,
      entityType,
      lane,
      laneLabel: stageLabel || STAGE_LABEL[stage] || lane,
      layoutRole,
      groupKind,
      sourceLane: undefined,
      targetLane: undefined,
      path,
      lineStart,
      lineEnd,
      confidence,
      evidenceIds: unique(evidenceIds),
      operationIds: [operation.id],
      operationLabels: [operation.label],
      incomingCount,
      outgoingCount,
      relationVerbs: unique(relationVerbs).slice(0, 4),
      groupedTargetLabels: unique(groupedTargetLabels),
      groupedTargets,
      supportingRelations
    }
  };
}

function createGroupNode(
  group: OperationProjectionGroup,
  operation: OperationProjectionOperation,
  supportingRelations: FlowRelationSummary[]
): CustomFlowNode {
  const targetSummaries = dedupeGroupTargets(group.target_summaries ?? []);
  const targetLabels = unique(targetSummaries.map((target) => target.label)).length
    ? unique(targetSummaries.map((target) => target.label))
    : unique(group.target_labels ?? []);
  return createNode({
    id: group.id,
    label: group.label,
    entityType: "GroupedFanout",
    stage: group.target_stage,
    stageLabel: group.target_stage_label,
    path: null,
    lineStart: null,
    lineEnd: null,
    confidence: group.confidence,
    evidenceIds: group.evidence_ids,
    operation,
    incomingCount: 1,
    outgoingCount: 0,
    relationVerbs: [group.label],
    groupedTargetLabels: targetLabels,
    groupedTargets: targetSummaries.map((target) => ({
      id: target.id,
      type: target.type,
      label: target.label,
      path: target.path,
      lineStart: target.line_start,
      lineEnd: target.line_end,
      evidenceIds: target.evidence_ids
    })),
    layoutRole: "relationHub",
    groupKind: "fanout",
    supportingRelations
  });
}

function createRecursiveGroupNode(
  group: OperationProjectionRecursiveGroup,
  operation: OperationProjectionOperation
): CustomFlowNode {
  const memberSummaries = dedupeGroupTargets(group.member_summaries ?? []);
  const memberLabels = unique(memberSummaries.map((target) => target.label)).length
    ? unique(memberSummaries.map((target) => target.label))
    : unique(group.member_labels ?? []);
  return createNode({
    id: group.id,
    label: group.label,
    entityType: "RecursiveGroup",
    stage: group.stage,
    stageLabel: group.stage_label,
    path: null,
    lineStart: null,
    lineEnd: null,
    confidence: group.confidence,
    evidenceIds: group.evidence_ids,
    operation,
    incomingCount: 0,
    outgoingCount: 0,
    relationVerbs: ["recursive"],
    groupedTargetLabels: memberLabels,
    groupedTargets: memberSummaries.map((target) => ({
      id: target.id,
      type: target.type,
      label: target.label,
      path: target.path,
      lineStart: target.line_start,
      lineEnd: target.line_end,
      evidenceIds: target.evidence_ids
    })),
    layoutRole: "relationHub",
    groupKind: "recursive",
    supportingRelations: group.relations.map((edge) => ({
      ...relationSummary(edge),
      note: "Recursive relation grouped away from the dominant operation path."
    }))
  });
}

function createEdge(
  edge: OperationProjectionEdge,
  displayRole: FlowEdgeDisplayRole
): CustomFlowEdge {
  return {
    id: edge.id,
    type: "smoothstep",
    source: edge.source,
    target: edge.target,
    sourceHandle: sourceHandleFor(edge.type),
    targetHandle: targetHandleFor(edge.type),
    label: edge.label || humanize(edge.type),
    labelStyle: {
      fill: "hsl(var(--foreground))",
      fontSize: 12,
      fontWeight: 700
    },
    labelBgStyle: {
      fill: "hsl(var(--card))",
      fillOpacity: 0.96
    },
    labelBgPadding: [6, 4],
    labelBgBorderRadius: 6,
    data: {
      edgeType: safeEdgeType(edge.type),
      label: edge.label || humanize(edge.type),
      displayRole,
      confidence: edge.confidence,
      detectorId: edge.detector_id || null,
      path: edge.path,
      lineStart: edge.line_start,
      lineEnd: edge.line_end,
      evidenceIds: edge.evidence_ids,
      sourceLabel: edge.source_label,
      targetLabel: edge.target_label
    },
    interactionWidth: 20,
    markerEnd: {
      type: MarkerType.ArrowClosed,
      color: edgeColor(edge.type)
    },
    style: {
      stroke: edgeColor(edge.type),
      strokeWidth: displayRole === "fanout" || displayRole === "recursive_group" ? 2 : 2.5,
      strokeDasharray:
        displayRole === "fanout" || displayRole === "recursive_group" ? "5 5" : undefined
    }
  };
}

function createGroupEdge(group: OperationProjectionGroup): CustomFlowEdge {
  const edgeType = groupEdgeType(group.type);
  return createEdge(
    {
      id: `${group.id}:fanout`,
      source: group.source,
      target: group.id,
      type: edgeType,
      label: group.label,
      source_label: group.source_label,
      target_label: group.label,
      source_stage: "",
      target_stage: group.target_stage,
      path: null,
      line_start: null,
      line_end: null,
      evidence_ids: group.evidence_ids,
      confidence: group.confidence,
      detector_id: "",
      display_role: "fanout",
      metadata: {}
    },
    "fanout"
  );
}

function groupEdgeType(groupType: string) {
  if (groupType === "STATE_ACCESS") return "WRITES_STATE";
  return groupType;
}

function supportingRelationsByNode(edges: OperationProjectionEdge[]) {
  const result = new Map<string, FlowRelationSummary[]>();
  for (const edge of edges) {
    const relation = relationSummary(edge);
    for (const nodeId of [edge.source, edge.target]) {
      const values = result.get(nodeId) ?? [];
      values.push(relation);
      result.set(nodeId, values);
    }
  }
  return result;
}

function relationSummary(edge: OperationProjectionEdge): FlowRelationSummary {
  return {
    id: edge.id,
    edgeType: safeEdgeType(edge.type),
    label: edge.label || humanize(edge.type),
    sourceLabel: edge.source_label,
    targetLabel: edge.target_label,
    confidence: edge.confidence,
    detectorId: edge.detector_id || null,
    path: edge.path,
    lineStart: edge.line_start,
    lineEnd: edge.line_end,
    evidenceIds: edge.evidence_ids,
    note:
      typeof edge.metadata.reason === "string"
        ? edge.metadata.reason
        : "Supporting relation hidden from the primary canvas."
  };
}

function applyDegrees(nodes: CustomFlowNode[], edges: CustomFlowEdge[]) {
  const incoming = new Map<string, number>();
  const outgoing = new Map<string, number>();
  const verbs = new Map<string, string[]>();
  for (const edge of edges) {
    outgoing.set(edge.source, (outgoing.get(edge.source) ?? 0) + 1);
    incoming.set(edge.target, (incoming.get(edge.target) ?? 0) + 1);
    if (edge.data?.label) {
      verbs.set(edge.source, [...(verbs.get(edge.source) ?? []), edge.data.label]);
      verbs.set(edge.target, [...(verbs.get(edge.target) ?? []), edge.data.label]);
    }
  }
  return nodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      incomingCount: incoming.get(node.id) ?? 0,
      outgoingCount: outgoing.get(node.id) ?? 0,
      relationVerbs: unique([
        ...(node.data.relationVerbs ?? []),
        ...(verbs.get(node.id) ?? [])
      ]).slice(0, 4)
    }
  }));
}

async function layout(
  nodes: CustomFlowNode[],
  edges: CustomFlowEdge[]
): Promise<{ nodes: CustomFlowNode[]; edges: CustomFlowEdge[] }> {
  const graph: ElkNode = {
    id: "operation-projection",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "46",
      "elk.layered.spacing.nodeNodeBetweenLayers": "56",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
      "elk.edgeRouting": "ORTHOGONAL",
      "elk.padding": "[top=36,left=36,bottom=36,right=36]"
    },
    children: nodes.map((node) => ({
      id: node.id,
      width: node.data.layoutRole === "relationHub" ? GROUP_WIDTH : NODE_WIDTH,
      height: node.data.layoutRole === "relationHub" ? GROUP_HEIGHT : NODE_HEIGHT
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      sources: [edge.source],
      targets: [edge.target]
    }))
  };
  const result = await elk.layout(graph);
  const positions = new Map((result.children ?? []).map((child) => [child.id, child]));
  return {
    nodes: nodes.map((node) => {
      const position = positions.get(node.id);
      return {
        ...node,
        position: {
          x: position?.x ?? 0,
          y: position?.y ?? 0
        }
      };
    }),
    edges
  };
}

function safeEdgeType(type: string): SemanticOperationEdgeType {
  return (SEMANTIC_EDGE_TYPES.has(type) ? type : "ACTIVATES") as SemanticOperationEdgeType;
}

function sourceHandleFor(edgeType: string) {
  if (edgeType === "ACTIVATES" || edgeType === "REGISTERS" || edgeType === "ROUTES_KEYWORD_TO") {
    return "activation-out";
  }
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return "state-out";
  if (edgeType === "USES_PROMPT_TEMPLATE") return "prompt-out";
  if (edgeType === "DISPATCHES" || edgeType === "SPAWNS") return "spawn-out";
  if (edgeType === "INVOKES_SKILL" || edgeType === "HANDOFFS_TO_AGENT") return "prompt-out";
  return "launch-out";
}

function targetHandleFor(edgeType: string) {
  if (edgeType === "ACTIVATES" || edgeType === "REGISTERS" || edgeType === "ROUTES_KEYWORD_TO") {
    return "activation-in";
  }
  if (edgeType === "READS_STATE" || edgeType === "WRITES_STATE") return "state-in";
  if (edgeType === "USES_PROMPT_TEMPLATE") return "prompt-in";
  if (edgeType === "DISPATCHES" || edgeType === "SPAWNS") return "spawn-in";
  if (edgeType === "INVOKES_SKILL" || edgeType === "HANDOFFS_TO_AGENT") return "prompt-in";
  return "launch-in";
}

function edgeColor(type: string) {
  return EDGE_COLORS[type] ?? "#8b8d9a";
}

function humanize(type: string) {
  return type.replaceAll("_", " ").toLowerCase();
}

function unique(values: string[]) {
  return [...new Set(values.filter(Boolean))];
}

function dedupeGroupTargets(targets: OperationProjectionGroup["target_summaries"]) {
  const seen = new Set<string>();
  return targets.filter((target) => {
    const key =
      target.id ||
      [target.type, target.label, target.path ?? "", target.line_start ?? "", target.line_end ?? ""]
        .map(String)
        .join(":");
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
